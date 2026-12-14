"""Run-local public sources. Fetches use direct anonymous HTTPS, never a user's CLI or proxy."""

import os
import re
import stat
from contextlib import contextmanager
from datetime import UTC, datetime
from fcntl import LOCK_EX, flock
from hashlib import sha256
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from ssl import PROTOCOL_TLS_CLIENT, SSLContext
from urllib.parse import urljoin, urlsplit

MAX_BYTES = 12_000_000
SITE = ("/docs/", "/company/blog/", "/legal/", "/products/")
HEADER = ("# SOURCES\n\n| Id | Address asked | Address served | File | Note | "
          "Bytes | Fetched | UTM removed | SHA256 |\n|---|---|---|---|---|---|---|---|---|\n")
SERIES = r"[0-9]{1,3}\.[0-9]{1,3}"
REF = r"[A-Za-z0-9._-]+"
REPO = r"/(?:mongodb|mongodb-js)/[A-Za-z0-9._-]+"
BOOK = "SOURCES.md"


class Unavailable(ValueError):
    """A public lookup failed, as distinct from a damaged or unsafe local artifact."""


def _ref(value):
    return (re.fullmatch(REF, value) and value not in {".", "pull", "refs"}
            and not re.fullmatch("[0-9a-fA-F]+", value))


def allowed(address: str) -> str:
    """Canonical public URLs only; never echo a rejected URL or pass through arbitrary queries."""
    address = re.sub(r"^(https://)?mongodb\.com/", "https://www.mongodb.com/", address)
    blob = re.fullmatch(r"https://github\.com(" + REPO + r")/blob/([^/]+)/(.+)", address)
    if blob:
        address = f"https://raw.githubusercontent.com{blob[1]}/{blob[2]}/{blob[3]}"
    if len(address) > 4096 or ".." in address or not re.fullmatch(r"https://[A-Za-z0-9._~/#?=&-]+", address):
        raise Unavailable("address refused")
    _, host, path, query, _ = urlsplit(address)
    if "//" in path or "." in path.split("/"):
        raise Unavailable("address refused")
    if host == "www.mongodb.com":
        ok = path.startswith(SITE) and query in ("", "allTabs=true")
    elif host == "raw.githubusercontent.com":
        match = re.fullmatch(REPO + r"/([^/]+)/(.+)", path)
        ok = (not query and match and _ref(match[1]) and not any(
            re.fullmatch(r"[0-9a-fA-F]{7,40}", s) for s in match[2].split("/")))
    else:
        ok = (host == "api.github.com" and re.fullmatch(
            r"/repos" + REPO + r"/(?:releases/latest|releases/tags/[\w.-]+|contents(?:/[\w./-]*)?)", path)
            and (not query or query.startswith("ref=") and _ref(query[4:])))
    if not ok:
        raise Unavailable("address refused")
    return address


def _clean(url):
    path, _, query = url.partition("#")[0].partition("?")
    fields = query.split("&") if query else []
    kept = [part for part in fields if part.partition("=")[0] != "utm_source"]
    return allowed(path + ("?" + "&".join(kept) if kept else "")), len(fields) - len(kept)


def _get(url):
    """One bounded response. HTTPSConnection has no automatic redirects or credential lookup."""
    _, host, path, query, _ = urlsplit(url)
    # Explicit context: no ambient SSLKEYLOGFILE writes or client certificates.
    context = SSLContext(PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    conn = HTTPSConnection(host, timeout=30, context=context)
    try:
        conn.request("GET", path + ("?" + query if query else ""),
                     headers={"User-Agent": "mongodb-diagnose/2"})
        response = conn.getresponse()
        if response.status != 200:
            return response.status, response.getheader("Location", ""), b""
        data = response.read(MAX_BYTES + 1)
        if response.length or len(data) > MAX_BYTES:
            raise Unavailable("not saved (incomplete or oversized response)")
        return 200, "", data
    finally:
        conn.close()


def _request(url):
    removed = 0
    for _ in range(6):
        url, count = _clean(url)
        removed += count
        try:
            status, target, data = _get(url)
        except (OSError, HTTPException):
            raise Unavailable("not saved (network unavailable)") from None
        if not 300 <= status < 400 or not target:
            return status, url, removed, data
        # Reject ambiguous paths before urljoin can silently collapse dot or empty segments.
        if (not re.fullmatch(r"[A-Za-z0-9.:_~/#?=&-]+", target)
                or ".." in target or re.search(r"(?:^|/)\.(?:/|$)", target)
                or "//" in target.removeprefix("https://")):
            raise Unavailable("redirect refused")
        url = urljoin(url, target)
    raise Unavailable("not saved (too many redirects)")


@contextmanager
def _directory(parent, name, create=False):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
    try:
        fd = os.open(name, flags, dir_fd=parent)
    except OSError:
        raise ValueError("Missing or linked research directory") from None
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def directory(root: Path, *, write=False):
    """Anchor all I/O to open directory descriptors and serialize run-local writers."""
    with _directory(None, root) as base, _directory(base, "research", write) as folder:
        if write:
            flock(folder, LOCK_EX)
        yield folder


def read(folder, name):
    """Read a single regular file, rejecting links, devices and oversized artifacts."""
    if not re.fullmatch(r"[\w.-]+", name):
        raise ValueError("Invalid research filename")
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=folder)
    except FileNotFoundError:
        return b""
    except OSError:
        raise ValueError("Unreadable or linked research file") from None
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
            raise ValueError("Invalid research file")
        data = handle.read(MAX_BYTES + 1)
        if len(data) != info.st_size:
            raise ValueError("Research file changed during read")
        return data


