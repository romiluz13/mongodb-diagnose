"""Small shared rules: refusals, numbers as MongoDB sends them, and names that are safe to show."""
import hashlib
import json
import math
import re
from datetime import datetime, timezone


class Refused(ValueError):
    """The request is outside what Diagnose does. The message says what is allowed instead."""


class Unavailable(ValueError):
    """The deployment or a file could not answer. The message is safe to show."""


def check(ok, message):
    if not ok:
        raise Refused(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else canonical(value)).hexdigest()


def number(value):
    """A finite number from plain JSON or MongoDB Extended JSON, else None."""
    if isinstance(value, dict) and value.keys() == {"high", "low", "unsigned"}:    # a Long that the MCP server did not convert
        high, low = value["high"], value["low"]
        return (high << 32) + (low & 0xFFFFFFFF) if type(high) is int and type(low) is int else None
    if isinstance(value, dict) and len(value) == 1:
        tag, raw = next(iter(value.items()))
        if tag not in ("$numberLong", "$numberInt", "$numberDouble", "$numberDecimal"):
            return None
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return None
        if math.isfinite(value) and value == int(value) and tag in ("$numberLong", "$numberInt"):
            value = int(raw)
    try:
        return value if type(value) in (int, float) and math.isfinite(value) else None
    except OverflowError:       # a whole number too long to be a measurement
        return None


def date(value):
    """An aware datetime from Extended JSON or an ISO string, else None."""
    if isinstance(value, dict):
        value = value.get("$date")
        if (ms := number(value)) is not None:
            try:
                return datetime.fromtimestamp(ms / 1000, timezone.utc)
            except (OverflowError, OSError, ValueError):
                return None
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def stamp(moment=None):
    return (moment or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# An object ID, a UUID, a phone number or an address inside a name.
_PRIVATE = re.compile(r"[0-9a-fA-F]{16,}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-|\d{9,}|\d{1,3}(?:[-.]\d{1,3}){3}")


def label(value):
    """A database, collection or index name. Names are outside text: anything unusual becomes a hash."""
    if isinstance(value, str) and re.fullmatch(r"[\w.$:+-]{1,120}", value) and not _PRIVATE.search(value):
        return value
    return "unusual-name-" + digest(str(value))[:8]


# A path segment can be data: usage.<userId>, a tenant key, an email used as a map key.
_VALUE = re.compile(r"@|^[0-9a-fA-F-]{16,}$|\d{4,}|^\d+$")


def path(value):
    """A field path with segments that look like values replaced by *."""
    if not isinstance(value, str) or len(value) > 256:
        return "*"
    return ".".join(part if re.fullmatch(r"\$?[\w$*-]{1,64}", part) and not _VALUE.search(part) else "*"
                    for part in value.split("."))


def keys(spec):
    """An index key pattern with safe field names, in order."""
    return {path(k): v if v in (1, -1) or isinstance(v, str) and re.fullmatch(r"[\w]{1,20}", v) else "*"
            for k, v in spec.items()} if isinstance(spec, dict) else {}


def show(value):
    """Numbers for people: 1,234 and 0.23, never 0.22999999."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, int) or value == int(value) and abs(value) < 1e15:
        return f"{int(value):,}"
    return f"{value:,.1f}" if abs(value) >= 100 else f"{value:.3g}"
