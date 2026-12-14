"""Anonymous public release checks. Never use local package managers or send installed versions.

Optional installed strings: mcp, skills, server, driver, fcv, driver_name, host,
and mcp_range (the installed skills' declared MCP constraint). Latest stable is
not an upgrade recommendation: compatibility needs separate evidence.
"""

import json
import re
from pathlib import Path

import research

UNKNOWN = "unknown"
SNAPSHOT = "versions.json"
GITHUB = "https://api.github.com/repos/{}/releases/latest"
MCP = GITHUB.format("mongodb-js/mongodb-mcp-server")
MCP_TAG = MCP.removesuffix("latest") + "tags/v"
CHANGELOG = "https://raw.githubusercontent.com/mongodb-js/mongodb-mcp-server/main/CHANGELOG.md"
SKILLS = GITHUB.format("mongodb/agent-skills")
SERVER = "https://www.mongodb.com/docs/manual/release-notes/"
# Historical tool-name/argument checks only. These are not runtime compatibility guarantees.
TESTED = {"mcp": ("2.1.2", "3.3.0"), "skills": ("1.2.1",), "server": ("8.0.38", "9.0.8")}
BASELINE = "Diagnose v1 SKILL.md tool names and arguments baseline"
DRIVERS = {
    "pymongo": "mongo-python-driver", "python": "mongo-python-driver",
    "node": "node-mongodb-native", "nodejs": "node-mongodb-native",
    "java": "mongo-java-driver", "go": "mongo-go-driver", "csharp": "mongo-csharp-driver",
    "ruby": "mongo-ruby-driver", "rust": "mongo-rust-driver", "php": "mongo-php-driver",
    "c": "mongo-c-driver", "cpp": "mongo-cxx-driver",
}
SERIES = r"(?:0|[1-9][0-9]{0,4})\.(?:0|[1-9][0-9]{0,4})"
RELEASE = SERIES + r"\.(?:0|[1-9][0-9]{0,5})"
CONSTRAINT = r"(\^|~|>=|<=|>|<|=)?(" + RELEASE + ")"


def _comparator(part):
    """A strict upper bound like <3 means <3.0.0, not <=3.x."""
    if re.fullmatch(r"<[1-9][0-9]{0,4}", part):
        part += ".0.0"
    return re.fullmatch(CONSTRAINT, part)


def _validate(installed):
    """Closed vocabulary prevents using a run document as an outbound URL or request template."""
    versions = {"mcp", "skills", "server", "driver", "fcv"}
    if not isinstance(installed, dict) or installed.keys() - versions - {"driver_name", "mcp_range", "host"}:
        raise ValueError("Unexpected installed version field")
    result = {}
    for key, value in installed.items():
        if not isinstance(value, str) or len(value) > 128:
            raise ValueError("Invalid installed version value")
        if value in ("", UNKNOWN):
            continue
        if key in versions:
            valid = re.fullmatch(f"v?(?:{SERIES}|{RELEASE})", value)
            value = value.removeprefix("v")
        elif key == "driver_name":
            valid = value in DRIVERS
        elif key == "host":
            valid = value in ("atlas", "self-managed")
        else:
            parts = value.split(" ")
            valid = len(parts) <= 4 and all(_comparator(part) for part in parts)
        if not valid:
            raise ValueError(f"Invalid installed {key}")
        result[key] = value
    return result


def _matches(version, constraint):
    """Test a stable three-part release against an explicit conjunction of comparators."""
    if not re.fullmatch(RELEASE, version) or not constraint:
        return False
    candidate = tuple(map(int, version.split(".")))
    for part in constraint.split(" "):
        op, required = _comparator(part).groups()
        bound = tuple(map(int, required.split(".")))
        # Caret constrains through the leftmost nonzero component; tilde through minor.
        prefix = next((i + 1 for i, n in enumerate(bound) if n), 3)
        if not {
            None: candidate == bound, "=": candidate == bound,
            "<": candidate < bound, ">": candidate > bound, "<=": candidate <= bound, ">=": candidate >= bound,
            "^": candidate >= bound and candidate[:prefix] == bound[:prefix],
            "~": candidate >= bound and candidate[:2] == bound[:2],
        }[op]:
            return False
    return True