def write(folder, name, data):
    """Publish complete bytes under a single filename without following a destination link."""
    if not re.fullmatch(r"[\w.-]+", name) or len(data) > MAX_BYTES:
        raise ValueError("Invalid research artifact")
    temp = ".incoming-" + os.urandom(12).hex()
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
        os.replace(temp, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        os.unlink(temp, dir_fd=folder)
        raise


def _rows(book):
    records = {}
    if book and not book.startswith(HEADER):
        raise ValueError("Invalid SOURCES.md header")
    for line in book.removeprefix(HEADER).splitlines():
        if not line.strip():
            continue
        row = [cell.strip() for cell in line.strip("|").split("|")]
        key = row[0]
        if (len(row) != 9 or key in records or not re.fullmatch(r"D-[1-9][0-9]{0,5}", key)
                or row[3] not in (f"pages/{key}.md", f"pages/{key}.txt")
                or not re.fullmatch(r"[a-f0-9]{64}", row[8])
                or not re.fullmatch(r"[0-9]{1,8}", row[5]) or not re.fullmatch(r"[0-9]{1,8}", row[7])
                or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", row[6])
                or not re.fullmatch(rf"(?:series {SERIES}|series not recorded in STATE\.md|"
                                    rf"different version: (?:the current manual|series {SERIES}), running {SERIES})?",
                                    row[4])):
            raise ValueError("Invalid SOURCES.md row")
        try:
            if any(_clean(url) != (url, 0) for url in row[1:3]):
                raise ValueError("Noncanonical source URL")
        except Unavailable:
            raise ValueError("Invalid source URL") from None
        records[key] = row
    return records


def sources(root: Path) -> dict[str, list[str]]:
    """Return the v1 ledger columns plus the digest of the saved searchable bytes."""
    if not (root / "research").exists():
        return {}
    with directory(root) as folder:
        return _rows(read(folder, BOOK).decode())


def _verified(folder, row):
    with _directory(folder, "pages") as pages:
        data = read(pages, row[3].removeprefix("pages/"))
    if not data or sha256(data).hexdigest() != row[-1]:
        raise ValueError("Saved source digest mismatch")
    return data.decode()


def verified_text(root: Path, row: list[str]) -> str:
    with directory(root) as folder:
        return _verified(folder, row)


def plain(text: str) -> str:
    return " ".join(text.split())


class _HTML(HTMLParser):
    """Produce searchable text without script and style bodies."""

    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden = True
        elif tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = False
        if tag in ("p", "li", "div", "h1", "h2", "h3", "h4", "h5", "h6", "tr"):
            self.parts.append("\n")
        elif tag in ("th", "td"):
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

    def convert(self, text):
        self.feed(text)
        self.close()
        return "".join(plain(line) + "\n" for line in "".join(self.parts).splitlines() if line.strip())


def _note(url, series, current):
    path = urlsplit(url).path
    match = re.match(rf"/docs/(v{SERIES}|manual)/", path)
    if not match or "/release-notes/" in path or path.endswith("/release-notes.md"):
        return ""
    if not series:
        return "series not recorded in STATE.md"
    manual = match[1] == "manual"
    got = current if manual else match[1][1:]
    if got == series:
        return "series " + series
    source = "the current manual" if manual else "series " + got
    return f"different version: {source}, running {series}"


def _candidates(url, series):
    path, sep, query = url.partition("?")
    if path.startswith("https://www.mongodb.com/docs/") and not path.endswith((".txt", "/docs/")):
        md = path.rstrip("/").removesuffix(".md") + ".md" + sep + query
        if series and "/docs/manual/" in md and not re.search(r"/release-notes(?:/|\.md)", md):
            yield md.replace("/docs/manual/", f"/docs/v{series}/", 1)
        if md != url:
            yield md
    yield url


def save(folder, url, series="", current=""):
    """Save or reuse a source while holding the research writer lock."""
    for value in (series, current):
        if not isinstance(value, str) or value and not re.fullmatch(SERIES, value):
            raise ValueError("Series and Current must be two numbers like 8.0")
    asked, removed = _clean(url)
    book = read(folder, BOOK).decode() or HEADER
    rows = _rows(book)
    candidates = list(_candidates(asked, series))
    for row in rows.values():
        if ((asked == row[1] or row[2] in candidates) and row[4] == _note(row[2], series, current)):
            return row, _verified(folder, row), True
    for i, candidate in enumerate(candidates):
        status, served, count, raw = _request(candidate)
        removed += count
        if (i == 0 and "/docs/manual/" in asked and f"/docs/v{series}/" in candidate
                and f"/docs/v{series}/" not in served and served not in candidates[1:]):
            continue
        if status == 200 and raw:
            break
    else:
        raise Unavailable(f"not saved ({status})")
    for row in rows.values():
        if served == row[2] and row[4] == _note(served, series, current):
            return row, _verified(folder, row), True
    text = raw.decode("utf-8", errors="replace")
    html = re.match(r"\s*<(!doctype|html)", text, re.IGNORECASE)
    if html:
        text = _HTML().convert(text)
    if not text.strip() or "\0" in text:
        raise Unavailable("not saved (not a text page)")
    data = text.encode()
    key = "D-" + str(max((int(k[2:]) for k in rows), default=0) + 1)
    name = key + (".md" if not html and urlsplit(served).path.endswith(".md") else ".txt")
    row = [key, asked, served, "pages/" + name, _note(served, series, current), str(len(raw)),
           datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), str(removed), sha256(data).hexdigest()]
    with _directory(folder, "pages", True) as pages:
        if html:
            write(pages, key + ".html", raw)
        write(pages, name, data)
    write(folder, BOOK, (book.rstrip() + "\n| " + " | ".join(row) + " |\n").encode())
    return row, text, False


