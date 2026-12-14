"""Pure workflow guidance and window comparisons; no I/O or skill execution."""

import re
from math import isfinite

from contracts import utc


_SCOPES = {
    "triage": (
        (
            "Bound one symptom by affected path, impact and time window.",
            "Choose the cheapest observation that separates the leading explanations.",
            "Name the next check, its owner and the condition for escalation.",
        ),
        "Stop at the first supported next action or explicit evidence gap.",
    ),
    "incident": (
        (
            "Give a supported first decision before optional research: blast radius, mitigation "
            "proposal or hold, owner, rollback trigger, recovery signal and uncertainty.",
            "Align change events with a matched healthy baseline. If either window is missing "
            "or mismatched, report comparison unavailable.",
            "Investigate only signals that could change mitigation. Correlation is not cause.",
        ),
        "Stop at a supported recovery decision or a named escalation with a recheck condition.",
    ),
    "baseline": (
        (
            "Define representative peak and ordinary workload windows and inventory versions.",
            "Map application and deployment health. Retain full denominators, gaps and variability.",
            "Rank supported risks; preserve matched measurements for later verification.",
        ),
        "Stop when representative coverage and unresolved gaps are recorded.",
    ),
    "deep-dive": (
        (
            "Choose one bounded hypothesis, impacted path and discriminating observation.",
            "Trace the application path to deployment evidence; test the strongest alternative.",
            "State what would overturn the conclusion and how to verify a proposed intervention.",
        ),
        "Stop when the hypothesis is supported, refuted or blocked by a specific missing observation.",
    ),
    "verification": (
        (
            "Link the prior finding, change boundary, target threshold and guardrails.",
            "Match before and after windows and compare the target plus regressions.",
            "Classify verified, regressed or inconclusive against the original criteria. "
            "Missing evidence or a broken link means inconclusive.",
        ),
        "Stop after the verdict and next action for the named change; do not reopen the full audit.",
    ),
}


# Match explicit topic tags, not arbitrary prose or incidental negations.
_SPECIALISTS = {
    "mongodb-connection": (
        "connection|connections|pool|pool exhaustion|connection pool|connection timeout|driver",
        "Separate application pool waits from server latency.",
        "Check client lifetime, checkout waits and connection counts in the same interval.",
    ),
    "mongodb-query-optimizer": (
        "optimizer|query|slow query|slow queries|query optimization|index|indexes|indexing|explain|collscan",
        "Investigate one costly query shape.",
        "Compare execution frequency, examined versus returned counts and plan evidence.",
    ),
    "mongodb-schema-design": (
        "schema|schema design|data model|document growth|unbounded arrays|schema evolution|mixed types",
        "Test whether document shape drives the observed cost or incorrect results.",
        "Check type and growth distributions, access patterns and write amplification.",
    ),
    "mongodb-search-and-ai": (
        "search|atlas search|vector|vector search|hybrid search|$search|$vectorsearch",
        "Separate search-stage cost from downstream processing.",
        "Check search index state, filter selectivity and returned candidate counts.",
    ),
    "mongodb-atlas-stream-processing": (
        "asp|streams|stream processing|atlas stream processing|stream processor",
        "Locate lag in the streaming path.",
        "Compare source throughput, processor errors and sink backpressure.",
    ),
    "mongodb-qe-size-estimation": (
        "qe|qe size|queryable encryption|queryable encryption sizing",
        "Bound Queryable Encryption storage and memory overhead.",
        "Use sanitized field counts, cardinality and storage summaries; exclude CSFLE.",
    ),
    "mongodb-mcp-setup": (
        "setup|mcp setup|mcp configuration|mcp access",
        "Clarify missing diagnostic access.",
        "Record unavailable telemetry and request a sanitized read-only summary.",
    ),
    "mongodb-natural-language-querying": (
        "query writing|query translation|natural language querying|read only query",
        "Express a narrowly scoped read-only evidence request.",
        "Specify namespace, allowed fields, time bound and maximum result size.",
    ),
}


def _checked(values: list[str]) -> set[str]:
    if (not isinstance(values, list) or len(values) > 512
            or not all(isinstance(v, str) and 0 < len(v) <= 128 and v.isprintable() and v.strip()
                       for v in values)):
        raise ValueError("Expected a bounded list of nonempty topic tags or skill IDs.")
    return set(values)