def _release(text, expected_tag=None):
    """Accept a concrete stable release tag only, not a preview, branch or arbitrary name."""
    try:
        obj = json.loads(text)
    except (ValueError, RecursionError):
        return UNKNOWN
    if (not isinstance(obj, dict) or obj.get("draft", False) is not False
            or obj.get("prerelease", False) is not False):
        return UNKNOWN
    tag = obj.get("tag_name")
    if expected_tag and tag != expected_tag:
        return UNKNOWN
    if not isinstance(tag, str) or not re.fullmatch("[vr]?" + RELEASE, tag):
        return UNKNOWN
    return tag.lstrip("vr")


def _current(text):
    """Require one unambiguous current label on the server release-notes index."""
    candidates = set(re.findall(
        r"^## Current Stable Release[ \t]*\r?\n\s*\((" + SERIES + r")-series\)[ \t]*$",
        text.replace("*",""), re.MULTILINE | re.IGNORECASE))
    label = r"(?:current(?: stable| major)?(?: release| version)?|latest (?:stable|GA)(?: release)?)"
    for line in text.splitlines():
        if not re.search(label, line, re.IGNORECASE):
            continue
        if re.search(r"upcoming|preview|beta|candidate|pre-release", line, re.IGNORECASE):
            continue
        line = re.sub(r"\]\([^)]*\)", "]", line).strip("#*[]- ").replace("**", "")
        match = re.fullmatch(r"(?:MongoDB )?(?:Release Notes for MongoDB )?(" + SERIES +
                             r")(?: Release Notes)?[\] [(,:–-]+" + label + r"[). \]]*", line, re.IGNORECASE)
        if not match:
            match = re.fullmatch(label + r"[: –-]+(?:MongoDB )?(" + SERIES + r")[. ]*", line, re.IGNORECASE)
        if match:
            candidates.add(match[1])
    return candidates.pop() if len(candidates) == 1 else UNKNOWN


def _page(folder, url, old):
    """Reuse registered pages after digest verification; cache unavailability within this run."""
    if (isinstance(old, dict) and old.get("url") == url and old.get("source") == UNKNOWN
            and old.get("reason") == "public source unavailable"):
        return UNKNOWN, "", "public source unavailable"
    try:
        row, text, _ = research.save(folder, url)
    except research.Unavailable:
        return UNKNOWN, "", "public source unavailable"
    if row[2] != url and not (url == SERVER and row[2] == SERVER.rstrip("/") + ".md"):
        return row[0], "", "unexpected public redirect"
    return row[0], text, ""


def _mcp_compatibility(folder, item, constraint, old):
    """Report the highest evidenced in-range candidate, not a blanket support claim."""
    item["range"] = constraint or UNKNOWN
    latest = item["latest_stable"]
    if latest == UNKNOWN:
        return
    if not constraint:
        item["reason"] = "installed skills MCP range unknown"
        return
    if _matches(latest, constraint):
        item.update(latest_compatible=latest, compatible_source=item["source"], compatible_url=MCP,
                    reason="latest stable matches installed skills MCP range")
        return

    # A public changelog can suggest tags, but only an actual non-preview release counts.
    checks = item["candidate_checks"] = {}
    previous = old.get("candidate_checks", {}) if isinstance(old, dict) else {}

    def lookup(url):
        cached = previous.get(url) if isinstance(previous, dict) else None
        source, text, reason = _page(folder, url, cached)
        checks[url] = {"url": url, "source": source, "reason": reason}
        return source, text

    _, changelog = lookup(CHANGELOG)
    candidates = set(TESTED["mcp"])
    for line in changelog.splitlines()[:10_000]:
        match = re.match(r"^#{1,4}\s+\[?v?(" + RELEASE + r")(?=\]| |$)", line)
        if match:
            candidates.add(match[1])

    def order(version):
        return tuple(map(int, version.split(".")))

    eligible = [v for v in candidates if order(v) < order(latest) and _matches(v, constraint)]
    for candidate in sorted(eligible, key=order, reverse=True)[:3]:
        url = MCP_TAG + candidate
        source, text = lookup(url)
        if _release(text, "v" + candidate) == candidate:
            item.update(latest_compatible=candidate, compatible_source=source, compatible_url=url,
                        reason="highest verified in-range candidate among checked tags; not a runtime guarantee")
            return
        if not checks[url]["reason"]:
            checks[url]["reason"] = "stable release tag not confirmed"
    item["reason"] = "latest stable outside skills MCP range; no verified in-range release"


