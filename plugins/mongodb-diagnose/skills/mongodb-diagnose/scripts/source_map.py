"""Bounded source discovery and content-addressed code locators. Never run the app."""

import os
from pathlib import Path
import re

import claims
from contracts import check, match, read, relative, sha
from intake import local_roots

SKIP = {
    "mongodb-diagnostics",
    "node_modules",
    "dist",
    "build",
    "target",
    "vendor",
    "venv",
    "__pycache__",
    "coverage",
    "credentials",
    "secrets",
}
SOURCE = re.compile(
    r"(?:\.(?:js|mjs|cjs|ts|tsx|jsx|py|rb|go|rs|cs|java|kt|php|scala|swift|cpp|c|h|csproj)"
    r"|^(?:package(?:-lock)?\.json|yarn\.lock|bun\.lock|pnpm-lock\.yaml|requirements\.txt|"
    r"pyproject\.toml|uv\.lock|poetry\.lock|go\.mod|Cargo\.(?:lock|toml)|pom\.xml|"
    r"build\.gradle|Gemfile(?:\.lock)?|composer\.(?:json|lock)))$",
    re.I,
)


def eligible(name):
    """Use the same file rules for discovery, reads and code receipts."""
    return (
        all(not p.startswith(".") and p.lower() not in SKIP for p in name.split("/"))
        and SOURCE.search(name.split("/")[-1])
        and not re.search(r"credential|secret|passwd|password|private[-_]?key|token|id_rsa", name, re.I)
    )


def locate(root, ctx, args):
    check(ctx.get("approved"), "Confirm local source access")
    index = int(match(args[0], r"\d{1,3}"))
    roots = list(local_roots(root, ctx["config"].get("app_roots", [])))
    check(index < len(roots), "Unconfirmed application root")
    base = Path(roots[index])
    if len(args) == 4:
        name = relative(args[1])
        check(eligible(name) and (base / name).stat(follow_symlinks=False).st_nlink == 1, "Invalid source")
        start, end = (int(match(s, r"[1-9]\d{0,7}")) for s in args[2:])
        content = read(base, name).decode("utf-8").splitlines(keepends=True)
        check(1 <= start <= end <= len(content), "Invalid source coordinates")
        record = {
            "type": "code",
            "root": index,
            "path": name,
            "start": start,
            "end": end,
            "revision": claims.revision(base),
            "sha256": sha("".join(content[start - 1 : end]).encode()),
        }
        claims.code_receipt({"id": "R1", **record}, roots)
        return record
    offset = int(match(args[1], r"\d{1,6}")) if len(args) == 2 else 0
    paths = []
    scanned = 0
    errors = []
    for folder, dirs, files in os.walk(base, onerror=errors.append):
        scanned += len(dirs) + len(files)
        if scanned > 100_000:
            break
        dirs[:] = sorted(
            k for k in dirs if not k.startswith(".") and k.lower() not in SKIP and not (Path(folder) / k).is_symlink()
        )
        for filename in sorted(files):
            path = Path(folder) / filename
            name = path.relative_to(base).as_posix()
            if (
                eligible(name)
                and re.fullmatch(r"[\w./@+-]{1,512}", name)
                and not path.is_symlink()
                and path.is_file()
                and path.stat().st_nlink == 1
            ):
                paths.append(name)
    return {
        "paths": paths[offset : offset + 100],
        "eligible": len(paths),
        "offset": offset,
        "next": offset + 100 if len(paths) > offset + 100 else None,
        "incomplete": bool(errors) or scanned > 100_000,
    }