def plan(mode: str, signals: list[str], installed: list[str]) -> dict:
    """Select scope and relevant reading only. A route is neither evidence nor authority."""
    if not isinstance(mode, str) or mode not in _SCOPES:
        raise ValueError("Expected triage, incident, baseline, deep-dive or verification.")
    topics = {" ".join(v.lower().replace("_", " ").replace("-", " ").split())
              for v in _checked(signals)}
    available = _checked(installed)
    steps, stop = _SCOPES[mode]
    choices = []
    unmatched = topics.copy()
    for name, (aliases, reason, fallback) in _SPECIALISTS.items():
        matched = topics.intersection(aliases.split("|"))
        if not matched:
            continue
        unmatched.difference_update(matched)
        choices.append({
            "name": name, "installed": name in available, "reason": reason, "fallback": fallback,
        })
    return {
        "mode": mode,
        "steps": list(steps),
        "stop_when": stop,
        "skills": choices,
        "router": {
            "installed": "mongodb" in available,
            "needed": bool(unmatched),
            "guidance": "Clarify unmatched signals. An upstream router is not an installed specialist. "
                        "Record the rule that changed the decision or a reason for non-use.",
        },
        "versions": (
            "Check latest stable and latest compatible separately from installed and tested each run. "
            "Separate server, FCV, hosting, driver, MCP and skills. Mark unknowns; never auto-upgrade."
        ),
        "work_plan": (
            "Rank proposals by measured impact, confidence and reversibility. Include an owner, risk, "
            "prerequisite, test, rollback and read-only recheck with a success threshold and window."
        ),
    }


_CONTEXT = ("target", "member", "role", "namespace", "shape", "workload", "population", "sampling", "source")
_FIELDS = {*_CONTEXT, "deployment", "window_start", "window_seconds", "complete", "counter_reset",
           "coverage", "samples", "metrics"}
_UNRESOLVED = {
    "unknown", "unresolved", "unavailable", "unconfirmed", "preconfigured", "missing", "n/a",
    "none", "null", "not available", "not known", "not shown", "not-shown", "?", "-", "*",
}
_SERIES = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,127}")


def _number(value: object) -> bool:
    """Require a finite JSON measurement, not a boolean or an overflowing integer."""
    if type(value) not in (int, float):
        return False
    try:
        return isfinite(value)
    except OverflowError:
        return False


def _measurements(record: dict) -> dict:
    metrics = record.get("metrics")
    if not isinstance(metrics, dict) or len(metrics) > 256:
        return {}
    return {k: v for k, v in metrics.items()
            if isinstance(k, str) and _SERIES.fullmatch(k) and _number(v)}


def _delta(before: float, after: float) -> dict | None:
    """Change is current minus previous. Zero baselines have no percent change."""
    change = after - before
    if not _number(change):
        return None
    percent = change / abs(before) * 100 if before else None
    return {
        "previous": before,
        "current": after,
        "change": change,
        "percent": percent if _number(percent) else None,
    }


def _quality(record: dict, side: str) -> list[str]:
    """Never infer a full population, nonzero denominator or stable counters."""
    reasons = []
    if record.keys() - _FIELDS:
        reasons.append(f"Unrecognized {side} comparison fields.")
    if record.get("complete") is not True or record.get("counter_reset") is not False:
        reasons.append(f"Check {side} completeness and counter resets.")
    if not _number(record.get("coverage")) or record["coverage"] != 1:
        reasons.append(f"Missing or incomplete {side} coverage (expected fraction 1).")
    if type(record.get("samples")) is not int or record["samples"] <= 0:
        reasons.append(f"Invalid {side} sample count.")
    return reasons


def _mismatches(current: dict, previous: dict) -> list[str]:
    if not isinstance(current, dict) or not isinstance(previous, dict):
        return ["Both current and previous records are required."]
    reasons = []
    for key in (*_CONTEXT, "deployment"):
        if key == "deployment" and key not in current and key not in previous:
            continue
        value = current.get(key)
        if (not isinstance(value, str) or not value.isprintable() or not value.strip()
                or value.strip().lower() in _UNRESOLVED or value != previous.get(key)):
            reasons.append(f"Missing or mismatched {key}.")
    duration, prior = current.get("window_seconds"), previous.get("window_seconds")
    if type(duration) is not int or type(prior) is not int or duration <= 0 or duration != prior:
        reasons.append("Missing, invalid or mismatched window_seconds.")
    else:
        try:
            gap = utc(current.get("window_start")) - utc(previous.get("window_start"))
            if gap.days * 86400 + gap.seconds < duration:
                reasons.append("Previous window must end before or at the current window start.")
        except ValueError:
            reasons.append("Both records require a valid UTC window_start.")
    return reasons + _quality(current, "current") + _quality(previous, "previous")


def compare(current: dict, previous: dict) -> dict:
    """Compare supplied matched summaries, not raw counters or observation receipts.

    Series names identify statistic and unit. Partial results support only the
    listed arithmetic, never a finding, causality, recovery or a global verdict.
    """
    reasons = _mismatches(current, previous)
    deltas = {}
    if not reasons:
        now, prior = _measurements(current), _measurements(previous)
        for key in sorted(now.keys() & prior.keys()):
            delta = _delta(prior[key], now[key])
            if delta is not None:
                deltas[key] = delta
        if not deltas:
            reasons.append("No common finite measurements with matching names and units.")
        elif len(deltas) != max(len(current["metrics"]), len(previous["metrics"])):
            reasons.append("One or more series are missing, invalid or outside numeric range.")
    quality = "partial" if reasons else "matched"
    return {
        "comparable": bool(deltas),
        "quality": quality if deltas else "not-comparable",
        "basis": "Arithmetic on supplied summaries only; not evidence. Verify both windows against receipts.",
        "reasons": reasons,
        "deltas": deltas,
    }
