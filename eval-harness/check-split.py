#!/usr/bin/env python3
"""Check the split against the frozen source and the reviewed wording records.

The checker verifies coverage, row order, recorded prose and exact literals.
Reviewers judge whether recorded wording and order preserve the intended rules.
"""

import argparse
import json
import re
import sys
from collections import Counter
from difflib import unified_diff
from hashlib import sha256
from pathlib import Path


REPOSITORY = Path(__file__).resolve().parents[1]
SKILL = REPOSITORY / "plugins/mongodb-diagnose/skills/mongodb-diagnose"
HARNESS = REPOSITORY / "eval-harness"
WORDING = HARNESS / "wording-changes.md"
RULING_ID = re.compile(r"(?:[A-Z][1-9][0-9]*(?:[a-z]|-[a-z0-9]+)?|HELP[1-9][0-9]*-[1-9][0-9]*)")
HEADING = re.compile(r"^ {0,3}#{1,6}\s+\S")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
INVENTORY_HEADER = "Kind\tSource\tHome\tLines\tEvidence\tSource wording"
CLAUSE_BREAK = re.compile(r"""(?<=[.!?;])(?:["”')\]]{0,2})[ \t]+(?=\S)""")
INLINE_ATOM = re.compile(r"`[^`]*`|https://[^\s)>]+")
INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")
REFERENCE = re.compile(r"(?<![\w/-])(?:RUN/tools/skill/)?(references/[\w.-]+\.md)\b")
WORD = re.compile(r"[^\W_]+")
CONNECTIVES = {"a", "an", "the", "with", "to", "of", "in", "for"}
WORDING_FENCE = "authorized-clause-text"
ORDER_FENCE = "authorized-clause-order"
AUTHORED_HEADER = "Home\tLine\tRuling\tNormalized prose\tExact inline code"
ESTIMATED_LIMIT = 4500
BYTES_PER_ESTIMATED_TOKEN = 3
COMMAND_FENCES = {
    "command": "agent-command",
    "hookless-command": "agent-command-hookless",
}


def check_record_lock(wording, expected):
    lock = (HARNESS / "records.lock").read_bytes()
    stamp = "sha256:" + sha256(lock).hexdigest()
    problems = []
    if expected is not None and expected != stamp:
        problems.append(f"records.lock SHA-256 differs: expected {expected}, found {stamp}")
    paths = {name: HARNESS / name for name in ("authored.md", "clauses.md", "rulings.tsv")}
    paths["wording-changes.md"] = wording
    records = json.loads(lock)
    if not isinstance(records, dict) or records.keys() != paths.keys():
        raise ValueError("records.lock names the wrong record files")
    for name, path in paths.items():
        record = records[name]
        if not isinstance(record, dict) or record.keys() != {"sha256", "lines"}:
            raise ValueError(f"invalid locked record for {name}")
        old = record["lines"]
        if (not isinstance(old, list) or not all(isinstance(line, str) for line in old)
                or sha256("".join(old).encode("utf-8")).hexdigest() != record["sha256"]):
            raise ValueError(f"invalid locked SHA-256 or rows for {name}")
        current = path.read_bytes() if path.is_file() else b""
        if not path.is_file() or sha256(current).hexdigest() != record["sha256"]:
            problems.append(f"record lock differs for {name}")
            new = current.decode("utf-8").splitlines(keepends=True)
            diff = unified_diff(old, new, fromfile=f"locked/{name}", tofile=f"current/{name}", n=0)
            problems.extend(line.removesuffix("\n") for line in diff)
    return problems


def ruling_index():
    lines = (HARNESS / "rulings.tsv").read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "Ruling\tSource\tDecision excerpt":
        raise ValueError("rulings.tsv index header is invalid")
    rulings = set()
    for number, line in enumerate(lines[1:], 2):
        parts = line.split("\t")
        if (len(parts) != 3 or not RULING_ID.fullmatch(parts[0]) or parts[0] in rulings
                or not re.fullmatch(r"[\w./-]+\.md:[1-9][0-9]*", parts[1]) or not parts[2].strip()):
            raise ValueError(f"rulings.tsv L{number}: invalid or duplicate ruling")
        rulings.add(parts[0])
    return rulings


def fences(lines):
    opener = None
    for index, line in enumerate(lines, 1):
        match = FENCE.fullmatch(line)
        if not match:
            continue
        marker, info = match.groups()
        if opener is None:
            opener = (index, marker, info.strip())
        elif marker[0] == opener[1][0] and len(marker) >= len(opener[1]) and not info.strip():
            yield opener[0], index, opener[2]
            opener = None
    if opener is not None:
        raise ValueError(f"unterminated Markdown fence at L{opener[0]}")


