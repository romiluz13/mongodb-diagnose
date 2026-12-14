#!/usr/bin/env python3
"""Check the public packet. No Git history or private inputs are required.

Maintainers with the original procedure and v1 commit in local history can add
--maintainer --source /path/to/MONGODB-DIAGNOSE.md. That runs the original
checker and regression suite against v1 in a temporary directory, never
against the current skill. Neither mode modifies the checkout.
"""

import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tarfile
import tempfile


REPOSITORY = Path(__file__).resolve().parents[1]
SKILL_PATH = Path("plugins/mongodb-diagnose/skills/mongodb-diagnose")
SKILL = REPOSITORY / SKILL_PATH
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
REFERENCE = re.compile(r"(?<![\w/-])(?:RUN/tools/skill/)?(references/[\w.-]+\.md)\b")
ESTIMATED_LIMIT = 4500
BYTES_PER_ESTIMATED_TOKEN = 3
V1_COMMIT = "834bcbd78edd0c63fcac2e5bbb8405995facad90"
V1_LOCK = "sha256:a3a8d66b57b0b8968571862e377b0c101fcfad266e1d6d0ad3954f2f1684070d"
V1_PROGRAMS = {
    "eval-harness/check-split.py": "086f87d03ffc6b834bdd5235ffe2d6aa6176be75ad45bb38e2eabe1cc3dec465",
    "tests/test_check_split.py": "58fdf619f0ac18c64b7802476b0ea6f1bcfd6eff14a8b4931d3796922d169933",
}


def prose_lines(name, lines):
    """Exclude fenced examples but require canonical guarded command fences."""
    opener = None
    for number, line in enumerate(lines, 1):
        match = FENCE.fullmatch(line)
        if not match:
            if opener is None:
                yield number, line
            continue
        marker, info = match[1], match[2].strip()
        if opener is None:
            opener = number, marker, info
        elif marker[0] == opener[1][0] and len(marker) >= len(opener[1]) and not info:
            start, _, language = opener
            if language.startswith("agent-command"):
                if language not in {"agent-command", "agent-command-hookless"}:
                    raise ValueError(f"unknown command fence {language} at {name}:{start}")
                if lines[start - 1] != f"```{language}" or line != "```":
                    raise ValueError(f"{name}:{start}: command fence delimiter differs")
                if not any(part.strip() for part in lines[start:number - 1]):
                    raise ValueError(f"{name}:{start}: empty command fence")
            opener = None
    if opener:
        raise ValueError(f"{name}:{opener[0]}: unterminated Markdown fence")


def check_structure(raw_documents):
    documents = {name: raw.decode("utf-8").splitlines() for name, raw in raw_documents.items()}
    problems, pointers = [], {}
    estimate_label = f"estimated tokens (bytes/{BYTES_PER_ESTIMATED_TOKEN})"
    for name, lines in documents.items():
        size = len(raw_documents[name])
        estimate = (size + BYTES_PER_ESTIMATED_TOKEN - 1) // BYTES_PER_ESTIMATED_TOKEN
        print(f"{name}: {len(lines)} lines, {size} UTF-8 bytes, {estimate} {estimate_label}")
        if estimate > ESTIMATED_LIMIT:
            problems.append(f"{name}: {estimate} {estimate_label} exceeds {ESTIMATED_LIMIT}")
        is_skill = name == "SKILL.md"
        if is_skill and len(lines) >= 500:
            problems.append("SKILL.md must have fewer than 500 lines")
        if not is_skill and len(lines) > 300 and not any(
                re.match(r"^#{1,3}\s+(?:Table of )?Contents\s*$", line, re.I) for line in lines[:20]):
            problems.append(f"{name}: a reference over 300 lines needs contents near the start")
        prose = list(prose_lines(name, lines))
        key_label = "Skill key" if is_skill else "Phase key" if name.startswith("references/phase-") else None
        if key_label:
            keys = [number for number, line in prose if re.fullmatch(rf"{key_label}: [\w-]+", line)]
            if keys != [len(lines)]:
                problems.append(f"{name}: one {key_label} belongs on the final line")
        pointers[name] = set()
        for number, line in prose:
            if "~~" in line:
                problems.append(f"{name}:{number}: strikethrough outside a fence")
            if "<!--" in line:
                problems.append(f"{name}:{number}: HTML comment outside a fence")
            if line.strip() and line.expandtabs(4).startswith("    ") and (number == 1 or not lines[number - 2].strip()):
                problems.append(f"{name}:{number}: indented code outside a fence")
            if re.search(r"\bthis file\b", line, re.I):
                problems.append(f'{name}:{number}: replace the "this file" pointer with a named section or path')
            for pointer in REFERENCE.findall(line):
                if pointer not in documents:
                    problems.append(f"{name}:{number} points to missing {pointer}")
                pointers[name].add(pointer)
        if is_skill and not any("RUN/tools/skill/" in line for _, line in prose):
            problems.append("SKILL.md must identify RUN/tools/skill/ as the packet reference root")
    for name in sorted(documents.keys() - {"SKILL.md"} - pointers["SKILL.md"]):
        problems.append(f"SKILL.md has no packet pointer to {name}")
    return problems


