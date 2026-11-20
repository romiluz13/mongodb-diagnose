#!/usr/bin/env python3
"""Extract Claude Code's guarded command forms from the skill references."""

import argparse
import json
import re
import sys
from pathlib import Path


REPOSITORY = Path(__file__).resolve().parents[1]
SKILL = REPOSITORY / "plugins/mongodb-diagnose/skills/mongodb-diagnose"
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def forms_in(path, references):
    opened = None
    lines = path.read_text(encoding="utf-8").splitlines()
    name = path.relative_to(references).as_posix()
    for number, line in enumerate(lines, 1):
        match = FENCE.fullmatch(line)
        if not match:
            continue
        marker, info = match[1], match[2].strip()
        if opened is None:
            opened = (number, marker, info)
            continue
        start, delimiter, language = opened
        if marker[0] != delimiter[0] or len(marker) < len(delimiter) or info:
            continue
        if language == "agent-command":
            command = "\n".join(lines[start:number - 1])
            if not command.strip():
                raise ValueError(f"{name}:{start}: empty agent-command")
            yield {"command": command, "source": f"{name}:{start + 1}"}
        opened = None
    if opened:
        raise ValueError(f"{name}:{opened[0]}: unterminated fence")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--references", type=Path, default=SKILL / "references")
    parser.add_argument("--output", type=Path, default=SKILL / "scripts/forms.json")
    args = parser.parse_args()
    try:
        forms = [form for path in sorted(args.references.glob("*.md")) for form in forms_in(path, args.references)]
        if not forms:
            raise ValueError("no agent-command forms found")
        result = json.dumps({"forms": forms}, ensure_ascii=False, indent=2) + "\n"
        args.output.write_bytes(result.encode("utf-8"))
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