def clause_texts(line):
    if line.startswith(("|", "```", "~~~")):
        return [line]
    starts = re.match(r"^(?:\d+\.|\*\*R\d+\.)\s+", line)
    prefix_end = starts.end() if starts else 0
    protected = [match.span() for match in INLINE_ATOM.finditer(line)]
    clauses, start = [], 0
    for match in CLAUSE_BREAK.finditer(line):
        if match.end() <= prefix_end or any(left <= match.start() < right for left, right in protected):
            continue
        clauses.append(line[start:match.end()].strip())
        start = match.end()
    clauses.append(line[start:].strip())
    return clauses


def source_units(text):
    lines = text.splitlines()
    excluded = set()
    for first, last, _ in fences(lines):
        excluded.update(range(first + 1, last + 1))
    for number, line in enumerate(lines, 1):
        body = line.strip()
        if number in excluded or not body or body == "---":
            continue
        if re.fullmatch(r"\|[-| :]+\|", body):
            continue
        if HEADING.match(line):
            yield f"L{number}", "heading", body
            continue
        segments = clause_texts(body)
        for position, segment in enumerate(segments, 1):
            suffix = f".{position}" if len(segments) > 1 else ""
            yield f"L{number}{suffix}", "clause", segment


def audit_rows(path, source_bytes):
    text = path.read_text(encoding="utf-8")
    pin = re.findall(r"^Source SHA-256: ([0-9a-f]{64})$", text, re.M)
    if pin != [sha256(source_bytes).hexdigest()]:
        raise ValueError("source SHA-256 differs from clauses.md")
    lines = text.splitlines()
    blocks = [(first, last) for first, last, info in fences(lines) if info == "tsv"]
    if len(blocks) != 1:
        raise ValueError("clauses.md needs exactly one tsv inventory fence")
    first, last = blocks[0]
    if lines[first] != INVENTORY_HEADER:
        raise ValueError("clauses.md inventory header is invalid")
    for number in range(first + 1, last - 1):
        parts = lines[number].split("\t")
        if len(parts) != 6 or not all(parts):
            raise ValueError(f"clauses.md L{number + 1}: expected six inventory fields")
        yield parts


def destination(name):
    path = SKILL / name
    if (not re.fullmatch(r"(?:SKILL\.md|references/[\w.-]+\.md|scripts/diag\.py)", name)
            or path.resolve().parent != path.parent or not path.is_file()):
        raise ValueError(f"invalid inventory home {name}")
    return path


def line_range(value, size):
    match = re.fullmatch(r"([1-9]\d*)(?:-([1-9]\d*))?", value)
    if not match:
        raise ValueError(f"invalid destination line range {value}")
    start, stop = int(match[1]), int(match[2] or match[1])
    if not 1 <= start <= stop <= size:
        raise ValueError(f"destination line range {value} is outside the file")
    return start, stop


def markdown():
    paths = [SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md"))]
    documents = {}
    for path in paths:
        name = path.relative_to(SKILL).as_posix()
        documents[name] = destination(name).read_bytes()
    return documents


def check_skill_members():
    manifest = "scripts/MANIFEST.sha256"
    policy = "agents/openai.yaml"
    shipped = {manifest, policy}
    inventory = SKILL / manifest
    if inventory.resolve() != inventory or not inventory.is_file():
        raise ValueError(f"missing or linked skill manifest {manifest}")
    for row in inventory.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"[0-9a-f]{64}  (SKILL\.md|references/[\w.-]+\.md|scripts/(?:diag\.py|forms\.json|hook\.py))", row)
        if not match or match[1] in shipped:
            raise ValueError(f"invalid or repeated skill manifest entry in {manifest}")
        shipped.add(match[1])
    files = set()
    problems = []
    for path in SKILL.rglob("*"):
        name = path.relative_to(SKILL).as_posix()
        if path.is_symlink():
            problems.append(f"linked skill member {name}")
        if path.is_symlink() or not path.is_dir():
            files.add(name)
    problems.extend(f"unshipped skill member {name}" for name in sorted(files - shipped))
    problems.extend(f"missing shipped skill member {name}" for name in sorted(shipped - files))
    if policy in files and not (SKILL / policy).is_symlink():
        if (SKILL / policy).read_text(encoding="utf-8").splitlines() != ["policy:", "  allow_implicit_invocation: false"]:
            problems.append(f"{policy} must set policy allow_implicit_invocation: false")
    return problems