def _item(folder, key, url, previous, installed):
    version = installed.get(key, UNKNOWN)
    if url:
        source, text, reason = _page(folder, url, previous.get(key))
        latest = _current(text) if key == "server" else _release(text)
        if latest == UNKNOWN and not reason:
            reason = "stable release not identified"
    else:
        source, latest, reason = UNKNOWN, UNKNOWN, "driver name unknown"
    status = UNKNOWN
    if latest != UNKNOWN and version != UNKNOWN:
        width = len(latest.split("."))
        local = tuple(map(int, version.split(".")[:width]))
        remote = tuple(map(int, latest.split(".")))
        if len(local) == width:
            status = "current" if local == remote else "behind" if local < remote else "ahead"
    return {"installed": version, "url": url or UNKNOWN, "source": source, "status": status,
            "tested": list(TESTED.get(key, ())), "tested_source": BASELINE if key in TESTED else UNKNOWN,
            "compatible_source": UNKNOWN, "compatible_url": UNKNOWN,
            "latest_stable": latest, "latest_compatible": UNKNOWN, "reason": reason}


def check(root: Path, installed: dict) -> dict:
    """Return and atomically record source IDs, stable versions and evidenced compatibility."""
    installed = _validate(installed)
    driver = DRIVERS.get(installed.get("driver_name"))
    urls = {"mcp": MCP, "skills": SKILLS, "server": SERVER,
            "driver": GITHUB.format("mongodb/" + driver) if driver else None}
    with research.directory(root, write=True) as folder:
        raw = research.read(folder, SNAPSHOT)
        previous = json.loads(raw) if raw else {}
        if not isinstance(previous, dict) or previous.keys() - urls.keys():
            raise ValueError("Invalid version snapshot")
        result = {key: _item(folder, key, url, previous, installed) for key, url in urls.items()}
        mcp, skills = result["mcp"], result["skills"]
        _mcp_compatibility(folder, mcp, installed.get("mcp_range"), previous.get("mcp"))
        if skills["latest_stable"] != UNKNOWN:
            if skills["status"] == "current" and _matches(mcp["installed"], installed.get("mcp_range")):
                skills.update(latest_compatible=skills["latest_stable"], compatible_source=skills["source"],
                              compatible_url=SKILLS)
                skills["reason"] = "installed MCP matches this skills release's declared range"
            else:
                skills["reason"] = "latest skills release compatibility not verified"
        server = result["server"]
        server["fcv"] = installed.get("fcv", UNKNOWN)
        server["host"] = installed.get("host", UNKNOWN)
        server["reason"] = server["reason"] or "verify hosting support, FCV and upgrade path"
        server["compatibility_url"] = "https://www.mongodb.com/docs/mongodb-versions/"
        driver_info = result["driver"]
        driver_info["name"] = installed.get("driver_name", UNKNOWN)
        driver_info["reason"] = driver_info["reason"] or "verify driver and server compatibility"
        driver_info["compatibility_url"] = "https://www.mongodb.com/docs/drivers/compatibility/"
        research.write(folder, SNAPSHOT, (json.dumps(result, indent=2, sort_keys=True) + "\n").encode())
        return result
