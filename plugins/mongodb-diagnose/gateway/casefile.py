"""One diagnosis on disk: an append-only event file that is replayed, never a summary that is trusted.

Each line is signed, chained to the one before, with a key kept outside the project. A repository can
therefore not bring a ready-made case with it, and damage and torn writes are found.
"""
import fcntl
import hmac
import json
import os
import re
import stat
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from basics import Refused, check, canonical, digest, show, stamp

EVENTS = "events.jsonl"
LIMITS = {"read": 1500, "explain": 60, "run": 5, "log": 6}
NOTE_BYTES = 2000
CASE = r"\d{8}T\d{6}Z"
STATUSES = ("accepted", "pending", "inconclusive", "rejected")


def signing_key(data):
    """One secret per computer, made on first use."""
    file = Path(data) / "case-key"
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        key = file.read_bytes()
        check(len(key) == 32, f"The key file {file} is damaged. Remove it to start again. Older cases can then not be resumed.")
        return key
    with os.fdopen(fd, "wb") as stream:
        stream.write(key := os.urandom(32))
    return key


class Case:
    def __init__(self, folder, key):
        self.folder, self.key = Path(folder), key
        self.seq, self.head = 0, ""
        self.goal, self.identity, self.closed = "", None, False
        self.facts, self.citations, self.decisions, self.marks, self.predictions, self.gaps = {}, {}, [], [], [], []
        self.attempts, self.spent = {}, dict.fromkeys(LIMITS, 0)

    @staticmethod
    def base(project):
        base = Path(project).resolve(strict=True) / "mongodb-diagnostics"
        check(not base.is_symlink(), "mongodb-diagnostics is a link. Diagnose writes only to a real folder.")
        return base

    @classmethod
    def create(cls, project, goal, key):
        base = cls.base(project)
        base.mkdir(mode=0o700, exist_ok=True)
        try:
            with os.fdopen(os.open(base / ".gitignore", os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600), "w") as ignore:
                ignore.write("*\n")
        except FileExistsError:
            pass
        moment = datetime.now(timezone.utc)
        while True:
            folder = base / moment.strftime("%Y%m%dT%H%M%SZ")
            try:
                folder.mkdir(mode=0o700)
                break
            except FileExistsError:
                moment += timedelta(seconds=1)
        os.close(os.open(folder / EVENTS, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        case = cls(folder, key)
        case.add("open", {"id": uuid.uuid4().hex, "goal": goal})
        return case

    @classmethod
    def load(cls, project, name, key):
        check(isinstance(name, str) and re.fullmatch(CASE, name), "A case ID looks like 20261225T170000Z.")
        case = cls(cls.base(project) / name, key)
        with case._file(fcntl.LOCK_SH) as stream:
            case._replay(stream)
        check(case.seq, "The case file is empty.")
        # A read that was sent and never answered may still have run. It is not repeated.
        for row in case.attempts.values():
            if row["status"] == "sent":
                row["status"] = "unknown"
        return case

    @property
    def name(self):
        return self.folder.name

    def _file(self, lock):
        try:
            fd = os.open(self.folder / EVENTS, os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW)
        except OSError:
            raise Refused("No such case in this project.") from None
        stream = os.fdopen(fd, "r+b")
        if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_nlink != 1:
            stream.close()
            raise Refused("The case file is linked. Diagnose will not use it.")
        fcntl.flock(fd, lock)
        return stream

    def _sign(self, event):
        return hmac.new(self.key, canonical(event), "sha256").hexdigest()

    def _replay(self, stream):
        for line in stream:
            try:
                event = json.loads(line)
                claimed = event.pop("hash")
                ok = line.endswith(b"\n") and event["prev"] == self.head and event["seq"] == self.seq + 1
                signed = hmac.compare_digest(str(claimed), self._sign(event))
            except (ValueError, KeyError, TypeError, AttributeError):
                ok = signed = False
            check(signed or not ok or self.seq, "This case was not written by Diagnose on this computer, so its facts cannot be trusted. Open a new case.")
            ok = ok and signed
            check(ok, f"The case file is damaged after event {self.seq}. Start a new case and keep this folder.")
            self._apply(event)
            self.head = claimed

    def add(self, kind, data, files=None):
        """Append under a lock. A second writer's events make this copy stale, and that is an error, not a merge.
        Files that belong to the event are written only once this copy is known to be the newest."""
        check(not self.closed or kind in ("mark", "score"), "This case is finished. Open a new one.")
        with self._file(fcntl.LOCK_EX) as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            tail = b""
            if size:
                stream.seek(max(0, size - 200))
                tail = stream.read()
            check(not self.head and not size or self.head and f'"hash":"{self.head}"'.encode() in tail,
                  "Another session changed this case. Use open with resume to load it again.")
            for name, content in (files or {}).items():
                self._publish(name, content)
            event = {"seq": self.seq + 1, "prev": self.head, "at": stamp(), "kind": kind, "data": data}
            line = canonical({**event, "hash": self._sign(event)}) + b"\n"
            stream.write(line)
            stream.flush()
            os.fsync(stream.fileno())
        self._apply(json.loads(canonical(event)))
        self.head = self._sign(event)
        self._publish("CASE.md", self.note().encode())

    def _publish(self, name, data):
        temp = self.folder / f".incoming-{uuid.uuid4().hex}"
        temp.write_bytes(data)
        temp.chmod(0o600)
        temp.replace(self.folder / name)

    def _apply(self, event):
        kind, data = event["kind"], event["data"]
        self.seq = event["seq"]
        if kind == "open":
            self.goal = data["goal"]
        elif kind == "identity":
            self.identity = data
        elif kind == "sent":
            for row in data["reads"]:
                self.attempts[row["id"]] = {**row, "status": "sent"}
                self.spent[row["cost"]] += 1
        elif kind == "answered":
            for row in data["reads"]:
                self.attempts[row["id"]].update(status=row["status"], reason=row["reason"])
        elif kind == "facts":
            self.facts.update({row["id"]: row for row in data["facts"]})
        elif kind == "gap":
            self.gaps.append(data["line"])
        elif kind == "cite":
            self.citations[data["id"]] = data
        elif kind == "decision":
            self.decisions.append({**data, "seq": self.seq})
        elif kind == "report":
            self.predictions = data["predictions"]
            self.closed = True
        elif kind in ("mark", "score"):
            self.marks.append({**data, "kind": kind, "at": event["at"]})

    def send(self, cost, whats, call):
        """Record the reads, send them, record each outcome. An uncertain costly read is never sent twice."""
        check(self.spent[cost] + len(whats) <= LIMITS[cost],
              f"This case has used its {LIMITS[cost]} {cost} requests. Report what is known, or open a new case.")
        rows = [{"id": f"A{len(self.attempts) + i}", "cost": cost, "tool": what[0], "print": digest(what)} for i, what in enumerate(whats, 1)]
        if cost != "read":
            check(not any(a["print"] == r["print"] and a["status"] == "unknown" for a in self.attempts.values() for r in rows),
                  "This request was sent before and its outcome is unknown. It will not be sent again.")
        self.add("sent", {"reads": rows})
        results, outcomes = [], [{"id": r["id"], "status": "unknown", "reason": ""} for r in rows]
        try:
            results = call()
            outcomes = [{"id": r["id"], "status": "failed" if why else "answered", "reason": why or ""} for r, (_, why) in zip(rows, results)]
        except TimeoutError:
            results = [(None, "no answer in time; the outcome is unknown")] * len(rows)
        finally:
            self.add("answered", {"reads": outcomes})
        return [(data, why, row["id"]) for (data, why), row in zip(results, rows)]

    def record(self, rows):
        """Give new facts their IDs and return them. Rows: metric, value, unit, on, member, window, source."""
        start = len(self.facts)
        facts = [{"id": f"F{start + i}", "at": stamp(), **row} for i, row in enumerate(rows, 1)]
        if facts:
            self.add("facts", {"facts": facts})
        return facts

    def gap(self, line):
        """Something that could not be read. It belongs in the report, also after the conversation is lost."""
        if line not in self.gaps and not self.closed:
            self.add("gap", {"line": line})

    def note(self):
        """The recovery note. The accepted cause comes first and is never dropped to make room."""
        current = {row["claim"]: row for row in self.decisions}
        lines = [f"# Case {self.name}{' (finished)' if self.closed else ''}", f"Goal: {self.goal}",
                 f"Continue with open(resume=\"{self.name}\"). This note grants nothing; the facts are in {EVENTS}."]
        rows = sorted(current.values(), key=lambda r: (STATUSES.index(r["status"]), -r["seq"]))
        body, dropped = "\n".join(lines) + "\n", {}
        for row in rows:
            full = f"- {row['status'].upper()}: {row['claim']}. Why: {row['why']} [{', '.join(row['evidence'])}]\n"
            short = f"- {row['status'].upper()}: {row['claim']} [{', '.join(row['evidence'][:4])}]\n"
            item = next((i for i in (full, short) if len((body + i).encode()) <= NOTE_BYTES - 160), None)
            if item is None and row["status"] == "accepted":
                item = f"- ACCEPTED: {row['claim'][:160]} [{', '.join(row['evidence'][:4])}]\n"
            if item:
                body += item
            else:
                dropped[row["status"]] = dropped.get(row["status"], 0) + 1
        if dropped:
            body += "More in the event file: " + ", ".join(f"{n} {status}" for status, n in dropped.items()) + "\n"
        left = ", ".join(f"{LIMITS[k] - v} {k}" for k, v in self.spent.items())
        return body + f"Facts: {len(self.facts)}. Requests left: {left}.\n"

    def fact_line(self, key):
        row = self.facts[key]
        return f"{key}: {row['metric']} = {show(row['value'])} {row['unit']} ({row['on']}, {row['member']}, {row['window']})"
