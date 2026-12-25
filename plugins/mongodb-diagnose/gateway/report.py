"""Turn claims into a report. Measured numbers are written by this file from the facts, never by the assistant."""
import json
import re

from basics import Refused, check, digest, show

KINDS = ("finding", "opportunity", "hypothesis", "limitation")
LEVELS = ("critical", "high", "medium", "low", "info")
WORDS = re.compile(r"\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
                   r"hundreds?|thousands?|millions?|billions?|half|halved?|twice|doubled?|tripled?|tenfold)\b", re.I)
# Digits that are names, not measurements: orders_v2, p95, M10, MongoDB 8.0, F12, version 9.0.9.
NAMES = re.compile(r"\b(?:MongoDB|version|series|FCV|Node(?:\.js)?|Python)\s+v?\d+(?:\.\d+)*\b|\b[A-Za-z_$][\w$]*\d[\w$]*(?:\.[\w$]+)*\b", re.I)
SLOT = re.compile(r"\{(F\d+)(?::(value|full))?\}")
CODE = re.compile(r"`([^`]*)`")
PATTERN = re.compile(r"\{\s*[\w.$\"']+\s*:\s*-?1(?:\s*,\s*[\w.$\"']+\s*:\s*-?1)*\s*\}")      # { email: 1, date: -1 }


class Writer:
    def __init__(self, case):
        self.case, self.used, self.wrong = case, {}, []

    def each(self, action, *args):
        """Keep going after a problem, so that one try shows all of them."""
        try:
            return action(*args)
        except Refused as problem:
            self.wrong.append(str(problem))
            return None

    def prose(self, value, name, limit=1200):
        return self.each(self._prose, value, name, limit)

    def evidence(self, ids, name, least=1):
        return self.each(self._evidence, ids, name, least)

    def _prose(self, value, name, limit):
        """Fill {F7} with the fact's number and unit. Refuse any other measurement, and say which."""
        check(isinstance(value, str) and value.strip() and len(value) <= limit, f"{name} needs 1 to {limit} characters.")
        check("\n" not in value and value.isprintable(), f"{name} must be one line of plain text.")
        for key, _ in SLOT.findall(value):
            check(key in self.case.facts, f"{name} uses {key}, which is not a fact in this case.")
        value = "".join(part if i % 2 else PATTERN.sub(lambda m: f"`{m.group(0)}`", part) for i, part in enumerate(re.split(r"(`[^`]*`)", value)))
        bare = SLOT.sub("", value)
        for span in CODE.findall(bare):
            # Code may hold key directions and names, not measurements dressed up as code.
            left = re.sub(r":\s*-?1\b", "", NAMES.sub("", span))
            check(not re.search(r"\d", left), f"{name}: `{span}` holds a number that is not an index direction. Use a fact such as {{F1}}.")
        plain = NAMES.sub("", CODE.sub("", bare))
        found = re.search(r"\d[\d.,]*", plain) or WORDS.search(plain)
        check(not found, f"{name}: write \"{found.group(0) if found else ''}\" as a fact, for example {{F1}}. Numbers in a report come only from facts.")
        check(not re.search(r"\w+://|[<>]|\bdata:", CODE.sub("", bare)), f"{name} cannot hold links or markup. Use cite for sources.")

        def fill(match):
            row = self.case.facts[match.group(1)]
            self.used[row["id"]] = row
            number = show(row["value"]) + ("" if row["unit"] in ("plan", "index") or match.group(2) == "value" else " " + row["unit"])
            return number if match.group(2) != "full" else f"{number} ({row['member']}, {row['window']})"

        return SLOT.sub(fill, value)

    def _evidence(self, ids, name, least):
        check(isinstance(ids, list) and len(ids) >= least and len(ids) <= 40 and len(set(map(str, ids))) == len(ids),
              f"{name} needs a list of at least {least} evidence IDs, each once.")
        for key in ids:
            check(isinstance(key, str) and (key in self.case.facts or key in self.case.citations), f"{name}: {key} is not in this case.")
            if key in self.case.facts:
                self.used[key] = self.case.facts[key]
        return ids


def _fields(row, name, required, optional=""):
    check(isinstance(row, dict), f"{name} is an object.")
    needed, extra = set(required.split()), set(optional.split())
    check(needed <= row.keys(), f"{name} is missing: " + ", ".join(sorted(needed - row.keys())) + ".")
    check(row.keys() <= needed | extra, f"{name} has unknown fields: " + ", ".join(sorted(map(str, row.keys() - needed - extra)))[:200] + ".")


