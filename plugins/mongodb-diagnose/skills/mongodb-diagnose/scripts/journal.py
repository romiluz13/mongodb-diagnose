"""Single-writer run ledger. The journal, never a projection, decides transitions.

Trust boundary: the verified adapter assigns source and sanitizes context and
observations. Hash chaining detects corruption, not a hostile local file owner.
Only return an admission to the adapter *after* flushing its durable receipt.
"""

import fcntl
import json
import os
import stat
import time
import uuid
from contextlib import contextmanager

import history
import recovery
from contracts import HASH, fields, match, sha, text
from contracts import check as require
from recovery import check

EVENTS = "events.jsonl"
MAX_EVENT = 2 * 1024 * 1024
MAX_JOURNAL = 128 * 1024 * 1024
STATUSES = ("succeeded", "failed", "cancelled", "refused", "unknown")
LIMITS = {"count": 10, "explain": 20, "global-log": 1, "probe": 0, "sample": 30,
          "deployment_ms": 2_700_000, "explain_ms": 600_000, "research_ms": 2_700_000,
          "rendering_ms": 600_000}


def _now():
    return time.time_ns() // 1_000_000


def _encode(value):
    """Preserve document order, including compound sort keys, on every path."""
    try:
        return json.dumps(value, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode()
    except (TypeError, RecursionError, UnicodeError):
        raise ValueError("Expected finite JSON data") from None


def _copy(value):
    raw = _encode(value)
    require(len(raw) <= MAX_EVENT, "Record too large")
    try:
        copy = json.loads(raw)
        require(copy == value, "Expected JSON with string keys")
        return copy
    except RecursionError:
        raise ValueError("Excessive JSON nesting") from None


def fingerprint(tool, args):
    """Hash ordered arguments without storing argument values in the receipt."""
    require(isinstance(args, dict), "Expected tool arguments")
    return sha(_encode([match(tool), _copy(args)]))


@contextmanager
def _locked(root, *, writing=False, creating=False):
    """Use the append-only inode itself as lock; readers need no write access."""
    flags = os.O_NOFOLLOW | os.O_NONBLOCK
    mode = os.O_RDWR | os.O_APPEND if writing else os.O_RDONLY
    if creating:
        mode |= os.O_CREAT | os.O_EXCL
    try:
        require(root.absolute() == root.resolve(strict=True), "Linked run folder")
        directory = os.open(root, flags | os.O_DIRECTORY)
        try:
            fd = os.open(EVENTS, flags | mode, 0o600, dir_fd=directory)
            with os.fdopen(fd, "r+b" if writing else "rb") as stream:
                fcntl.flock(fd, fcntl.LOCK_EX if writing else fcntl.LOCK_SH)
                info = os.fstat(fd)
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= MAX_JOURNAL,
                        "Linked, invalid or oversized journal")
                yield stream, directory
        finally:
            os.close(directory)
    except (OSError, RuntimeError):
        raise ValueError("Journal unavailable; preserve the run and hold dispatch") from None


def _publish(directory, name, data):
    """Atomic, replaceable projection. Never follow or write through a link."""
    temp = ".incoming-" + uuid.uuid4().hex
    fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
        os.replace(temp, name, src_dir_fd=directory, dst_dir_fd=directory)
    finally:
        try:
            os.unlink(temp, dir_fd=directory)
        except FileNotFoundError:
            pass


def _begin(data):
    fields(data, "packet run_id")
    return {"version": 2, "packet": match(data["packet"], HASH), "run_id": match(data["run_id"]),
            "seq": 0, "phase": 0, "step": "", "target": "", "member": "", "generation": 0,
            "connection_generation": 0, "recovery": "", "closed": False, "partial": False,
            "attempts": {}, "decisions": [], "context": {}, "history": {}, "render_start": None,
            "budgets": {"limits": LIMITS.copy(), "spent": dict.fromkeys(LIMITS, 0)}}


def _attempt(state, kind, data, now):
    admitting = kind == "admit"
    fields(data, "id tool fingerprint cost" + (" tool_use_id" if admitting else ""),
           "context" if admitting else "")
    check(state, "call", cost=match(data["cost"]))
    attempts = state["attempts"]
    key = match(data["id"])
    match(data["tool"])
    digest = match(data["fingerprint"], HASH)
    prior = attempts.get(key)
    if prior:
        require(admitting and prior["status"] == "planned"
                and all(prior[k] == data[k] for k in ("tool", "cost", "fingerprint")),
                "Duplicate or changed attempt")
    cost = data["cost"]
    if cost in recovery.EXPENSIVE:
        require(digest not in state["history"].get("blocked", [])
                and not any(a["fingerprint"] == digest and a["status"] in ("admitted", "unknown")
                            for a in attempts.values()), "Do not repeat an uncertain or inherited operation")
    row = {k: data[k] for k in ("id", "tool", "fingerprint", "cost")}
    row.update(seq=state["seq"], status="planned", observations=[])
    if admitting:
        tool_id = match(data["tool_use_id"])
        require(not any(a.get("tool_use_id") == tool_id for a in attempts.values()), "Duplicate host receipt")
        row.update(status="admitted", tool_use_id=tool_id, start_ms=now,
                   target=state["target"], member=state["member"], generation=state["generation"],
                   connection_generation=state["connection_generation"])
        if cost in recovery.EXPENSIVE:
            state["budgets"]["spent"][cost] += 1
    attempts[key] = row


