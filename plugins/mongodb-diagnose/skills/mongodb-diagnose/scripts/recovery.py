"""One transition gate and a bounded, non-authoritative view of the run."""

from contracts import check as require
from contracts import text

EXPENSIVE = frozenset(("count", "probe", "sample", "global-log", "explain"))
COSTS = EXPENSIVE | {"research", "identity", "catalogue"}
MAX_BYTES = 2000  # conservative UTF-8 bound, independent of the host tokenizer
HOLD = "HOLD: recovery cannot be reconciled. Preserve events.jsonl; do not dispatch or finalize.\n"


def _budget(state, cost):
    budgets = state["budgets"]
    keys = []
    if cost == "research":
        keys.append("research_ms")
    elif cost == "rendering":
        keys.append("rendering_ms")
    elif cost != "identity":
        keys.append("deployment_ms")
        if cost == "explain":
            keys.append("explain_ms")
        if cost in EXPENSIVE:
            keys.append(cost)
    for key in keys:
        require(budgets["spent"][key] < budgets["limits"][key], f"Exhausted {key} budget")


def check(state, action, *, cost=None, partial=False):
    """Check a proposed transition without mutation. Policy still gates every tool."""
    require(action in ("status", "resume", "identity", "call", "step", "phase", "decision",
                       "inherit", "final", "render_start", "render_end"), "Unknown action")
    if action == "status":
        return
    require(not state["closed"], "Run already closed")
    if action == "resume":
        require(state["recovery"] == "pending", "No recovery pending")
        require(brief(state) != HOLD, "Recovery hold; inspect journal")
        return
    if state["recovery"] == "identity":
        require(action == "identity" or action == "call" and cost == "identity",
                "Recheck deployment identity before continuing")
    else:
        require(not state["recovery"], "Pending recovery; run status and resume")
    if action == "render_end":
        require(state["render_start"] is not None, "No render in progress")
        return
    require(state["render_start"] is None, "Rendering not reconciled")
    if action == "call":
        if cost is not None:
            require(isinstance(cost, str) and cost in COSTS, "Unknown request cost")
            require(state["target"] or cost in ("identity", "research"), "Complete bounded identity preflight")
            _budget(state, cost)
        return
    attempts = state["attempts"].values()
    require(not any(a["status"] == "admitted" for a in attempts), "Reconcile outstanding admissions")
    if action in ("step", "phase", "final"):
        require(not any(a["status"] == "planned" for a in attempts),
                "Complete or cancel unsent plans before advancing")
    if action == "final" and partial is not True:
        require(state["target"] and state["phase"] == 6, "Full delivery requires phase 6 and identity")
        require(not any(a["status"] == "unknown" for a in attempts),
                "Unresolved attempts require a partial report")
    if action == "render_start":
        _budget(state, "rendering")


def _decision(row):
    """Include the strongest contrary observation and concrete evidence pointers."""
    evidence = ",".join(row.get("evidence", []))
    return (f"L{row['seq']} {row['status']}: {row['hypothesis']} — {row['reason']}; "
            f"contrary: {row.get('contrary', 'not recorded')}; next: {row['next']}"
            + (f"; evidence: {evidence}" if evidence else ""))


def _decisions(rows, room):
    """Keep current verdicts; reference complete records rather than clipping text."""
    if not rows:
        return ""
    current = {}
    for row in reversed(rows):
        current.setdefault(row["hypothesis"], row)
    if len(current) <= 16:
        full = "".join(_decision(r) + "\n" for r in current.values())
        if len(full.encode()) <= room:
            return full
    counts = {}
    for row in current.values():
        key = row["status"]
        counts[key] = counts.get(key, 0) + 1
    summary = ", ".join(f"{n} {key}" for key, n in counts.items())
    index = (f"Decisions: {summary}; events.jsonl:L{rows[0]['seq']}-L{rows[-1]['seq']} "
             "(kind=decision; last per hypothesis). Read cited lines for reasons and disproof.\n")
    for row in current.values():
        pointer = f"L{row['seq']} {row['status']}"
        choices = (f"{pointer}: {row['hypothesis']}; next: {row['next']}",
                   f"{pointer}; next: {row['next']}", pointer)
        for item in choices:
            if len(index.encode()) + len(item.encode()) + 1 <= room:
                index += item + "\n"
                break
        else:
            break
    return index


def _next(state):
    if state["closed"]:
        return "Closed. New session: fresh preflight; do not reuse grants."
    if state["recovery"] == "pending":
        after = "recheck identity" if state["target"] else "return to bounded preflight"
        return f"Run resume, then {after}. No ordinary calls or FINAL."
    if state["recovery"] == "identity":
        return "Recheck configured identity only. No ordinary calls or FINAL."
    if not state["target"]:
        return "Bounded identity preflight; no deployment work."
    if state["decisions"]:
        return f"Follow the decision at L{state['decisions'][-1]['seq']} after policy checks."
    return "Reconcile active block with the phase reference before dispatch."


def _pointers(state, statuses):
    return [f"{a['id']}:{a['status']}@L{a['seq']}" for a in state["attempts"].values()
            if a["status"] in statuses]


def _lines(state):
    """Include mandatory restrictions in full, then point to optional detail."""
    import history

    check(state, "status")
    context = state["context"]
    scope = text(context.get("scope", "unconfirmed"), 128)
    provenance = text(context.get("provenance", "none"), 128)
    guard = text(context.get("guard", "unverified"), 128)
    restrictions = history.constraints(context)
    prior = state["history"]
    budgets = state["budgets"]
    remaining = " ".join(f"{k}={max(0, v - budgets['spent'][k])}" for k, v in budgets["limits"].items())
    lines = [
        f"# Recovery {state['generation']} | {state['recovery'] or 'clear'} | events.jsonl:L{state['seq']}",
        f"Run {state['run_id']} packet {state['packet']}",
        (f"Target {state['target'] or 'unconfirmed'}; member {state['member'] or 'not shown'}; "
         f"connection generation {state['connection_generation']}; scope {scope}"),
        f"Phase {state['phase']} | active block: {state['step'] or 'not opened'}",
        (f"Permissions: {provenance}; guard {guard}; approved={context.get('approved') is True}. "
         "Read-only. Recheck policy and consent; this brief grants nothing."),
        "Constraints: " + ("; ".join(restrictions) or "none recorded"),
        f"Remaining: {remaining}",
        f"Next: {_next(state)}",
    ]
    if prior:
        lines.append(f"Historical {prior['source']}: {len(prior['blocked'])} repeat holds, "
                     f"{prior['unknown']} unknown; restrictions: " + "; ".join(prior["constraints"]))
    unresolved = _pointers(state, ("admitted", "planned", "unknown"))
    if unresolved:
        lines.append("Unresolved (never repeat uncertain calls): " + " ".join(unresolved))
        lines.append("Unknown time charges are conservative bounds, not server time.")
    return lines


def brief(state):
    """Do not expose raw prompts, documents, tool arguments, logs, grants or inventories."""
    try:
        base = "\n".join(_lines(state)) + "\n"
        base += _decisions(state["decisions"], MAX_BYTES - len(base.encode()))
        if len(base.encode()) > MAX_BYTES:
            return HOLD
        saved = _pointers(state, ("succeeded", "failed", "refused", "cancelled"))
        if saved:
            for n in range(min(len(saved), 8), 0, -1):
                candidate = base + f"Saved ({len(saved)} total): " + " ".join(saved[-n:]) + "\n"
                if len(candidate.encode()) <= MAX_BYTES:
                    return candidate
        return base
    except (KeyError, TypeError, ValueError, AttributeError):
        return HOLD
