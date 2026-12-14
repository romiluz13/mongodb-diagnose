#!/usr/bin/env python3
"""Regenerate the loader inventory, launcher pins and sorted skill manifest.

First regenerate scripts/forms.json with tools/forms.py. Run this command
without arguments to seal the reviewed source tree, or with --check in CI.
Neither operation imports or runs scripts from the skill under inspection.
"""

import argparse
from hashlib import sha256
import keyword
from pathlib import Path
import re
import sys


SKILL = Path(__file__).resolve().parents[1] / "plugins/mongodb-diagnose/skills/mongodb-diagnose"
MANIFEST = "scripts/MANIFEST.sha256"
LOADER = "scripts/packet.py"
LAUNCHERS = ("scripts/diag.py", "scripts/hook.py")
REQUIRED = {*LAUNCHERS, LOADER, "scripts/forms.json", "scripts/tools-policy.json",
            "SKILL.md", "references/shell-and-recording.md"}
POLICY = "agents/openai.yaml"


def _inventory(skill):
    """Enumerate only the flat, portable packet layout; reject ignored debris."""
    if skill.resolve() != skill or not skill.is_dir():
        raise ValueError("missing or linked skill directory")
    allowed_dirs = {"scripts", "references", "agents"}
    stack = [skill]
    files = {}
    while stack:
        for path in sorted(stack.pop().iterdir()):
            name = path.relative_to(skill).as_posix()
            if path.is_symlink():
                raise ValueError(f"linked skill member {name}")
            if path.is_dir() and name in allowed_dirs:
                stack.append(path)
                continue
            if not path.is_file() or path.stat().st_nlink != 1:
                raise ValueError(f"unexpected or linked skill member {name}")
            if name in (MANIFEST, POLICY):
                if name == POLICY and path.read_bytes() != b"policy:\n  allow_implicit_invocation: false\n":
                    raise ValueError(f"{POLICY} must set policy allow_implicit_invocation: false")
                continue
            if name not in REQUIRED and not re.fullmatch(
                    r"references/[\w-][\w.-]*\.md|scripts/[A-Za-z_]\w*\.py", name, re.ASCII):
                raise ValueError(f"unshipped skill member {name}")
            if path.suffix == ".py" and (path.stem in sys.stdlib_module_names or keyword.iskeyword(path.stem)
                                        or path.stem.startswith("__")):
                raise ValueError(f"invalid module name {path.stem}")
            files[name] = path.read_bytes()
    if not (skill / POLICY).is_file():
        raise ValueError(f"missing {POLICY}")
    if missing := REQUIRED - files.keys():
        raise ValueError("missing packet members: " + ", ".join(sorted(missing)))
    if len(set(name.lower() for name in files)) != len(files):
        raise ValueError("packet contains a case-insensitive name collision")
    return files


def _manifest(files):
    return "".join(f"{sha256(data).hexdigest()}  {name}\n"
                   for name, data in sorted(files.items())).encode("ascii")


def _pin(data, field, value):
    marker = field.encode() + rb""" = ["'](?:[a-f0-9]{64})?["']"""
    data, count = re.subn(rb"^" + marker + rb"[ \t]*(?:#.*)?$", f'{field} = "{value}"'.encode(),
                          data, flags=re.MULTILINE)
    if count != 1:
        raise ValueError(f"expected exactly one {field} assignment")
    return data


def _generated(files):
    """Normalize only the two loader pins so the digest graph stays acyclic."""
    normalized = files.copy()
    loader = normalized.pop(LOADER)
    for name in LAUNCHERS:
        normalized[name] = _pin(files[name], "PACKET_SHA256", "")
    digest = sha256(_manifest(normalized)).hexdigest()
    loader = _pin(loader, "INVENTORY_SHA256", digest)
    result = {LOADER: loader}
    for name in LAUNCHERS:
        result[name] = _pin(normalized[name], "PACKET_SHA256", sha256(loader).hexdigest())
    result[MANIFEST] = _manifest(files | result)
    return result


def build(skill: Path, *, check: bool):
    """Return canonical packet bytes, raising on any mismatch in check mode."""
    files = _inventory(skill)
    generated = _generated(files)
    if (skill / MANIFEST).exists():
        files[MANIFEST] = (skill / MANIFEST).read_bytes()
    changed = [name for name, data in generated.items() if files.get(name) != data]
    if check and changed:
        raise ValueError("stale packet: " + ", ".join(changed) + "; run tools/build_packet.py")
    for name in changed:
        (skill / name).write_bytes(generated[name])
    return files | generated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", type=Path, default=SKILL, help="source skill directory")
    parser.add_argument("--check", action="store_true", help="verify without changing anything")
    args = parser.parse_args()
    try:
        files = build(args.skill.absolute(), check=args.check)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print("Packet SHA-256:", sha256(files[MANIFEST]).hexdigest())
    return 0


if __name__ == "__main__":
    sys.exit(main())
