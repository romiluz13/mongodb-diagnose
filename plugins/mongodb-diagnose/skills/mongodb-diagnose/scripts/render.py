"""Deterministic Diagnose output from validated structured records; no writes."""
import json
import re

import claims
from contracts import SCHEMA, MAX_FILE, check, encode, match, sequence, sha, text, unique


REPORTS = ("REPORT.md", "BRIEF.md", "FIX-PLAN.md")
TABLES = ("claims", "receipts", "observations", "coverage", "metadata")
SUCCESS = ("ok", "success", "succeeded", "captured", "done", "completed")
GAPS = ("partial", "failed", "cancelled", "unknown", "refused", "not assessed", "changed",
        "deferred", "unavailable")
STATUSES = SUCCESS + GAPS + ("absent", "unreviewed", "excluded", "not applicable")


def labels(value, *, versions=False):
    """Small maps of public aliases and status labels, never collector payloads."""
    check(isinstance(value, dict) and len(value) <= 128, "Invalid label map")
    if versions:
        return {match(key): match(item, r"[\w.<>=^~ +|-]{1,64}") for key, item in value.items()}
    return {match(key): text(item, 256) for key, item in value.items()}


def public_metadata(data):
    check(isinstance(data, dict) and type(data.get("partial")) is bool,
          "Expected delivery metadata")
    scope = data.get("scope")
    return {
        "mode": match(data.get("mode"), r"triage|incident|baseline|deep-dive|verification"),
        "run_id": match(data.get("run_id")),
        "target": text(data.get("target"), 256),
        "phase_results": labels(data.get("phase_results")),
        "phase_notes": labels(data.get("phase_notes",{})),
        "specialists": labels(data.get("specialists",{})),
        "guard": text(data.get("guard"), 128),
        "scope": text(scope) if isinstance(scope, str) else labels(scope),
        "versions": labels(data.get("versions"), versions=True),
        "skills": [match(v, r"mongodb(?:-[a-z-]{1,110})?")
                   for v in sequence(data.get("skills"), maximum=64)],
        "partial": data["partial"],
    }


def public_coverage(rows, facts):
    clean = []
    outcomes = {}
    by_tool = unique(sequence(rows), "tool")
    for name, row in by_tool.items():
        match(name)
        status = row.get("status")
        check(status in STATUSES, "Unknown coverage status")
        reason = row.get("reason", "")
        public = {"tool": name, "status": status,
                  "reason": "" if reason in (None, "") else text(reason)}
        if "attempts" in row or "successes" in row:
            attempts = [match(v) for v in sequence(row.get("attempts"))]
            succeeded = [match(v) for v in sequence(row.get("successes"))]
            check(len(set(attempts)) == len(attempts) and len(set(succeeded)) == len(succeeded)
                  and set(succeeded) <= set(attempts) and outcomes.keys().isdisjoint(attempts)
                  and (not succeeded or status in SUCCESS + ("partial",))
                  and (status not in SUCCESS or succeeded and set(attempts) == set(succeeded)),
                  "Inconsistent attempt coverage")
            outcomes.update(dict.fromkeys(attempts, name))
            public.update(attempts=attempts, successes=succeeded)
        clean.append(public)
    for fact in facts:
        row = by_tool.get(fact["source"])
        check(row and row["status"] in SUCCESS + ("partial",)
              and ("successes" not in row or fact["attempt"] in row["successes"]),
              "Missing successful attempt in coverage")
    return clean


def readiness(data):
    meta = data["metadata"]
    statuses = {r["status"] for r in data["coverage"]}
    if not data["claims"] and not statuses.intersection(SUCCESS):
        return "failed"
    if (meta["partial"] or not data["claims"] or not statuses or statuses.intersection(GAPS)
            or {"failed", "partial"}.intersection(meta["phase_results"].values())
            or all(item["kind"] == "limitation" for item in data["claims"])):
        return "partial"
    return "ready"


def md(value):
    """Keep human-authored inline text literal in every generated Markdown view."""
    return re.sub(r"([\\`*_{}[\]()<>#+.!|~])", r"\\\1", str(value))


def evidence(row, facts):
    kind, rid = row["type"], row["id"]
    if kind == "observation":
        fact = facts[row["observation"]]
        info = ("{id} via {attempt} ({source}): {field} = {value} {unit}; "
                "{target} / {member}, {time}, window {window}").format_map(fact)
    elif kind == "calculation":
        info = f"{row['op']}({', '.join(row['inputs'])}) = {row['value']} {row['unit']}"
    elif kind == "code":
        info = "root {root}: {path}:{start}-{end} @ {revision}, SHA-256 {sha256}".format_map(row)
    elif kind == "document":
        info = "{source}:{line}: “{quote}” {applicability} (SHA-256 {sha256})".format_map(row)
        return f"- **{rid}** · DOCUMENTED · {md(info)} <{row['served_url']}>"
    elif kind == "skill":
        info = "{skill} · {section} (context only)".format_map(row)
    else:
        info = "{attribution} (unverified): {statement}".format_map(row)
    label = {"observation":"MEASURED","operator":"OPERATOR-PROVIDED","calculation":"INFERRED",
             "skill":"Specialist context","code":"Code observation"}[kind]
    return f"- **{rid}** · {label} · {md(info)}"


