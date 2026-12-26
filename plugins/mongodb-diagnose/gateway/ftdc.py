"""Read MongoDB's flight recorder (FTDC): one sample a second, written by the server itself, from before anyone looked.

Format, from MongoDB's own source notes (src/mongo/db/ftdc/README.md): a file is a run of BSON documents.
type 1 holds zlib data: a reference document, the number of metrics and of further samples, then every metric's
differences in turn, as varints, with runs of zeros shortened. The format is internal to MongoDB and may change.
"""
import re
import struct
import zlib
from bisect import bisect_right
from datetime import datetime, timezone
from functools import lru_cache
from itertools import accumulate, islice
from pathlib import Path

from basics import Unavailable, check, label

MAX_FILE = 64 << 20
MAX_CHUNK = 8 << 20       # unpacked; a real one is well under 2 MB
MAX_FILES = 200
MAX_SAMPLES = 10_000      # in one chunk; the server writes 300
MAX_METRICS = 100_000     # in one chunk; a real server has a few thousand
MAX_SERIES = 400          # wanted series in one chunk; a real server has about 40
MAX_POINTS = 2_000_000    # kept in memory. Past this, every second sample is dropped


class Damaged(ValueError):
    pass


def _cstring(data, at):
    end = data.index(b"\0", at)
    return data[at:end].decode("utf-8", "replace"), end + 1


def _length(data, at, least=0):
    """A stored length. A negative one would send the reader backwards, for ever."""
    size = struct.unpack_from("<i", data, at)[0]
    if size < least or at + size > len(data):
        raise Damaged
    return size


def numbers(data, at=0, prefix=""):
    """Walk one BSON document and yield (path, value) for each metric, in FTDC's order."""
    size = struct.unpack_from("<i", data, at)[0]
    end = at + size - 1
    if size < 5 or end >= len(data) or data[end]:
        raise Damaged
    at += 4
    while at < end:
        kind = data[at]
        name, at = _cstring(data, at + 1)
        name = prefix + name
        if len(name) > 1000:         # nested names repeat their parents, so a tiny file could fill the memory
            raise Damaged
        if kind == 0x01:
            value = struct.unpack_from("<d", data, at)[0]
            yield name, int(value) if abs(value) < 2 ** 63 else 0
            at += 8
        elif kind in (0x03, 0x04):
            yield from numbers(data, at, name + ".")
            at += _length(data, at, 5)
        elif kind == 0x08:
            yield name, data[at]
            at += 1
        elif kind in (0x09, 0x12):
            yield name, struct.unpack_from("<q", data, at)[0]
            at += 8
        elif kind == 0x10:
            yield name, struct.unpack_from("<i", data, at)[0]
            at += 4
        elif kind == 0x11:
            low, high = struct.unpack_from("<II", data, at)
            yield name, high
            yield name + ".i", low
            at += 8
        elif kind in (0x02, 0x0D, 0x0E):
            at += 4 + _length(data, at)
        elif kind == 0x05:
            at += 5 + _length(data, at)
        elif kind == 0x07:
            at += 12
        elif kind == 0x13:
            at += 16
        elif kind == 0x0B:
            _, at = _cstring(data, at)
            _, at = _cstring(data, at)
        elif kind not in (0x06, 0x0A, 0xFF, 0x7F):
            raise Damaged


STEP = re.compile(rb"\x00[\x80-\xff]*[\x00-\x7f]|[\x80-\xff]*[\x01-\x7f]")      # a run of zeros, or one difference


def _varint(data):
    if len(data) > 10:
        raise Damaged
    value = 0
    for place, byte in enumerate(data):
        value |= (byte & 0x7F) << 7 * place
    return value


class _Lengths(dict):
    """How many samples each kind of step covers. Most steps repeat, so each is worked out once."""

    def __missing__(self, step):
        self[step] = found = 1 if step[0] else _varint(step[1:]) + 1
        return found


def chunk(data, wanted):
    """Decode one metric chunk to {path: [values]}, keeping only the wanted paths."""
    if len(data) < 5 or struct.unpack_from("<I", data)[0] > MAX_CHUNK:
        raise Damaged
    unpacker = zlib.decompressobj()
    raw = unpacker.decompress(data[4:], MAX_CHUNK)
    if unpacker.unconsumed_tail:
        raise Damaged
    size = struct.unpack_from("<i", raw)[0]
    first = list(islice(numbers(raw), MAX_METRICS + 1))
    metrics, samples = struct.unpack_from("<II", raw, size)
    if metrics != len(first) or metrics > MAX_METRICS or samples > MAX_SAMPLES:
        raise Damaged
    # The differences form one long column: all samples of the first metric, then of the second. Only a few dozen of
    # some thousand metrics matter here, so find where each step ends first and decode just the wanted stretches.
    body = raw[size + 8:]
    steps = STEP.findall(body)
    if sum(map(len, steps)) != len(body):
        raise Damaged
    ends = list(accumulate(map(_Lengths().__getitem__, steps)))
    if samples and (not ends or ends[-1] < metrics * samples):
        raise Damaged
    series = {}
    for place, (name, value) in enumerate(first):
        if not wanted(name):
            continue
        if len(series) >= MAX_SERIES:
            raise Damaged
        keep, start, stop = [value], place * samples, (place + 1) * samples
        i = bisect_right(ends, start)
        while start < stop:
            if steps[i][0]:
                value = (value + _varint(steps[i])) & 0xFFFFFFFFFFFFFFFF
                value = value - (1 << 64) if value >> 63 else value
            upto = min(ends[i], stop)        # a run of zeros can cross from one metric into the next
            keep.extend([value] * (upto - start))
            start, i = upto, i + 1
        series[name] = keep
    return series