def fetch(root: Path, url: str, series: str, current: str) -> str:
    """Fetch one official page and return its run-local identifier and applicability."""
    with directory(root, write=True) as folder:
        row, text, cached = save(folder, url, series, current)
    action = "cached" if cached else "saved"
    result = f"{row[0]} {action}: {row[3]}, {row[5]} bytes, from {row[2]}"
    if row[4]:
        result += " | " + row[4]
    if row[7] != "0":
        result += "\nutm_source parameters removed: " + row[7]
    if "Tab options on this page" in text[:3000] and "allTabs" not in row[2]:
        result += "\nthis rendering opens with a note on tabs: fetch it again with ?allTabs=true added"
    return result


def page_address(row):
    return re.sub(r"\.md(?=$|\?)", "/", row[2]) if "/docs/" in row[2] else row[2]


def quote(root: Path, args: list[str]) -> str:
    """Only issue a citation for an exact substring on a unique, digest-verified line."""
    match = re.fullmatch(r"(D-\d+)(?::(\d+))?", args[0]) if args else None
    words = " ".join(args[1:] if match else args).strip()
    rows = sources(root)
    if not 1 <= len(words) <= 512 or not words.isprintable() or '"' in words or (match and match[1] not in rows):
        raise ValueError('usage: quote [D-n[:line]] "exact words"')
    results = []
    for row in ([rows[match[1]]] if match else rows.values()):
        for n, line in enumerate(verified_text(root, row).splitlines(), 1):
            if words not in line or match and match[2] and str(n) != match[2]:
                continue
            results.append(f"{row[0]}:{n}  {line.strip()[:240]}")
            if match:
                if len(results) > 1:
                    raise ValueError("found multiple times; name the line\n" + "\n".join(results))
                note = f" ({row[4]})" if row[4].startswith("different") else ""
                citation = f'DOCUMENTED: "{words}" {page_address(row)} [{row[0]}:{n}]{note}'
            elif len(results) == 30:
                return "\n".join(results)
    if not results:
        raise ValueError("not found: quote only words in the saved page")
    return citation if match else "\n".join(results)