def _sources(case, ids):
    """The separate reads behind evidence. Two facts from one read are one piece of evidence."""
    return {case.facts[i]["source"] if i in case.facts else i for i in ids}


def _claim(case, writer, i, row):
    name = f"Claim {i}"
    limit = isinstance(row, dict) and row.get("kind") == "limitation"
    _fields(row, name, "kind title statement severity confidence evidence" + ("" if limit else " disproof"), "fix disproof")
    check(row["kind"] in KINDS, f"{name}: kind is one of {', '.join(KINDS)}.")
    check(row["severity"] in LEVELS, f"{name}: severity is one of {', '.join(LEVELS)}.")
    check(row["confidence"] in ("high", "medium", "low"), f"{name}: confidence is high, medium or low.")
    # Something that was not seen may have no evidence at all.
    ids = writer.evidence(row["evidence"], name, 0 if limit else 1) or []
    measured = [k for k in ids if k in case.facts or k.startswith("K")]
    item = {"id": f"C{i}", "kind": row["kind"], "severity": row["severity"], "confidence": row["confidence"], "evidence": ids,
            "title": writer.prose(row["title"], f"{name} title", 160), "statement": writer.prose(row["statement"], f"{name} statement")}
    if "disproof" in row:
        test = row["disproof"]
        _fields(test, f"{name} disproof", "test outcome evidence")
        check(test["outcome"] in ("survived", "inconclusive", "refuted"), f"{name}: the disproof outcome is survived, inconclusive or refuted.")
        check(test["outcome"] != "refuted" or limit, f"{name} was refuted. Remove it, or report it as a limitation.")
        tested = writer.evidence(test["evidence"], f"{name} disproof", 0 if test["outcome"] == "inconclusive" else 1) or []
        item["disproof"] = {"test": writer.prose(test["test"], f"{name} disproof test"), "outcome": test["outcome"], "evidence": tested}
        if not limit and (row["confidence"] == "high" or row["severity"] in ("critical", "high")):
            check(test["outcome"] == "survived" and _sources(case, tested) - _sources(case, ids),
                  f"{name}: high confidence or severity needs a disproof that survived, with evidence from a different read than the claim. "
                  "Move one of those facts from the claim to the disproof, or lower both to medium.")
    check(row["kind"] in ("hypothesis", "limitation") or measured, f"{name}: a {row['kind']} needs a measured fact or cited code, not only documentation.")
    if "fix" in row:
        check(row["kind"] in ("finding", "opportunity"), f"{name}: only a finding or an opportunity can carry a fix.")
        fix = row["fix"]
        _fields(fix, f"{name} fix", "action risk test rollback verify", "documents predict")
        item["fix"] = {k: writer.prose(fix[k], f"{name} fix {k}") for k in ("action", "risk", "test", "rollback", "verify")}
        documents = fix.get("documents", [])
        check(isinstance(documents, list) and all(isinstance(d, str) and d in case.citations and d.startswith("D") for d in documents),
              f"{name}: fix documents are citation IDs such as D1.")
        item["fix"]["documents"] = documents
        if "predict" in fix:
            item["fix"]["predict"] = _prediction(case, fix["predict"], name, f"P{i}")
    return item


def build(case, answer, claims, meta):
    writer = Writer(case)
    check(isinstance(claims, list) and 1 <= len(claims) <= 30, "Give 1 to 30 claims. With nothing proven, give one limitation.")
    clean = [writer.each(_claim, case, writer, i, row) for i, row in enumerate(claims, 1)]
    answer = writer.prose(answer, "answer", 600)
    check(not writer.wrong, "Nothing was written. Fix all of these:\n- " + "\n- ".join(writer.wrong[:15]))
    clean.sort(key=lambda c: (KINDS.index(c["kind"]) == 3, LEVELS.index(c["severity"])))
    cited = {k for c in clean for k in c["evidence"] + c.get("disproof", {}).get("evidence", []) + c.get("fix", {}).get("documents", []) if k in case.citations}
    data = {"schema": 3, "case": case.name, "goal": case.goal, "answer": answer, "meta": meta, "claims": clean,
            "facts": [writer.used[k] for k in sorted(writer.used, key=lambda k: int(k[1:]))],
            "citations": [case.citations[k] for k in sorted(cited)]}
    return data


MEASURES = {"average read time": ("latency", "ops"), "collection scans per read": ("scans", "ops")}


