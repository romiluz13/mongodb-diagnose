"""Resolve typed evidence and claims; no inference from prose or network access."""
import math
import re
from pathlib import Path

import research
from capabilities import TOOLS
from contracts import HASH, SCHEMA, UNITS, check, fields, match, number, read, relative, sequence
from contracts import sha, text, unique, utc


RECEIPT_ID = r"R[1-9][0-9]{0,5}"
CLAIM_ID = r"C[1-9][0-9]{0,5}"
NUMBER_WORD = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|"
    r"fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion|trillion)\b", re.I)


def narrative(value, limit=1024):
    text(value, limit)
    check(not any(char.isnumeric() for char in value) and not NUMBER_WORD.search(value),
          "Numbers and citations must come from receipts, not prose")


def references(values, known):
    ids = [match(v, RECEIPT_ID) for v in sequence(values, minimum=1, maximum=64)]
    check(len(ids) == len(set(ids)) and all(v in known for v in ids),
          "Unknown, duplicate or forward receipt reference")
    return ids


def observation(row):
    fields(row, "id attempt field value unit member target time window source")
    for key in ("attempt", "source"):
        match(row[key])
    check(TOOLS.get(row["source"], {}).get("action") == "observe", "Unknown observation tool")
    match(row["id"], r"[A-Za-z0-9][a-zA-Z0-9._:-]{0,159}")
    for key in ("field", "unit", "member", "target", "window"):
        text(row[key], 256)
    utc(row["time"])
    value = row["value"]
    metric = row["field"].split(".")[-1]
    if metric in UNITS:
        check(row["unit"] == UNITS[metric] and number(value) >= 0, "Invalid captured metric")
    elif metric == "schemaSource":
        check(row["unit"] == "provenance" and value in ("merged", "sample", "validator"),
              "Invalid schema source")
    elif row["field"].endswith("winningPlan.stage"):
        check(row["unit"] == "planner stage", "Invalid planner unit")
        match(value, r"[A-Z_]{1,32}")
    elif isinstance(value, str):
        text(value)
    elif not isinstance(value, bool):
        number(value)
    return row


def calculation(row, known, quantities):
    """Compute from existing quantities only. Never evaluate expressions from input."""
    fields(row, "id type op inputs value unit")
    op = match(row["op"])
    inputs = references(row["inputs"], known)
    check(all(i in quantities for i in inputs), "Calculations require measured inputs")
    unit = quantities[inputs[0]]["unit"]
    context = {k: quantities[inputs[0]][k] for k in ("unit", "target", "member", "window")}
    check(all(all(quantities[i][k] == v for k, v in context.items()) for i in inputs),
          "Mismatched unit, target, member or window")
    values = [number(quantities[i]["value"]) for i in inputs]
    check(len(values) >= 2, "Calculation requires at least two inputs")
    if op in ("sum", "mean"):
        result = sum(values) if all(type(v) is int for v in values) else math.fsum(values)
        if op == "mean":
            result /= len(values)
    else:
        check(len(values) == 2 and op in ("difference", "ratio", "percent"),
              "Unsupported operation or arity")
        if op == "difference":
            result = values[0] - values[1]
        else:
            check(values[1] != 0, "Division by zero")
            result = values[0] / values[1]
            unit = "ratio" if op == "ratio" else "%"
            if op == "percent":
                result *= 100
    check(row["unit"] == unit and number(result) == number(row["value"]),
          "Calculated value or unit does not match inputs")
    return {**context, "value": result, "unit": unit}


def revision(repo):
    """Resolve ordinary Git HEAD without running repository-provided code."""
    head = read(repo, ".git/HEAD", 1024).decode("ascii").strip()
    if head.startswith("ref: "):
        ref = relative(head[5:])
        check(ref.startswith("refs/heads/"), "Expected a local branch")
        if (repo / ".git" / ref).exists():
            return read(repo, ".git/" + ref, 1024).decode("ascii").strip()
        lines = read(repo, ".git/packed-refs").decode("utf-8").splitlines()
        hits = [line.split(" ")[0] for line in lines if line.endswith(" " + ref)]
        check(len(hits) == 1, "Unknown revision")
        return hits[0]
    return head