def documents(data):
    """The outer documents: (type, start in ms, metric bytes or None)."""
    at = 0
    while at < len(data):
        size = _length(data, at, 5)
        start = kind = body = None
        inner, end = at + 4, at + size - 1
        while inner < end:
            tag = data[inner]
            name, inner = _cstring(data, inner + 1)
            if tag == 0x09:
                start = struct.unpack_from("<q", data, inner)[0]
                inner += 8
            elif tag == 0x10:
                value = struct.unpack_from("<i", data, inner)[0]
                kind = value if name == "type" else kind
                inner += 4
            elif tag == 0x05:
                length = _length(data, inner)
                body = data[inner + 5:inner + 5 + length]
                inner += 5 + length
            elif tag in (0x03, 0x04):
                inner += _length(data, inner, 5)
            else:
                raise Damaged
        yield kind, start, body
        at += size


def _spans(data):
    """The metric chunks as (start, start of the next one or None, bytes). What comes before damage is still returned."""
    held = problem = None
    try:
        for kind, start, body in documents(data):
            if kind != 1:
                continue
            if start is None or body is None:
                raise Damaged
            if held:
                yield held[0], start, held[1]
            held = start, body
    except (Damaged, struct.error, ValueError, IndexError) as error:
        problem = error
    if held:
        yield held[0], None, held[1]
    if problem:
        raise problem


# What each series means to a person. "rate" counters are shown per second.
SERIES = [
    (r"serverStatus\.opcounters\.(insert|query|update|delete|getmore|command)$", "{0} operations", "per second", "rate"),
    (r"serverStatus\.connections\.current$", "open connections", "connections", "level"),
    (r"serverStatus\.connections\.active$", "active connections", "connections", "level"),
    (r"serverStatus\.globalLock\.currentQueue\.(readers|writers)$", "{0} waiting for a lock or ticket", "operations", "level"),
    (r"serverStatus\.queues\.execution\.(read|write)\.normalPriority\.queueLength$", "{0}s queued for a ticket", "operations", "level"),
    (r"serverStatus\.queues\.execution\.(read|write)\.normalPriority\.totalTimeQueuedMicros$", "time {0}s spent queued", "ms per second", "micros"),
    (r"serverStatus\.opLatencies\.(reads|writes)\.latency$", "total time in {0}", "ms per second", "micros"),
    (r"serverStatus\.metrics\.queryExecutor\.scannedObjects$", "documents examined", "per second", "rate"),
    (r"serverStatus\.metrics\.queryExecutor\.collectionScans\.nonTailable$", "whole-collection reads", "per second", "rate"),
    (r"serverStatus\.metrics\.operation\.scanAndOrder$", "in-memory sorts", "per second", "rate"),
    (r"serverStatus\.metrics\.document\.returned$", "documents returned", "per second", "rate"),
    (r"serverStatus\.wiredTiger\.cache\.bytes currently in the cache$", "cache in use", "bytes", "level"),
    (r"serverStatus\.wiredTiger\.cache\.tracked dirty bytes in the cache$", "unsaved data in the cache", "bytes", "level"),
    (r"serverStatus\.wiredTiger\.cache\.bytes read into cache$", "read from disk into the cache", "bytes per second", "rate"),
    (r"serverStatus\.wiredTiger\.cache\.pages evicted by application threads$", "pages evicted by queries themselves", "per second", "rate"),
    (r"serverStatus\.transactions\.currentOpen$", "open transactions", "transactions", "level"),
    (r"serverStatus\.metrics\.operation\.writeConflicts$", "write conflicts", "per second", "rate"),
    (r"serverStatus\.mem\.resident$", "memory in use by mongod", "MB", "level"),
    (r"systemMetrics\.cpu\.(user|iowait)_ms$", "CPU time ({0})", "ms per second", "rate"),
    (r"systemMetrics\.disks\.([\w-]+)\.io_time_ms$", "disk {0} busy", "ms per second", "rate"),
    (r"serverStatus\.extra_info\.page_faults$", "page faults", "per second", "rate"),
]
COMPILED = [(re.compile(r"(?:^|\.)" + pattern), *rest) for pattern, *rest in SERIES]
CLOCK = re.compile(r"^start$")


