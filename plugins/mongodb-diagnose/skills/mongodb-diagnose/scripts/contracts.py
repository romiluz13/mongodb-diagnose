"""Shared boundary checks for offline Diagnose v2 artifacts (stdlib only)."""
import hashlib
import json
import math
import os
import re
import stat
import unicodedata
from datetime import datetime, timezone
from pathlib import Path


SCHEMA = 2
MAX_FILE = 8 * 1024 * 1024
HASH = r"[a-f0-9]{64}"
LABEL = r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}"
UNITS = {
    "count": "documents", "objects": "documents", "collections": "collections",
    "indexes": "indexes", "nindexes": "indexes", "size": "bytes", "dataSize": "bytes",
    "storageSize": "bytes", "totalIndexSize": "bytes", "indexSize": "bytes",
    "avgObjSize": "bytes", "freeStorageSize": "bytes", "nreturned": "documents",
    "totalKeysExamined": "keys", "totalDocsExamined": "documents",
    "executionTimeMillis": "ms", "nReturned": "documents", "fieldsCount": "fields",
    "connections": "connections", "ops": "operations", "latency": "microseconds",
    "avgBytes": "bytes", "maxBytes": "bytes", "maxItems": "items", "n": "documents",
}
UNSAFE = re.compile(
    r"(?i)(?:\w+://|(?:password|passwd|secret|token|api[-_]?key|authorization)"
    r"\s*[:=]|\bbearer\s+|-----BEGIN [\w ]*PRIVATE KEY|[\w.-]+@[\w.-]+"
    r"|(?:^|[\s`'\"(=:])(?:/|[a-z]:[\\/]|~/|\.\./)|[\[\]<>]"
    r"|\b[\w.-]+\.mongodb\.net\b|\b(?:\d{1,3}\.){3}\d{1,3}\b|\\\\)"
)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def fields(row, required, optional=""):
    """Accept closed JSON records only, including on re-verification."""
    required = set(required.split())
    check(isinstance(row, dict) and required <= row.keys() <= required | set(optional.split()),
          "Missing or unexpected contract field")
    return row


def sequence(value, *, minimum=0, maximum=4096):
    check(isinstance(value, list) and minimum <= len(value) <= maximum, "Invalid list size")
    return value


def unique(rows, key="id"):
    result = {}
    for row in rows:
        check(isinstance(row, dict) and isinstance(row.get(key), str), "Missing reference ID")
        check(row[key] not in result, "Duplicate reference ID")
        result[row[key]] = row
    return result


def match(value, pattern=LABEL):
    check(isinstance(value, str) and re.fullmatch(pattern, value), "Invalid contract identifier")
    return value


def text(value, maximum=1024):
    """Fail closed on common private data and active Markdown, never echo rejected data."""
    check(isinstance(value, str) and 0 < len(value) <= maximum and value.strip()
          and not UNSAFE.search(unicodedata.normalize("NFKC", value))
          and all(c.isprintable() for c in value), "Expected one sanitized line of text")
    return value


def number(value):
    check(type(value) in (float, int) and abs(value) <= 1e100 and math.isfinite(value),
          "Expected a finite number")
    return value


def utc(value):
    match(value, r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("Invalid UTC timestamp") from None
    check(parsed.tzinfo == timezone.utc, "Expected UTC timestamp")
    return parsed


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    """Single byte representation for every generated JSON file."""
    return (json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False,
                       indent=2) + "\n").encode("utf-8")


def decode(data):
    def pairs(items):
        result = dict(items)
        check(len(result) == len(items), "Duplicate JSON key")
        return result

    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=pairs)
        check(encode(value) == data, "Non-canonical JSON")
        return value
    except (RecursionError, UnicodeError, ValueError):
        raise ValueError("Invalid handoff JSON") from None


def relative(name):
    """Require an unambiguous relative name before opening anything."""
    check(isinstance(name, str) and 1 <= len(name) <= 512 and "\\" not in name
          and all(part not in ("", ".", "..") and re.fullmatch(r"[\w.@+-]+", part)
                  for part in name.split("/")), "Invalid relative file name")
    return name


def read(root: Path, name: str, limit=MAX_FILE):
    """Read a bounded regular file beneath a supplied directory; never follow links."""
    parts = relative(name).split("/")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        directory = os.open(root, flags | os.O_DIRECTORY)
        try:
            for part in parts[:-1]:
                child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
                os.close(directory)
                directory = child
            with os.fdopen(os.open(parts[-1], flags, dir_fd=directory), "rb") as handle:
                info = os.fstat(handle.fileno())
                check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit,
                      "Artifact is not a bounded regular file")
                data = handle.read(limit + 1)
                check(len(data) == info.st_size, "Artifact changed during read")
                return data
        finally:
            os.close(directory)
    except OSError:
        raise ValueError("Missing or inaccessible artifact") from None