def public_check():
    """Recompute the inventory and guarded commands using the release tools."""
    builder = runpy.run_path(str(REPOSITORY / "tools/build_packet.py"))
    files = builder["build"](SKILL, check=True)
    documents = {name: data for name, data in files.items() if name.endswith(".md")}
    problems = check_structure(documents)
    extractor = runpy.run_path(str(REPOSITORY / "tools/forms.py"))["forms_in"]
    forms = [form for name in sorted(documents) if name.startswith("references/")
             for form in extractor(SKILL / name, SKILL / "references")]
    expected = json.dumps({"forms": forms}, ensure_ascii=False, indent=2) + "\n"
    if not forms or expected.encode("utf-8") != files["scripts/forms.json"]:
        problems.append("scripts/forms.json differs from guarded forms; run tools/forms.py and tools/build_packet.py")
    if problems:
        raise ValueError("\nFAIL: ".join(problems))
    print(f"Public: {len(documents)} documents, {len(forms)} guarded forms, packet verified", flush=True)


def frozen_v1(tree):
    """Materialize only the pinned v1 inputs. Never run the checkout's v2 skill."""
    result = subprocess.run(
        ["git", "--no-replace-objects", "archive", "--format=tar", V1_COMMIT,
         str(SKILL_PATH), "eval-harness", "tests/test_check_split.py"],
        cwd=REPOSITORY, capture_output=True, timeout=30,
    )
    if result.returncode:
        raise ValueError(f"maintainer mode requires local history containing v1 commit {V1_COMMIT}")
    with tarfile.open(fileobj=io.BytesIO(result.stdout), mode="r:") as archive:
        for member in archive:
            if member.isdir():
                continue
            path = tree / member.name
            if not member.isfile() or not path.is_relative_to(tree) or ".." in path.parts:
                raise ValueError("invalid v1 archive member")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(archive.extractfile(member).read())
    for name, expected in V1_PROGRAMS.items():
        if sha256((tree / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"v1 program differs: {name}")


def maintainer_check(source, expected_lock):
    if not source.is_file():
        raise ValueError("maintainer --source must name the original MONGODB-DIAGNOSE.md")
    with tempfile.TemporaryDirectory() as scratch:
        tree = Path(scratch) / "v1"
        frozen_v1(tree)
        original = tree.parent / "MONGODB-DIAGNOSE.md"
        original.symlink_to(source.resolve())
        subprocess.run([sys.executable, "-I", "eval-harness/check-split.py", "--source", str(original),
                        "--expect-lock", expected_lock], cwd=tree, check=True, timeout=30)
        subprocess.run([sys.executable, "-I", "tests/test_check_split.py"], cwd=tree, check=True, timeout=180)
    print(f"Maintainer: frozen v1 {V1_COMMIT} verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--public", action="store_true", help="check the checkout alone (default)")
    mode.add_argument("--maintainer", action="store_true", help="also check the frozen v1 split")
    parser.add_argument("--source", type=Path, help="private original procedure for --maintainer")
    parser.add_argument("--expect-lock", help="expected v1 records.lock SHA-256 stamp")
    args = parser.parse_args()
    if args.maintainer and not args.source:
        parser.error("--maintainer requires --source")
    if not args.maintainer and (args.source or args.expect_lock):
        parser.error("--source and --expect-lock require --maintainer")
    try:
        public_check()
        if args.maintainer:
            maintainer_check(args.source, args.expect_lock or V1_LOCK)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, tarfile.TarError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