def fenced_bodies(raw):
    lines = raw.splitlines(keepends=True)
    text = [line.decode("utf-8").rstrip("\r\n") for line in lines]
    for first, last, info in fences(text):
        yield first, last, info, b"".join(lines[first:last - 1])


def frozen_bodies(source):
    bodies, fenced_lines = set(), set()
    for first, last, _, body in fenced_bodies(source):
        bodies.add(body)
        fenced_lines.update(range(first, last + 1))
    for number, line in enumerate(source.splitlines(), 1):
        if number not in fenced_lines:
            bodies.update(span + b"\n" for span in re.findall(rb"(?<!`)`([^`]+)`(?!`)", line))
    return bodies


def check_command_bodies(source, raw_documents, wording):
    frozen = frozen_bodies(source)
    allowed_info = {"authorized-" + info: info for info in COMMAND_FENCES.values()}
    approved = set()
    if wording.is_file():
        approved = {(allowed_info[info], body) for _, _, info, body in fenced_bodies(wording.read_bytes())
                    if info in allowed_info}
    problems = []
    for name, raw in raw_documents.items():
        lines = raw.splitlines(keepends=True)
        for first, last, info, body in fenced_bodies(raw):
            if info not in COMMAND_FENCES.values():
                continue
            if lines[first - 1] != f"```{info}\n".encode("utf-8") or lines[last - 1] != b"```\n":
                problems.append(f"{name}:{first}: command fence delimiter differs")
            if not body.strip() or (body not in frozen and (info, body) not in approved):
                problems.append(f"{name}:{first + 1}: command body has no frozen match or wording authorization "
                                f"in {wording.name}")
    return problems


def words(text):
    return tuple(word.casefold() for word in WORD.findall(text))


def evidence_span(line_words, evidence):
    if evidence:
        return next(((start, start + len(evidence)) for start in range(len(line_words) - len(evidence) + 1)
                     if line_words[start:start + len(evidence)] == evidence), None)
    return None


def wording_records(wording):
    allowed, orders = {}, {}
    if wording.is_file():
        for _, _, info, body in fenced_bodies(wording.read_bytes()):
            if info == ORDER_FENCE:
                for row in body.decode("utf-8").splitlines():
                    match = re.fullmatch(r"([^\s:]+):([1-9]\d*)\t(L\d+(?:\.\d+)?(?: L\d+(?:\.\d+)?)+)", row)
                    if not match:
                        raise ValueError(f"invalid clause order locator: {row}")
                    name, number, keys = match.groups()
                    address = name, int(number)
                    if address in orders or len(set(keys.split())) != len(keys.split()):
                        raise ValueError(f"duplicate clause order at {name}:{number}")
                    orders[address] = keys.split()
                continue
            if not (info == WORDING_FENCE or info.startswith(WORDING_FENCE + " ")):
                continue
            match = re.fullmatch(rf"{WORDING_FENCE} ([^\s:]+):([1-9]\d*)", info)
            if not match:
                raise ValueError(f"invalid clause wording locator: {info}")
            name, number = match.groups()
            excerpts = [words(line) for line in body.decode("utf-8").splitlines()]
            if not excerpts or not all(excerpts):
                raise ValueError(f"empty clause wording at {name}:{number}")
            allowed.setdefault((name, int(number)), []).extend(excerpts)
    return allowed, orders


def line_coverage(located, allowed, documents):
    problems = []
    for name, number in sorted(located.keys() | allowed.keys()):
        address = f"{name}:{number}"
        if (name, number) in located:
            line, evidence_rows = located[name, number]
        elif name in documents and number <= len(documents[name]):
            line, evidence_rows = documents[name][number - 1], []
        else:
            problems.append(f"invalid wording locator {address}")
            continue
        line_words = words(line)
        offsets = list(WORD.finditer(line))
        covered = set()
        for index, (key, evidence, span) in enumerate(evidence_rows):
            covered.update(range(*span))
            for old_key, old_evidence, _ in evidence_rows[:index]:
                if old_evidence == evidence:
                    problems.append(f"shared clause evidence at {address}: {old_key} and {key}")
                elif evidence_span(old_evidence, evidence) or evidence_span(evidence, old_evidence):
                    problems.append(f"contained clause evidence at {address}: {old_key} and {key}")
        for excerpt in allowed.get((name, number), ()):
            if span := evidence_span(line_words, excerpt):
                covered.update(range(*span))
            else:
                problems.append(f"authorized clause text missing at {address}: {' '.join(excerpt)}")
        if (name, number) not in located:
            continue
        start = None
        for index in range(len(line_words) + 1):
            if index < len(line_words) and index not in covered:
                if start is None:
                    start = index
            elif start is not None:
                if not all(word in CONNECTIVES for word in line_words[start:index]):
                    missing = line[offsets[start].start():offsets[index - 1].end()]
                    problems.append(f"uncovered clause text at {address}: {missing}")
                start = None
    return problems


