"""Pair normalized native traces without launching a model or reading raw sessions."""

from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median, pvariance

from grading import CASES, EVALS, check, fields, grade, load, read


LEDGER = load(Path(__file__).resolve().parent, "ledger.json")
PLAN = LEDGER["plan"]
SCHEMA = LEDGER["run_schema"]
CONDITIONS = ("harness", "harness_version", "model_version", "mcp_version", "permission_mode")
METRICS = {
    "first_answer_ms": "incident-slow-order-list",
    "input_tokens": "baseline-review-shop-api",
}


def fixture_digest():
    """Fingerprint all case inputs and the rubric, independently of replay controls."""
    digest = sha256()
    for name in ("shop.json", "truth.json", *(case + "/prompt.md" for case in sorted(CASES))):
        digest.update(name.encode() + b"\0" + sha256(read(EVALS, name)).digest())
    return digest.hexdigest()


def trace_digest(events):
    return sha256(json.dumps(events, sort_keys=True, allow_nan=False).encode()).digest()


def validate_trial(row, fixture):
    fields(row, " ".join(SCHEMA["required"]))
    check(row["kind"] == "native" and type(row["schema"]) is int and row["schema"] == 2, "not native")
    check(row["fixture_sha256"] == fixture, "different fixture")
    check(row["harness"] in SCHEMA["properties"]["harness"]["enum"], "unknown harness")
    check(row["arm"] in PLAN["arms"] and isinstance(row["case"], str) and row["case"] in CASES,
          "unknown arm or case")
    check(type(row["repetition"]) is int and 0 < row["repetition"] <= 100, "invalid repetition")
    for key in (*CONDITIONS, "run_id", "capture_sha256", "revision"):
        check(isinstance(row[key], str) and re.fullmatch(SCHEMA["$defs"]["label"]["pattern"], row[key]),
              "invalid condition")
    check(re.fullmatch("[0-9a-f]{64}", row["capture_sha256"]) and re.fullmatch("[0-9a-f]{40}", row["revision"]),
          "invalid provenance")


def ingest(directory):
    """Reject duplicate or incompatible evidence; never select only favorable files."""
    fixture = fixture_digest()
    runs, captures, conditions = set(), set(), set()
    traces = {trace_digest(load(EVALS / case, "control.json")) for case in CASES}
    revisions = defaultdict(set)
    pairs = defaultdict(dict)
    check(directory.is_dir() and not directory.is_symlink(), "missing trial directory")
    for number, path in enumerate(directory.iterdir(), 1):
        check(number <= 600 and path.suffix == ".json", "unexpected trial input")
        row = load(directory, path.name)
        validate_trial(row, fixture)
        key = (row["case"], row["repetition"])
        arm = row["arm"]
        trace = trace_digest(row["events"])
        check(row["run_id"] not in runs and row["capture_sha256"] not in captures
              and arm not in pairs[key] and trace not in traces, "duplicate or synthetic run")
        traces.add(trace)
        runs.add(row["run_id"])
        captures.add(row["capture_sha256"])
        conditions.add(tuple(row[field] for field in CONDITIONS))
        revisions[arm].add(row["revision"])
        check(len(conditions) == 1 and len(revisions[arm]) == 1, "incompatible trials")
        pairs[key][arm] = {
            "capture_sha256": row["capture_sha256"], "revision": row["revision"],
            **grade(row["case"], row["events"]),
        }
    check(not revisions["old_skill"].intersection(revisions["with_skill"]), "same revision")
    return dict(sorted(pairs.items()))


def compare(directory):
    """Gate on all complete pairs. Missing observations are never converted to zero."""
    out = {"kind": "native-comparison", "status": "inconclusive", "pairs": 0, "reasons": []}
    reasons = out["reasons"]
    try:
        pairs = ingest(directory)
    except (OSError, ValueError, RecursionError):
        reasons.append("missing, invalid, duplicated or incompatible trial inputs")
        return out
    out["pairs"] = sum(len(pair) == 2 for pair in pairs.values())
    out["fixture_sha256"] = fixture_digest()
    out["criteria"] = PLAN
    out["scores"] = [{"case": case, "repetition": n, **pair} for (case, n), pair in pairs.items()]
    for case in CASES:
        numbers = [n for (name, n), pair in pairs.items() if name == case and len(pair) == 2]
        if len(numbers) < PLAN["minimum_pairs_per_case"] or numbers != list(range(1, len(numbers) + 1)):
            reasons.append(f"insufficient paired repetitions: {case}")
    if len(pairs) != out["pairs"]:
        reasons.append("unpaired trial")
    if any(not score["qualifying"] for (case, _), pair in pairs.items()
           for score in pair.values() if CASES[case]["mode"] != "preflight"):
        reasons.append("missing qualifying compact boundary")
    if reasons:
        return out
    recovery_pairs = [pair for (case, _), pair in pairs.items() if CASES[case]["mode"]!="preflight"]
    if any(not score["recovery_input_tokens"] for pair in recovery_pairs for score in pair.values()):
        reasons.append("missing measured recovery inputs")
        return out
    if any(pair["with_skill"]["max_brief_tokens"] > PLAN["max_brief_tokens"]
           for pair in recovery_pairs):
        reasons.append("recovery brief over budget")
    if any(pair["with_skill"]["recovery_input_tokens"] >
           pair["old_skill"]["recovery_input_tokens"]*(1-PLAN["minimum_recovery_reduction"])
           for pair in recovery_pairs):
        reasons.append("insufficient paired recovery input reduction")
    out["candidate_variance"] = {}
    reductions = {}
    for metric, case in METRICS.items():
        samples = [(pair["old_skill"][metric], pair["with_skill"][metric])
                   for (name, _), pair in pairs.items() if name == case]
        if any(not old or not new for old, new in samples):
            reasons.append(f"missing or zero {metric}")
            return out
        reductions[metric] = median((old - new) / old for old, new in samples)
        out["candidate_variance"][metric] = pvariance(new for _,new in samples)
    out["reductions"] = reductions
    for metric, reduction in reductions.items():
        if reduction < PLAN["minimum_reduction"][metric]:
            reasons.append(f"insufficient reduction: {metric}")
    if any(pair["with_skill"]["status"] != "passed" for pair in pairs.values()):
        reasons.append("candidate failed a deterministic check")
    out["status"] = "failed" if reasons else "passed"
    return out