def code_receipt(row, roots):
    fields(row, "id type root path start end revision sha256")
    start, end, root = row["start"], row["end"], row["root"]
    check(all(type(k) is int for k in (start, end, root))
          and 1 <= start <= end and root >= 0, "Invalid source location")
    path = relative(text(row["path"], 512))
    check(not any(part.startswith(".") for part in path.split("/"))
          and not re.search(r"credential|secret|passwd|password|private[-_]?key|token|id_rsa|"
                            r"\.(?:pem|p12|pfx|key|jks|kdbx|env)$", path, re.I),
          "Expected application source, not private configuration")
    match(row["revision"], r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
    match(row["sha256"], HASH)
    if roots is None:
        return
    check(root < len(roots) and isinstance(roots[root], str), "Unknown source root")
    repo = Path(roots[root])
    check(repo.is_absolute() and revision(repo) == row["revision"], "Stale source revision")
    source = read(repo, path)
    lines = source.decode("utf-8").splitlines(keepends=True)
    check(end <= len(lines) and b"\0" not in source
          and sha("".join(lines[start - 1:end]).encode()) == row["sha256"],
          "Stale or out-of-range code citation")


def document(row, root, ledger, versions):
    fields(row, "id type source sha256 line quote served_url applicability")
    source = match(row["source"], r"D-[1-9][0-9]{0,5}")
    digest = match(row["sha256"], HASH)
    quote = text(row["quote"], 512)
    line = row["line"]
    check(type(line) is int and line > 0, "Invalid document line")
    url = row["served_url"]
    check(isinstance(url, str) and research.allowed(url) == url, "Expected canonical served URL")
    note = row["applicability"]
    if note != "":
        match(note, r"series \d{1,3}\.\d{1,3}")
    series = re.search(r"/docs/v(\d+\.\d+)/", url)
    if series:
        check(note == "series " + series[1] or "/release-notes" in url,
              "Documentation series differs from URL")
    if note:
        running = versions.get("server") or versions.get("series", "")
        check(re.match(re.escape(note[7:]) + r"(?:\.|$|-)", running),
              "Document not applicable to this server version")
    if root is None:
        return
    if not ledger:
        ledger.update(research.sources(root))
    entry = ledger.get(source)
    check(entry and (url, note, digest) == (entry[2], entry[4], entry[-1]),
          "Unregistered document or incorrect source metadata")
    lines = research.verified_text(root, entry).splitlines()
    check(line <= len(lines) and quote in lines[line - 1], "Missing quotation on cited line")


def receipts(rows, facts, root, roots, meta):
    known, quantities, ledger = {}, {}, {}
    used = set()
    for row in sequence(rows):
        check(isinstance(row, dict), "Expected receipt")
        key = match(row.get("id"), RECEIPT_ID)
        check(key not in known, "Duplicate receipt ID")
        kind = match(row.get("type"))
        if kind == "observation":
            fields(row, "id type observation")
            oid = row["observation"]
            check(isinstance(oid, str), "Expected observation ID")
            check(oid in facts and oid not in used, "Unknown or repeated observation")
            used.add(oid)
            quantities[key] = facts[oid]
        elif kind == "calculation":
            quantities[key] = calculation(row, known, quantities)
        elif kind == "code":
            code_receipt(row, roots)
        elif kind == "document":
            document(row, root, ledger, meta["versions"])
        elif kind == "skill":
            fields(row, "id type skill section")
            check(match(row["skill"]) in meta["skills"], "Unrecorded skill citation")
            narrative(row["section"], 128)
        elif kind == "operator":
            fields(row, "id type statement attribution")
            narrative(row["statement"])
            narrative(row["attribution"], 100)
        else:
            raise ValueError("Unknown receipt type")
        known[key] = row
    return known, used


def underlying(ids, known):
    """Trace calculations back to primary sources without recursive graph traversal."""
    selected = set(ids)
    result = set()
    for key, row in reversed(known.items()):
        if key not in selected:
            continue
        if row["type"] == "calculation":
            selected.update(row["inputs"])
        elif row["type"] == "observation":
            result.add(("observation", row["observation"]))
        elif row["type"] == "code":
            result.add(("code", row["sha256"]))
    return result


def validate_claim(row, known):
    fields(row, "id kind title statement severity confidence receipts disproof", "fix")
    match(row["id"], CLAIM_ID)
    kind = match(row["kind"], r"finding|hypothesis|opportunity|limitation")
    narrative(row["title"], 160)
    narrative(row["statement"])
    confidence = match(row["confidence"], r"low|medium|high")
    severity = match(row["severity"], r"critical|high|medium|low|info")
    ids = references(row["receipts"], known)
    support = {known[i]["type"] for i in ids}
    primary = {"observation", "calculation", "code"}
    check(kind in ("hypothesis", "limitation") or primary & support,
          "A finding or opportunity requires direct evidence")
    attempt = fields(row["disproof"], "test outcome receipts")
    narrative(attempt["test"])
    outcome = match(attempt["outcome"], r"survived|inconclusive|refuted")
    tested = references(attempt["receipts"], known)
    if confidence == "high" or severity in ("high", "critical"):
        check(outcome == "survived" and primary & support
              and underlying(tested, known) - underlying(ids, known),
              "High severity or confidence requires an evidenced disproof attempt")
    check(outcome != "refuted" or kind == "limitation", "Withdraw refuted diagnoses")
    if "fix" in row:
        check(kind in ("finding", "opportunity"), "Only supported claims may propose fixes")
        fix = fields(row["fix"], "action risk test rollback verify documents")
        for key in ("action", "risk", "test", "rollback"):
            narrative(fix[key])
        tool = match(fix["verify"])
        check(TOOLS.get(tool, {}).get("action") == "observe", "Expected reviewed read-only check")
        docs = references(fix["documents"], known)
        check(all(d in ids and known[d]["type"] == "document" for d in docs),
              "Ticket requires a cited documentation basis")
    return set(ids + tested)


def validate(draft, observations, meta, *, root=None, roots=None):
    """Validate local receipts at creation; replay the portable checks offline."""
    fields(draft, "schema receipts claims")
    check(type(draft["schema"]) is int and draft["schema"] == SCHEMA, "Invalid draft schema")
    facts = unique(observation(row) for row in sequence(observations, maximum=65536))
    known, used = receipts(draft["receipts"], facts, root, roots, meta)
    cited = set()
    for row in unique(sequence(draft["claims"], maximum=256)).values():
        cited.update(validate_claim(row, known))
    for key, row in reversed(known.items()):
        check(key in cited, "Uncited receipt")
        if row["type"] == "calculation":
            cited.update(row["inputs"])
    return [fact for key, fact in facts.items() if key in used]
