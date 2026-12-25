"""Sources a report may quote: an exact line of an official MongoDB page, or lines of the project's own code."""
import re
from hashlib import sha256
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from ssl import create_default_context
from urllib.parse import urljoin, urlsplit

from basics import Unavailable, check

MAX_PAGE = 12_000_000
SITE = ("/docs/", "/company/blog/", "/legal/", "/products/")
REPO = r"/(?:mongodb|mongodb-js)/[\w.-]+"
RELEASED = r"/(?:main|master|[rv]?\d{1,4}(?:\.\d{1,4}){0,2}(?:-rc\d{1,3})?)/.+"      # a pull request's text is anyone's text
PRIVATE = re.compile(r"(?:^|/)(?:\.[^/]*|.*(?:credential|secret|passwd|password|private[-_]?key|id_rsa|id_ed25519).*)(?:/|$)"
                     r"|\.(?:pem|p12|pfx|key|jks|kdbx|env)$", re.I)


def allowed(address):
    """Public official addresses only, with no query strings that could carry private data out."""
    check(isinstance(address, str), "Give the address of an official MongoDB page.")
    address = re.sub(r"^(?:https://)?mongodb\.com/", "https://www.mongodb.com/", address).partition("#")[0]
    if blob := re.fullmatch(r"https://github\.com(" + REPO + r")/blob/([^/]+)/(.+)", address):
        address = f"https://raw.githubusercontent.com{blob[1]}/{blob[2]}/{blob[3]}"
    ok = len(address) <= 2048 and ".." not in address and re.fullmatch(r"https://[A-Za-z0-9._~/?=-]+", address)
    parts = urlsplit(address if ok else "")
    ok = ok and "//" not in parts.path and (
        parts.netloc == "www.mongodb.com" and parts.path.startswith(SITE) and parts.query in ("", "allTabs=true")
        or parts.netloc == "raw.githubusercontent.com" and not parts.query and re.fullmatch(REPO + RELEASED, parts.path))
    check(ok, "Only official pages can be cited: www.mongodb.com/docs, /company/blog, /legal and /products, or files on a main or release branch of the mongodb and mongodb-js GitHub organisations.")
    return address


def _get(url):
    for _ in range(6):
        parts = urlsplit(url)
        connection = HTTPSConnection(parts.netloc, timeout=20, context=create_default_context())
        try:
            connection.request("GET", parts.path + ("?" + parts.query if parts.query else ""), headers={"User-Agent": "mongodb-diagnose"})
            response = connection.getresponse()
            if 300 <= response.status < 400 and response.getheader("Location"):
                url = allowed(urljoin(url, response.getheader("Location")))
                continue
            if response.status in (404, 410):
                return url, None
            if response.status != 200:
                raise Unavailable(f"The site answered with status {response.status}. The page may be fine: try again in a minute.")
            data = response.read(MAX_PAGE + 1)
            return url, data if len(data) <= MAX_PAGE else None
        except (OSError, HTTPException):
            raise Unavailable("The page could not be fetched. Check the network.") from None
        finally:
            connection.close()
    raise Unavailable("The page redirects too many times.")


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in ("script", "style")

    def handle_endtag(self, tag):
        self.hidden -= tag in ("script", "style") and self.hidden > 0
        if tag in ("p", "li", "div", "tr", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _plain(text):
    """Quotes are compared without Markdown emphasis, link targets or repeated spaces."""
    text = re.sub(r"\[([^\]]{0,500})\]\([^)]{0,2000}\)", r"\1", text[:20_000])
    return " ".join(re.sub(r"[`*]", "", text).split())


def page(url, series=""):
    """The running server's version of a manual page when there is one, otherwise the page itself."""
    url = allowed(url)
    tries = [url]
    if url.startswith("https://www.mongodb.com/docs/") and not url.endswith(".txt"):
        path, mark, query = url.partition("?")
        tries.insert(0, path.rstrip("/").removesuffix(".md") + ".md" + mark + query)
        if series and "/docs/manual/" in path and "/release-notes" not in path:
            tries.insert(0, tries[0].replace("/docs/manual/", f"/docs/v{series}/"))
    for attempt in tries:
        served, data = _get(attempt)
        if data:
            text = data.decode("utf-8", "replace")
            if re.match(r"\s*<(?:!doctype|html)", text, re.I):
                parser = _Text()
                parser.feed(text)
                text = "".join(parser.parts)
            return served, text
    raise Unavailable("The page does not exist or is not text.")


def document(url, quote, series):
    quote = _plain(quote) if isinstance(quote, str) else ""
    check(12 <= len(quote) <= 400, "Give the exact words to quote, 12 to 400 characters.")
    served, text = page(url, series)
    for n, line in enumerate(text.splitlines(), 1):
        if quote in _plain(line):
            found = re.search(r"/docs/v(\d+\.\d+)/", served)
            return {"url": served, "quote": quote, "line": n, "sha256": sha256(text.encode()).hexdigest(),
                    "applies_to": f"MongoDB {found[1]}" if found else "current page, version not stated"}
    wanted = {w for w in re.findall(r"[a-z]{4,}", quote.lower())}
    lines = {_plain(line) for line in text.splitlines()}
    near = sorted((l for l in lines if 12 <= len(l) <= 600), key=lambda l: -len(wanted & set(re.findall(r"[a-z]{4,}", l.lower()))) + len(l) / 1000)[:3]
    raise Unavailable("Those exact words are not on one line of the page. Copy from a real line. The closest are: " + " | ".join(l[:300] for l in near))


def code(project, file, start, end):
    check(isinstance(file, str) and not Path(file).is_absolute() and ".." not in Path(file).parts, "Give a file path inside the project.")
    check(not PRIVATE.search(file), "That file may hold secrets. Diagnose does not read it.")
    root = Path(project).resolve()
    path = root / file
    check(path.resolve() == path and path.is_file() and path.stat().st_size <= 4_000_000, "Give an ordinary source file inside the project.")
    check(type(start) is int and type(end) is int and 1 <= start <= end <= start + 200, "Give a range of up to 200 lines.")
    lines = path.read_bytes().splitlines(keepends=True)
    check(end <= len(lines), f"The file has {len(lines)} lines.")
    return {"file": file, "start": start, "end": end, "sha256": sha256(b"".join(lines[start - 1:end])).hexdigest()}