def check_clause_order(located, orders, source_order):
    problems = []
    for name, number in sorted(located.keys() | orders.keys()):
        _, entries = located.get((name, number), ("", []))
        actual = [key for key, _, _ in sorted(entries, key=lambda row: row[2]) if key in source_order]
        expected = orders.get((name, number), sorted(actual, key=source_order.__getitem__))
        if actual != expected:
            problems.append(f"clause order differs at {name}:{number}: expected {' '.join(expected)}, "
                            f"found {' '.join(actual)}")
    return problems


def authored_lines(documents, located):
    for name, lines in documents.items():
        command, fenced = set(), set()
        for first, last, info in fences(lines):
            target = command if info in COMMAND_FENCES.values() else fenced
            target.update(range(first, last + 1))
        for number, line in enumerate(lines, 1):
            if not line.strip() or number in command:
                continue
            _, entries = located.get((name, number), ("", []))
            if number in fenced or HEADING.match(line):
                prose = json.dumps(line, ensure_ascii=False)
            else:
                prose = "" if entries else " ".join(line.split())
            inline = [] if number in fenced else [match[0] for match in INLINE_CODE.finditer(line)]
            if prose or inline:
                yield (name, number), (prose, inline)


def check_authored(documents, located):
    rulings = ruling_index()
    path = HARNESS / "authored.md"
    lines = path.read_text(encoding="utf-8").splitlines()
    blocks = [(first, last) for first, last, info in fences(lines) if info == "tsv"]
    if len(blocks) != 1:
        raise ValueError("authored.md needs exactly one tsv ledger fence")
    first, last = blocks[0]
    if lines[first] != AUTHORED_HEADER:
        raise ValueError("authored.md ledger header is invalid")
    records = {}
    for number, line in enumerate(lines[first + 1:last - 1], first + 2):
        parts = line.split("\t")
        if len(parts) != 5:
            raise ValueError(f"authored.md L{number}: expected five ledger fields")
        name, locator, ruling, prose, code = parts
        if not re.fullmatch(r"[1-9]\d*", locator):
            raise ValueError(f"authored.md L{number}: expected a line number")
        for identifier in ruling.split("+"):
            if not RULING_ID.fullmatch(identifier):
                raise ValueError(f"authored.md L{number}: invalid ruling id {identifier!r}")
            if identifier not in rulings:
                raise ValueError(f"authored.md L{number}: unknown ruling id {identifier!r}")
        address = name, int(locator)
        inline = json.loads(code)
        if (address in records or not isinstance(inline, list) or not all(isinstance(span, str) for span in inline)
                or not (prose or inline)):
            raise ValueError(f"authored.md L{number}: invalid or duplicate ledger entry")
        records[address] = prose, inline
    current = dict(authored_lines(documents, located))
    problems = []
    for name, number in sorted(records.keys() | current.keys()):
        address = f"{name}:{number}"
        prose, code = current.get((name, number), ("", []))
        expected_prose, expected_code = records.get((name, number), ("", []))
        if prose != expected_prose:
            problems.append(f"{'authored prose changed' if expected_prose else 'unlisted authored prose'} at {address}")
        if code != expected_code:
            problems.append(f"inline code differs at {address}")
    return problems


