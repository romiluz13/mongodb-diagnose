"""Inspect one predecessor without modifying it or importing permission state."""

import os
import re
import stat
from pathlib import Path

import recovery
from contracts import HASH, check, fields, match, sha, text


def stable(target):
    """Accept a deployment key, never a URI, member fallback or database list."""
    target = text(target, 256)
    check(target == target.strip() and target.casefold() not in (
        "unknown", "n/a", "none", "-", "not recorded", "not shown", "not available", "unconfirmed",
        "configured", "host", "hostless", "default", "preconfigured", "unavailable", "not-shown")
        and not re.search(r"(?i)(?:^|[ ,])databases?(?:[ :=]|$)", target)
        and "," not in target, "Stable configured deployment identity required")
    return target


def _read(path):
    """Legacy files are untrusted text, not proof of execution or identity."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(fd)
        check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 2_000_000,
              "Invalid legacy file")
        data = file.read(info.st_size + 1)
        check(len(data) == info.st_size, "Legacy history changed during read")
        return data


def _legacy(root):
    paths = [root / "STATE.md", root / "VALIDATION.md"]
    evidence = root / "evidence"
    check(not evidence.is_symlink(), "Linked evidence folder")
    if evidence.exists():
        check(evidence.is_dir(), "Invalid evidence folder")
        for path in evidence.iterdir():
            if re.fullmatch(r"E-[1-9][0-9]*\.md", path.name):
                paths.append(path)
                check(len(paths) <= 4098, "Too many legacy records")
    fingerprints = {}
    calls = 0
    for path in sorted(paths):
        data = _read(path)
        fingerprints[path.relative_to(root).as_posix()] = sha(data)
        if path.parent == evidence:
            calls += sum(line.startswith(b"CALL:") for line in data.splitlines())
    return {"version": 1, "source": root.name, "verified": False, "calls": calls,
            "files": fingerprints, "hold": "Historical only; no verified identity, elapsed time or receipts"}


def constraints(context):
    """Only explicitly declared restrictions are portable, never free-form intake."""
    values = context.get("constraints", [])
    if isinstance(values, str):
        values = [values]
    check(isinstance(values, list), "Invalid constraint list")
    return [text(value, 256) for value in values]


def inspect(root: Path):
    """Return a read-only, grant-free summary. Legacy summaries are not activatable."""
    import journal

    try:
        check(root.absolute() == root.resolve(strict=True), "Invalid source path")
        path = root / journal.EVENTS
        if not path.exists() and not path.is_symlink():
            return _legacy(root)
        state = journal.load(root)
    except (OSError, RuntimeError):
        raise ValueError("Unreadable history") from None
    prior = state["history"]
    blocked = set(prior.get("blocked", []))
    unknown = prior.get("unknown", 0)
    for attempt in state["attempts"].values():
        if attempt["cost"] in recovery.EXPENSIVE and "tool_use_id" in attempt:
            blocked.add(attempt["fingerprint"])
        if attempt["status"] in ("admitted", "unknown"):
            unknown += 1
    restrictions = set(prior.get("constraints", []))
    enabled = {"documents=True", "query_text=True", "counts=True", "atlas=True", "allow_proposals=True"}
    restrictions.update(set(constraints(state["context"])) - enabled)
    return {"version": 2, "source": root.name, "verified": True, "closed": state["closed"],
            "run_id": state["run_id"], "target": state["target"], "head": state["head"],
            "packet": state["packet"], "spent": state["budgets"]["spent"],
            "constraints": sorted(restrictions), "blocked": sorted(blocked), "unknown": unknown}


def collect(root, source):
    """Read a named sibling only, before taking the destination write lock."""
    match(source, r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}")
    check(source != root.name, "Cannot inherit this run")
    summary = inspect(root.parent / source)
    check(summary["verified"] and summary["closed"], "Only a verified, closed journal can be inherited")
    return summary


def apply(state, data):
    """Replay pinned restrictions locally; no source or inherited receipts are trusted as live."""
    fields(data, "version source verified closed run_id target head packet spent constraints blocked unknown")
    recovery.check(state, "inherit")
    check(not state["history"] and state["phase"] == 0 and data["run_id"] != state["run_id"]
          and all(a["cost"] in ("identity", "research") for a in state["attempts"].values()),
          "Inherit once after fresh identity, before deployment work")
    check(data["version"] == 2 and data["verified"] is True and data["closed"] is True
          and stable(data["target"]) == state["target"], "Unverified or different deployment")
    for key in ("head", "packet"):
        match(data[key], HASH)
    check(isinstance(data["blocked"], list) and all(match(v, HASH) for v in data["blocked"])
          and type(data["unknown"]) is int and data["unknown"] >= 0, "Invalid operation history")
    constraints(data)
    spent = state["budgets"]["spent"]
    check(isinstance(data["spent"], dict) and data["spent"].keys() == spent.keys(),
          "Incompatible historical budgets")
    for key, value in data["spent"].items():
        check(type(value) is int and value >= 0, "Invalid historical budget")
        spent[key] += value
    state["history"] = data