def _charge(state, start, now, *clocks):
    """Clock reversal cannot supply a free call: consume the remaining allowance."""
    budgets = state["budgets"]
    elapsed = max(0, now - start)
    for clock in clocks:
        if now < start:
            budgets["spent"][clock] = max(budgets["spent"][clock], budgets["limits"][clock])
        else:
            budgets["spent"][clock] += elapsed
    return elapsed


def _finish(state, data, now):
    fields(data, "id status observations",
           "context tool_use_id digest result_digest response_digest error reason coverage time")
    row = state["attempts"].get(match(data["id"]))
    require(row and row["status"] == "admitted", "Missing or closed admission")
    require(data.get("tool_use_id", row["tool_use_id"]) == row["tool_use_id"], "Wrong host receipt")
    observations = data["observations"]
    require(data["status"] in STATUSES and isinstance(observations, list)
            and all(isinstance(o, dict) for o in observations)
            and (not observations or data["status"] == "succeeded"), "Invalid outcome or observations")
    clocks = ["research_ms" if row["cost"] == "research" else "deployment_ms"]
    if row["cost"] == "explain":
        clocks.append("explain_ms")
    elapsed = _charge(state, row["start_ms"], now, *clocks)
    row.update({k: v for k, v in data.items() if k != "context"})
    # An interruption may be discovered long after dispatch stopped. This
    # interval is accounting exposure, never a server latency measurement.
    uncertain = data["status"] == "unknown" or now < row["start_ms"]
    row.update(seq=state["seq"], end_ms=now, charged_ms=elapsed,
               elapsed_ms=None if uncertain else elapsed, timing="uncertain" if uncertain else "host-wall")


def _interrupt(state, now):
    for row in state["attempts"].values():
        if row["status"] == "admitted":
            _finish(state, {"id": row["id"], "status": "unknown", "observations": []}, now)
    if state["render_start"] is not None:
        _charge(state, state["render_start"], now, "rendering_ms")
        state["render_start"] = None


def _transition(state, kind, data, now):
    if kind in ("compact", "abandon"):
        fields(data, "")
        _interrupt(state, now)
        if kind == "compact":
            state["generation"] += 1
            state["recovery"] = "pending"
        else:
            state.update(closed=True, abandoned=True)
        return
    if kind == "identity":
        fields(data, "target member")
        check(state, "identity")
        target = history.stable(data["target"])
        require(not state["target"] or target == state["target"], "Changed deployment; start fresh preflight")
        member = text(data["member"], 256) if data["member"] != "" else ""
        if not state["target"] or member != state["member"]:
            state["connection_generation"] += 1
        state.update(target=target, member=member, recovery="")
        return
    check(state, kind, partial=data.get("partial", False))
    if kind == "resume":
        fields(data, "")
        state["recovery"] = "identity" if state["target"] else ""
    elif kind == "step":
        fields(data, "title")
        state["step"] = text(data["title"], 256)
    elif kind == "phase":
        fields(data, "phase")
        phase = data["phase"]
        require(type(phase) is int and state["phase"] <= phase <= min(6, state["phase"] + 1)
                and (phase == 0 or state["target"]), "Invalid phase or missing target")
        if state["phase"] != phase:
            state.update(phase=phase, step="")
    elif kind == "final":
        fields(data, "partial", "manifest")
        require(type(data["partial"]) is bool, "Expected a partial flag")
        if "manifest" in data:
            state["manifest"] = match(data["manifest"], HASH)
        state.update(closed=True, partial=data["partial"])
    elif kind == "decision":
        fields(data, "hypothesis status reason next", "contrary evidence")
        for k in ("hypothesis", "reason", "next", "contrary"):
            if k in data:
                text(data[k], 512)
        require(data["status"] in ("accepted", "rejected", "pending", "held", "inconclusive"),
                "Invalid hypothesis status")
        evidence = data.get("evidence", [])
        require(isinstance(evidence, list) and all(match(e) for e in evidence), "Invalid evidence pointers")
        state["decisions"].append({**data, "seq": state["seq"]})
    elif kind == "render_start":
        fields(data, "")
        state["render_start"] = now
    elif kind == "render_end":
        fields(data, "")
        _charge(state, state["render_start"], now, "rendering_ms")
        state["render_start"] = None
    else:
        raise ValueError("Unknown transition")