def _prediction(case, row, name, key):
    _fields(row, f"{name} prediction", "measure on below")
    check(row["measure"] in MEASURES, f"{name}: a prediction measures one of: {', '.join(MEASURES)}.")
    check(isinstance(row["on"], str) and re.fullmatch(r"[^.\s]+\.\S+", row["on"]), f"{name}: name the collection as database.collection.")
    check(type(row["below"]) in (int, float) and row["below"] > 0, f"{name}: 'below' is the number you expect to stay under.")
    return {"id": key, **row}


def markdown(value):
    return re.sub(r"([\\*_{}\[\]<>#|~])", r"\\\1", value)


def _text(value):
    """Escape prose, leave `code` readable."""
    return "".join(part if i % 2 else markdown(part) for i, part in enumerate(re.split(r"(`[^`]*`)", value)))


SURE = {"high": "Strong evidence", "medium": "Good evidence, one gap", "low": "Weak evidence"}


def files(data):
    claims, meta = data["claims"], data["meta"]
    brief = [f"# {_text(data['answer'])}", "", f"Asked: {_text(data['goal'])}", ""]
    plan = ["# Fix plan", "", "Proposals only. A person applies them. Diagnose changed nothing.", ""]
    report = ["# Diagnosis", "", _text(data["answer"]), ""]
    units = {"average read time": "ms", "collection scans per read": "per read"}
    for c in claims:
        fix = c.get("fix")
        brief += [f"## {_text(c['title'])}", "", _text(c["statement"]), ""]
        if fix:
            brief += [f"**Do this:** {_text(fix['action'])}", "", f"**Risk:** {_text(fix['risk'])}", ""]
            if p := fix.get("predict"):
                brief += [f"**We expect:** {p['measure']} on {_text(p['on'])} below {show(p['below'])} {units[p['measure']]}. Score it later as {p['id']}.", ""]
        if test := c.get("disproof"):
            brief += [f"**How sure:** {SURE[c['confidence']]}. We tried to prove it wrong: {_text(test['test'])} Result: {test['outcome']}.", ""]
        report += [f"## {c['id']}. {_text(c['title'])}", "", f"{c['kind']} · {c['severity']} · {c['confidence']} confidence", "", _text(c["statement"]), "",
                   f"Evidence: {', '.join(c['evidence']) or 'none'}", ""]
        if test:
            report += [f"Disproof: {_text(test['test'])} {test['outcome']} ({', '.join(test['evidence']) or 'no evidence'})", ""]
        if fix:
            plan += [f"## {c['id']}. {_text(c['title'])}", ""]
            plan += [f"- **{k.title()}:** {_text(fix[k])}" for k in ("action", "risk", "test", "rollback", "verify")]
            plan += ["- **Documentation:** " + (", ".join(fix["documents"]) or "none cited, so check the manual before applying this"), ""]
    if not any("fix" in c for c in claims):
        plan += ["No change is supported by the evidence."]
    gaps = meta["not_assessed"]
    brief += ["## What was not checked", ""] + ([f"- {_text(g)}" for g in gaps] or ["- No read failed. Areas nobody asked about were not looked at."]) + [""]
    report += ["## Facts", "", "| ID | What | Value | Where | Member | Window | Source |", "|---|---|---|---|---|---|---|"]
    for f in data["facts"]:
        report.append("| " + " | ".join(_text(str(v)).replace("\n", " ") for v in (
            f["id"], f["metric"], f"{show(f['value'])} {f['unit']}", f["on"], f["member"], f["window"], f["source"])) + " |")
    if data["citations"]:
        report += ["", "## Sources", ""]
        for c in data["citations"]:
            report.append(f"- {c['id']}: " + (f"\"{_text(c['quote'])}\" <{c['url']}>" if c["id"][0] == "D" else f"{_text(c['file'])}, lines {c['start']} to {c['end']}, SHA-256 {c['sha256'][:12]}"))
    report += ["", "## Case", ""] + [f"- {_text(k)}: {_text(str(v))}" for k, v in meta.items() if k != "not_assessed"] + [f"- not assessed: {_text(g)}" for g in gaps]
    made = {name: ("\n".join(lines).rstrip() + "\n").encode() for name, lines in (("BRIEF.md", brief), ("REPORT.md", report), ("FIX-PLAN.md", plan))}
    made["evidence.json"] = (json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode()
    made["manifest.json"] = (json.dumps({n: digest(b) for n, b in sorted(made.items())}, indent=1) + "\n").encode()
    return made


def verify(folder):
    """Rebuild every report from evidence.json and compare. Shows the set is consistent, not that it is true."""
    data = json.loads((folder / "evidence.json").read_text("utf-8"))
    for name, content in files(data).items():
        check((folder / name).read_bytes() == content, f"{name} does not match evidence.json.")
    return True