def check_coverage(source_bytes, documents, wording):
    expected = {key: (kind, text.replace("\t", " "))
                for key, kind, text in source_units(source_bytes.decode("utf-8"))}
    seen, seen_commands, counts, problems = set(), set(), Counter(), []
    located = {}
    marked = {}
    for name, lines in documents.items():
        for start, _, info in fences(lines):
            if info in COMMAND_FENCES.values():
                marked[name, start + 1] = info
            elif info.startswith("agent-command"):
                problems.append(f"unknown command fence {info} at {name}:{start}")
    for kind, key, name, span, evidence, source in audit_rows(REPOSITORY / "eval-harness/clauses.md", source_bytes):
        if key in seen:
            problems.append(f"duplicate inventory entry {key}")
        seen.add(key)
        counts[kind] += 1
        if kind in COMMAND_FENCES:
            if not re.fullmatch(r"cmd-[\w-]+", key):
                problems.append(f"invalid command id {key}")
        elif key not in expected or expected[key][0] != kind:
            problems.append(f"unexpected {kind} entry {key}")
        elif expected[key][1] != source:
            problems.append(f"{key} source wording differs from the frozen clause")
        try:
            lines = documents.get(name)
            if lines is None:
                lines = destination(name).read_text(encoding="utf-8").splitlines()
            start, end = line_range(span, len(lines))
            excerpt = lines[start - 1:end]
            if kind == "clause":
                normalized = words(evidence)
                matched = []
                for number, line in enumerate(excerpt, start):
                    _, entries = located.setdefault((name, number), (line, []))
                    if not matched and (where := evidence_span(words(line), normalized)):
                        entries.append((key, normalized, where))
                        matched.append(line)
                    elif not normalized and not words(line) and evidence.casefold() in line.casefold():
                        matched.append(line)
            else:
                matched = [line for line in excerpt if evidence.casefold() in line.casefold()]
            if not matched:
                problems.append(f"{key} evidence missing at {name}:{span}: {evidence}")
            if kind == "heading" and not any(HEADING.match(line) for line in matched):
                problems.append(f"{key} has no heading at {name}:{span}")
            if kind in COMMAND_FENCES:
                address = (name, start)
                info = COMMAND_FENCES[kind]
                if marked.get(address) != info:
                    problems.append(f"{key} is not inside an {info} fence at {name}:{start}")
                elif address in seen_commands:
                    problems.append(f"duplicate inventory for command at {name}:{start}")
                seen_commands.add(address)
        except (OSError, ValueError) as error:
            problems.append(f"{key}: {error}")
    for key, (kind, _) in expected.items():
        if key not in seen:
            problems.append(f"missing source {kind} {key}")
    for name, line in sorted(marked.keys() - seen_commands):
        problems.append(f"agent command at {name}:{line} is absent from the inventory")
    allowed, orders = wording_records(wording)
    problems.extend(line_coverage(located, allowed, documents))
    problems.extend(check_clause_order(located, orders, {key: rank for rank, key in enumerate(expected)}))
    problems.extend(check_authored(documents, located))
    return counts, problems


def prose_lines(lines):
    excluded = set()
    for first, last, _ in fences(lines):
        excluded.update(range(first, last + 1))
    return [(number, line) for number, line in enumerate(lines, 1) if number not in excluded]


def check_structure(documents, raw_documents):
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
        prose = prose_lines(lines)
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
    if not any("RUN/tools/skill/" in line for _, line in prose_lines(documents["SKILL.md"])):
        problems.append("SKILL.md must identify RUN/tools/skill/ as the packet reference root")
    for name in sorted(documents.keys() - {"SKILL.md"} - pointers["SKILL.md"]):
        problems.append(f"SKILL.md has no packet pointer to {name}")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=REPOSITORY.parent / "MONGODB-DIAGNOSE.md",
                        help="path to the frozen pre-split procedure")
    parser.add_argument("--wording", type=Path, default=WORDING,
                        help="wording log with authorized-agent-command fences for changed bodies")
    parser.add_argument("--expect-lock", metavar="sha256:DIGEST", help="expected SHA-256 of records.lock")
    args = parser.parse_args()
    try:
        lock_problems = check_record_lock(args.wording, args.expect_lock)
        for problem in lock_problems:
            print(problem, file=sys.stderr)
        source = args.source.read_bytes()
        raw_documents = markdown()
        documents = {name: raw.decode("utf-8").splitlines() for name, raw in raw_documents.items()}
        counts, problems = check_coverage(source, documents, args.wording)
        problems.extend(check_skill_members())
        problems.extend(check_command_bodies(source, raw_documents, args.wording))
        problems.extend(check_structure(documents, raw_documents))
    except (OSError, ValueError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    for problem in problems:
        print(f"FAIL: {problem}", file=sys.stderr)
    print(f"Coverage: headings={counts['heading']} clauses={counts['clause']} "
          f"agent commands={counts['command']} hookless commands={counts['hookless-command']}")
    return int(bool(lock_problems or problems))


if __name__ == "__main__":
    sys.exit(main())