@lru_cache(20_000)      # every chunk repeats the same few thousand names
def _wanted(name):
    return bool(CLOCK.search(name)) or any(p.search(name) for p, *_ in COMPILED)


def files(folder):
    folder = Path(folder)
    found = sorted(folder.glob("metrics.*")) if folder.is_dir() else [folder]
    check(found and folder.exists() and not any(p.is_symlink() for p in found),
          "Give the path of a diagnostic.data folder, or of one metrics file copied from it.")
    # metrics.interim repeats the newest samples until they are written out, so it is read last.
    return [p for p in found if p.name != "metrics.interim"][-MAX_FILES:] + [p for p in found if p.name == "metrics.interim"]


def read(folder, start=None, end=None):
    """Return {path: [(second, value)]} in time order, and the names of files that were damaged. What came before
    the damage is kept."""
    series, bad, newest, kept_points, step = {}, [], 0, 0, 1
    for path in files(folder):
        try:
            if not path.is_file():      # a running server replaces metrics.interim and deletes its oldest file
                continue
            check(path.stat().st_size <= MAX_FILE, "A metrics file is larger than 64 MB.")
            data = path.read_bytes()
            for first, following, body in _spans(data):
                if end and first / 1000 > end or start and following and following / 1000 < start:
                    continue
                values = chunk(body, _wanted)
                clock = next((values[k] for k in values if CLOCK.search(k)), None)
                if not clock or start and clock[-1] / 1000 < start:
                    continue
                last = newest
                for name, row in values.items():
                    if CLOCK.search(name):
                        continue
                    kept = series.setdefault(name, [])
                    fresh = [(ms / 1000, v) for ms, v in zip(clock, row)
                             if ms > last and (not start or ms / 1000 >= start) and (not end or ms / 1000 <= end)][::step]
                    kept.extend(fresh)
                    kept_points += len(fresh)
                newest = max(newest, clock[-1])
                if kept_points > MAX_POINTS:      # counters lose nothing by this, and levels only their shortest spikes
                    series, step = {name: points[::2] for name, points in series.items()}, step * 2
                    kept_points = sum(map(len, series.values()))
        except (zlib.error, struct.error, ValueError, IndexError, RecursionError, OverflowError) as error:
            if type(error).__name__ == "Refused":
                raise
            bad.append(path.name)
    if not series:
        raise Unavailable("No samples could be read" + (f" ({len(bad)} damaged or unknown files)." if bad else " in that time window."))
    return series, bad


def _meaning(name):
    for pattern, title, unit, how in COMPILED:
        if found := pattern.search(name):
            return title.format(*found.groups()), unit, how
    return None


def summarise(series):
    """Per metric: the usual level (median), the peak and when it happened, over short buckets."""
    rows, first, last = [], None, None
    for name, points in series.items():
        title, unit, how = _meaning(name)
        if how != "level":
            divide = 1000 if how == "micros" else 1
            pairs = [(b[0], (b[1] - a[1]) / (b[0] - a[0]) / divide) for a, b in zip(points, points[1:]) if b[0] > a[0]]
            points = [(t, v) for t, v in pairs if v >= 0]      # a negative step is a restart, not work
        if len(points) < 3:
            continue
        begin, finish = points[0][0], points[-1][0]
        first, last = min(first or begin, begin), max(last or finish, finish)
        width = max(5, (finish - begin) / 60)
        groups = {}
        for moment, value in points:
            groups.setdefault(int((moment - begin) / width), []).append(value)
        means = {k: sum(v) / len(v) for k, v in groups.items()}
        ordered = sorted(means.values())
        usual, peak = ordered[len(ordered) // 2], max(means, key=means.get)
        rows.append({"metric": title, "unit": unit, "usual": usual, "peak": means[peak], "peak_at": begin + peak * width, "seconds": width})
    return rows, first, last


def moment(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def timeline(folder, start=None, end=None):
    """What moved, how far from its usual level, and in which order. Order is a clue to cause, not proof."""
    series, bad = read(folder, start, end)
    rows, first, last = summarise(series)
    if not rows:
        raise Unavailable("Too few samples to tell a peak from the usual level. " + (
            f"These files are damaged or unknown, so samples may be missing: {', '.join(label(name) for name in bad[:5])}." if bad
            else "Use a window of at least ten seconds."))
    moved = []
    for row in rows:
        floor = 1 << 20 if row["unit"].startswith("bytes") else 1
        if row["peak"] >= 2 * row["usual"] + floor:
            moved.append(row)
    moved.sort(key=lambda r: r["peak_at"])
    return moved, [r for r in rows if r not in moved], first, last, bad