def reports(data, status):
    meta = data["metadata"]
    facts = {item["id"]: item for item in data["observations"]}
    header = [
        "",
        f"**Readiness: {status}** · {md(meta['mode'])} · {md(meta['target'])}",
        f"Run: {md(meta['run_id'])} · Guard: {md(meta['guard'])}",
        "",
    ]
    if status != "ready":
        header += ["Evidence is incomplete. Do not treat missing coverage as healthy.", ""]
    report = ["# Diagnosis", *header]
    brief = ["# Brief", *header]
    plan = ["# Fix plan", *header, "Proposals only. Obtain approval before changes.", ""]
    report.extend(["## Scope and provenance", ""])
    for key in ("scope", "versions", "phase_results", "phase_notes", "skills", "specialists"):
        info = json.dumps(meta[key], ensure_ascii=False, sort_keys=True)
        report.append(f"- {key}: {md(info)}")
    report += ["", "## Claims", ""]
    actions = 0
    severity = ["critical","high","medium","low","info"]
    for item in sorted(data["claims"],key=lambda c:severity.index(c["severity"])):
        heading = f"{item['id']} · {item['kind']} · {item['severity']} · {md(item['title'])}"
        citations = ", ".join(item["receipts"])
        summary = f"INFERRED: {md(item['statement'])} ({item['confidence']} confidence; {citations})"
        attempt = item["disproof"]
        report.extend([f"### {heading}", "", summary, "",
                       f"Disproof: {md(attempt['test'])} — {attempt['outcome']} "
                       f"({', '.join(attempt['receipts'])})", ""])
        brief.append(f"- **{heading}**: {summary}")
        if "fix" in item:
            actions += 1
            plan.extend([f"## {heading} ({citations})", ""])
            for key in ("action", "risk", "test", "rollback", "verify", "documents"):
                if key == "documents":
                    line = "- Documentation basis: " + ", ".join(item["fix"][key])
                elif key == "verify":
                    line = "- Read-only verification: " + md(item["fix"][key])
                else:
                    line = f"- {key.title()}: {md(item['fix'][key])}"
                plan.append(line)
                report.append(line)
            plan.append("")
            report.append("")
    if not actions:
        plan.append("No evidence-backed changes proposed.")
    if not data["claims"]:
        brief.append("No supported claims available.")
        report.append("No supported claims available.")
    report += ["", "## Receipts", ""]
    report.extend(evidence(row, facts) for row in data["receipts"])
    report += ["", "## Coverage", ""]
    for row in data["coverage"]:
        report.append(f"- {md(row['tool'])}: {md(row['status'])} — {md(row['reason'])}")
    if not data["coverage"]:
        report.append("No coverage recorded.")
    return {name: ("\n".join(lines).rstrip() + "\n").encode()
            for name, lines in zip(REPORTS, (report, brief, plan))}


def bundle(data):
    """Derived Markdown and canonical tables form the entire portable file set."""
    status = readiness(data)
    files = reports(data, status)
    files.update({f"{key}.json": encode({"schema": SCHEMA, key: data[key]}) for key in TABLES})
    check(all(len(value) <= MAX_FILE for value in files.values()), "Handoff too large")
    files["manifest.json"] = encode({
        "schema": SCHEMA, "run_id": data["metadata"]["run_id"], "readiness": status,
        "files": {name: sha(value) for name, value in files.items()},
    })
    return files


def prepare(draft, observations, coverage, metadata, *, root=None):
    public = public_metadata(metadata)
    roots = sequence(metadata.get("app_roots", [])) if root is not None else None
    facts = claims.validate(draft, observations, public, root=root, roots=roots)
    check(all(row["target"] == public["target"] for row in facts),
          "Observation does not belong to this target")
    return {"metadata": public, "coverage": public_coverage(coverage, facts), "observations": facts,
            "claims": draft["claims"], "receipts": draft["receipts"]}


def deliver(root, draft, *, observations, coverage, metadata):
    check(root is not None, "Run directory is required")
    files = bundle(prepare(draft, observations, coverage, metadata, root=root))
    return {**{name: files[name] for name in REPORTS},
            **{f"handoff/{name}": value for name, value in files.items()}}