def _context(state, context, source):
    """Coordinator metadata may change, but only the host can create consent."""
    require(isinstance(context, dict), "Invalid coordinator context")
    previous = state["context"]
    if source != "host":
        protected = {"grant", "provenance"}
        if context.get("guard") == "observed":
            protected.add("guard")
        if context.get("approved"):
            protected.update(("approved", "config", "inventory_digest"))
        for key in protected:
            if context.get(key) is not None:
                require(_encode(previous.get(key)) == _encode(context[key]), "Host authorization required")
    state["context"] = context


def _apply(state, event):
    """Replay a verified event with exactly the admission-time transition rules."""
    fields(event, "version seq prev at_ms kind source data")
    kind, data, source, now = (event[k] for k in ("kind", "data", "source", "at_ms"))
    require(event["version"] == 2 and type(now) is int and now >= 0 and type(event["seq"]) is int
            and event["seq"] == state.get("seq", 0) + 1 and event["prev"] == state.get("head", "")
            and isinstance(data, dict) and isinstance(kind, str), "Unexpected journal event or sequence")
    require(source in ("helper", "host") and (source == "host" or kind not in ("admit", "outcome", "budget")),
            "Host receipt required")
    if not state:
        require(kind == "init", "Missing initial event")
        state.update(_begin(data))
        state["seq"] = 1
        return
    require(not state["closed"], "Run already closed")
    state["seq"] += 1
    if kind in ("plan", "admit"):
        _attempt(state, kind, data, now)
    elif kind == "outcome":
        _finish(state, data, now)
    elif kind == "cancel":
        fields(data, "id")
        row = state["attempts"].get(match(data["id"]))
        require(row and row["status"] == "planned", "Cancel only a proven unsent plan")
        row.update(seq=state["seq"], status="cancelled", unsent=True)
    elif kind == "budget":
        fields(data, "limits", "context")
        limits = data["limits"]
        require(isinstance(limits, dict) and limits and limits.keys() <= LIMITS.keys()
                and all(type(v) is int and 0 <= v <= 10**12 for v in limits.values())
                and limits.get("global-log", 1) <= 1, "Invalid budget limit")
        state["budgets"]["limits"].update(limits)
    elif kind == "inherit":
        history.apply(state, data)
    elif kind == "context":
        fields(data, "context")
    else:
        _transition(state, kind, data, now)
    if "context" in data:
        _context(state, data["context"], source)


def _replay(stream):
    state = {}
    while line := stream.readline(MAX_EVENT + 1):
        require(len(line) <= MAX_EVENT and line.endswith(b"\n"), "Torn or oversized journal record")
        try:
            record = json.loads(line)
            require(isinstance(record, dict) and _encode(record) + b"\n" == line, "Invalid record encoding")
            digest = record.pop("hash", None)
            require(digest == sha(_encode(record)), "Journal checksum mismatch")
            _apply(state, record)
            state["head"] = digest
        except (RecursionError, TypeError, KeyError, UnicodeError, ValueError):
            raise ValueError("Journal cannot be reconciled; hold dispatch") from None
    require(state, "Empty journal")
    return state


def _write(stream, directory, state, kind, data, source):
    event = {"version": 2, "seq": state.get("seq", 0) + 1, "prev": state.get("head", ""),
             "at_ms": _now(), "kind": kind, "source": source, "data": data}
    _apply(state, event)
    state["head"] = sha(_encode(event))
    line = _encode({**event, "hash": state["head"]}) + b"\n"
    require(len(line) <= MAX_EVENT and stream.tell() + len(line) <= MAX_JOURNAL, "Journal size limit")
    require(stream.write(line) == len(line), "Short journal write")
    stream.flush()
    os.fsync(stream.fileno())
    if kind == "init":
        os.fsync(directory)
    # A projection failure must never invite a retry of a committed admission.
    try:
        _publish(directory, "snapshot.json", _encode(state) + b"\n")
        _publish(directory, "RECOVERY.md", recovery.brief(state).encode())
    except OSError:
        pass
    return state


def init(root, packet_digest):
    """Initialize an existing, private run directory exactly once."""
    data = {"packet": match(packet_digest, HASH), "run_id": uuid.uuid4().hex}
    with _locked(root, writing=True, creating=True) as (stream, directory):
        return _write(stream, directory, {}, "init", data, "helper")


def load(root):
    """Rebuild from the journal only. Missing or damaged events are a hold."""
    with _locked(root) as (stream, _):
        return _replay(stream)


def append(root, kind, data, *, source="helper", expected_seq=None):
    """Compare and append under one lock. No nested locks across sibling runs."""
    data = _copy(data)
    if kind == "inherit":
        fields(data, "source")
        data = history.collect(root, data["source"])
    with _locked(root, writing=True) as (stream, directory):
        state = _replay(stream)
        require(expected_seq is None or type(expected_seq) is int and expected_seq == state["seq"],
                "Stale journal sequence; reload before retrying")
        return _write(stream, directory, state, kind, data, source)
