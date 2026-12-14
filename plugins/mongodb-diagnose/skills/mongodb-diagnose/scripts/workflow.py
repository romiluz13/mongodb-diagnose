"""Command orchestration. The journal, never an editable note, decides what is next."""

import json
import re

import capabilities
import diagnostics
import history
import journal
import recovery
import render
import research
import source_map
import versions
import verify
from contracts import check, match, sha, text
from intake import RUN, atomic, authorize, canonical, challenge, configure
from intake import inventory, local_roots, proposal, route, specialist_text


def update(root, state, **values):
    return journal.append(root, "context", {"context": {**state["context"], **values}}, expected_seq=state["seq"])


def check_siblings(root, ctx):
    """A fresh run may acknowledge an interrupted sibling, but never inherit its grants."""
    config = ctx["config"]
    for sibling in root.parent.iterdir():
        if sibling == root or not re.fullmatch(RUN, sibling.name):
            continue
        if sibling.name in config.get("reviewed_siblings", []):
            continue
        if not (sibling / "events.jsonl").exists() and not (sibling / "VALIDATION.md").exists():
            continue
        if sibling.name == config.get("predecessor"):
            continue
        prior = history.inspect(sibling)
        check(
            prior["verified"] and (prior["target"] != config["target"] or prior["closed"] and not prior["unknown"]),
            f"Review prior run {sibling.name} before approving a fresh scope",
        )


def identity(root, state):
    ctx = state["context"]
    check(ctx.get("approved") and not ctx.get("mismatch"), "Confirm a stable configured deployment")
    config = ctx["config"]
    proof = ctx.get("identity", {})
    check(proof.get("generation") == state["generation"], "Obtain a fresh identity receipt")
    check(
        config.get("members") or ctx.get("approved_epoch") == state["generation"],
        "Reconfirm the configured hostless deployment in the operator terminal",
    )
    return journal.append(
        root, "identity", {"target": config["target"], "member": proof["member"]}, expected_seq=state["seq"]
    )


def _research(root, state, tool, args):
    """Local public lookups use the research clock even after database time expires."""
    ctx = state["context"]
    installed = ctx.get("config", {}).get("installed", {})
    if tool == "fetch":
        scope = ctx["config"]
        private = {
            scope["target"],
            *scope["databases"],
            *scope.get("members", []),
            *(ns.split(".", 1)[1] for ns in scope.get("collections", [])),
        }
        private.update(scope[k] for k in ("project", "cluster") if scope.get(k))
        path = args[0].split("://", 1)[-1].partition("/")[2]
        check(
            not any(re.search(r"(?<![\w-])" + re.escape(token) + r"(?![\w-])", path, re.I) for token in private),
            "Use only generic official sources",
        )
    fp = journal.fingerprint(tool, {"args": args})
    key = f"D{state['seq'] + 1}"
    data = dict(id=key, tool=tool, fingerprint=fp, cost="research", tool_use_id=key)
    state = journal.append(root, "admit", data, source="host", expected_seq=state["seq"])
    received = {"id": key, "status": "failed", "observations": []}
    try:
        if tool == "versions":
            checked = versions.check(root, installed)
            result = canonical(checked)
            received["context"] = {**ctx, "versions": checked}
        else:
            series = ".".join(installed.get("server", "").removeprefix("v").split(".")[:2])
            current = ctx.get("versions", {}).get("server", {}).get("latest_stable", "")
            result = research.fetch(
                root, args[0], series if series != "unknown" else "", current if current != "unknown" else ""
            )
        received["status"] = "succeeded"
        return result
    finally:
        journal.append(root, "outcome", received, source="host", expected_seq=state["seq"])


def check_phase(root, state, n):
    ctx = state["context"]
    journal.check(state, "phase")
    check(
        n == state["phase"] and state["target"] and ctx.get("approved") and not ctx.get("mismatch"),
        "Phase, target or approval missing",
    )
    if n == 0:
        check(ctx.get("versions"), "Run versions before leaving preflight")
        check_siblings(root, ctx)
        if predecessor := ctx["config"].get("predecessor"):
            if not state["history"]:
                state = journal.append(root, "inherit", {"source": predecessor}, expected_seq=state["seq"])
            check(state["history"]["source"] == predecessor, "Unexpected predecessor")
        result = "passed"
    else:
        assessment = proposal(root, "assessment.json")
        record = assessment.get(str(n))
        check(isinstance(record, dict) and set(record) == {"result", "basis"}, "Record this phase and its basis")
        result = match(record["result"], "passed|partial|not-applicable|failed")
        text(record["basis"], 256)
        if n == 5 and result == "passed":
            check(state["decisions"], "Record the disproof decision first")
            current = {a["hypothesis"]: a["status"] for a in state["decisions"]}
            check("pending" not in current.values(), "Resolve pending decision")
    gates = {**ctx.get("gates", {}), str(n): result}
    notes = {**ctx.get("notes", {}), str(n): record["basis"] if n else "confirmed target and scope"}
    update(root, state, gates=gates, notes=notes)
    return f"Phase {n}: {result}"


def public_versions(ctx):
    data = dict(ctx["config"].get("installed", {}))
    for product, info in ctx.get("versions", {}).items():
        for key in ("latest_stable", "latest_compatible", "source"):
            data[f"{product}.{key}"] = info[key]
        data[f"{product}.compatible_source"] = info.get("compatible_source", "unknown")
    data["inventory"] = ctx["inventory_digest"]
    data["bundle"] = ctx["config"].get("bundle_digest", "unknown")
    return data


def observations(state):
    return [row for a in state["attempts"].values() if a["status"] == "succeeded" for row in a["observations"]]


def specialist_coverage(root, ctx, draft, partial):
    """A listed skill is not evidence of use. Verify cited sections independently."""
    config = ctx["config"]
    consulted = set()
    for receipt in draft.get("receipts", []):
        if receipt.get("type") != "skill":
            continue
        name = receipt["skill"]
        source = config.get("skill_sources", {}).get(name)
        check(source and ctx.get("approved"), "No operator-confirmed specialist source")
        body = specialist_text(source["directory"], name)
        check(
            sha(body.encode()) == source["sha256"]
            and receipt["section"]
            in [line.lstrip("#").strip() for line in body.splitlines() if line.startswith("#")],
            "Unverified skill section or changed source",
        )
        consulted.add(name)
    installed = set(config.get("skills", []))
    relevant = {row["name"] for row in route(ctx)["skills"]}
    decisions = proposal(root, "specialists.json", {})
    check(isinstance(decisions, dict) and decisions.keys() <= installed | relevant, "Unexpected skill disposition")
    rows = {}
    for name in sorted(installed | relevant):
        if name in decisions:
            reason = text(decisions[name], 200)
            check(len(reason.split()) >= 3, "Describe how this skill changed the decision or why it was skipped")
            rows[name] = ("Section verified: " if name in consulted else "Reported: ") + reason
        elif name not in installed:
            rows[name] = "Unavailable; requested signal lacks an installed specialist"
        elif name not in relevant and name not in consulted:
            rows[name] = "Not applicable to the recorded signals"
        else:
            check(partial, "Document the specialist decision or non-use in specialists.json")
            rows[name] = "Not assessed"
    return rows


def delivery(root, state, partial):
    ctx = state["context"]
    journal.check(state, "final", partial=partial)
    check(ctx.get("config") and not ctx.get("mismatch"), "Hold: missing scope or identity mismatch")
    config = ctx["config"]
    inv = inventory(root, ctx)
    gates = ctx.get("gates", {})
    complete = all(gates.get(str(n)) in {"passed", "not-applicable"} for n in range(6))
    check(
        partial or complete and ctx.get("approved") and not ctx.get("stopped"),
        "Missing or failed phase: only a labeled partial assessment is possible",
    )
    attempts = {key: a for key, a in state["attempts"].items() if a["tool"] not in ("versions", "fetch")}
    rows = capabilities.coverage(inv, attempts, proposal(root, "dispositions.json", {}))
    coverage_gaps = any(
        r["status"]
        in (
            "failed",
            "unknown",
            "changed",
            "partial",
            "cancelled",
            "refused",
            "not assessed",
            "unavailable",
            "deferred",
        )
        for r in rows
    )
    check(partial or not coverage_gaps, "Use partial delivery to disclose coverage gaps")
    metadata = dict(
        mode=config["mode"],
        target=state["target"] or "unconfirmed",
        guard=ctx["guard"],
        run_id=state["run_id"],
        scope=f"{len(config['databases'])} scoped databases",
        versions=public_versions(ctx),
        phase_results=gates,
        phase_notes=ctx.get("notes", {}),
        skills=config.get("skills", []),
        partial=partial,
        app_roots=list(local_roots(root, config.get("app_roots", []))) if ctx.get("approved") else [],
    )
    draft = proposal(root, "draft.json")
    metadata["specialists"] = specialist_coverage(root, ctx, draft, partial)
    if not partial:
        check(draft.get("claims"), "A full report needs supported claims")
    state = journal.append(root, "render_start", {}, expected_seq=state["seq"])
    try:
        files = render.deliver(root, draft, observations=observations(state), coverage=rows, metadata=metadata)
        check(
            partial or json.loads(files["handoff/manifest.json"])["readiness"] == "ready",
            "Only partial evidence available. Review and use validate --partial.",
        )
        (root / "handoff").mkdir(exist_ok=True, mode=0o700)
        for key, data in files.items():
            atomic(root / key, data)
        result = verify.verify(root)
        check(partial or result["readiness"] == "ready", "Only partial evidence available")
    finally:
        state = journal.append(root, "render_end", {}, expected_seq=state["seq"])
    journal.append(
        root, "final", {"partial": partial, "manifest": result["manifest_sha256"]}, expected_seq=state["seq"]
    )
    return canonical(result)


def command(root, pin, argv):
    state = journal.load(root)
    check(state["packet"] == pin, "Journal belongs to another packet")
    ctx = state["context"]
    if argv == ["status"]:
        return recovery.brief(state)
    if argv == ["doctor"]:
        return canonical(
            {
                "packet": pin,
                "guard": ctx.get("guard", "instructed"),
                "public_research": "HTTPS via Python standard library",
                "receipt_support": "unqualified until native host tests pass",
            }
        )
    if argv == ["verify"]:
        result = verify.verify(root)
        check(result["manifest_sha256"] == state.get("manifest"), "Delivery differs from sealed journal")
        return canonical(result)
    if argv == ["facts"]:
        return canonical(observations(state)[-25:])
    check(not state["closed"], "Sealed diagnostic run; begin a linked verification run")
    check(argv, "Specify a helper operation")
    op, *args = argv
    if op == "abandon" and not args:
        journal.append(root, "abandon", {}, expected_seq=state["seq"])
        return "Abandoned; evidence retained. No change authority."
    check(recovery.brief(state) != recovery.HOLD, "Recovery hold; preserve records")
    if op == "resume" and args in ([], ["--begin"]):
        check(not args or not state["recovery"], "Finish the current recovery first")
        state = journal.append(root, "compact" if args else "resume", {}, expected_seq=state["seq"])
        return recovery.brief(state)
    if op == "identity" and not args:
        return recovery.brief(identity(root, state))
    if argv == ["approve"]:
        check_siblings(root, ctx)
        authorize(root, state)
        return "Operator decision recorded."
    check(not state["recovery"], "Complete recovery first")
    if ctx.get("stopped") and (op in ("phase", "step", "plan", "probe") or args[:1] == ["--phase"]):
        raise ValueError("Deployment work stopped; finish a partial assessment from saved evidence")
    if argv == ["configure"]:
        state = configure(root, state)
        return "Review scope in an independent operator terminal. No deployment work yet."
    if op == "probe" and len(args) == 1:
        challenge(root, state, args[0])
        return "Single-use proposal awaiting operator review."
    if op == "inspect" and len(args) == 1:
        return canonical(history.inspect(root.parent / match(args[0], RUN)))
    if op == "phase" and len(args) == 2:
        n = int(match(args[0], "[0-6]"))
        keys = [
            path.read_text().splitlines()[-1] for path in (root / "tools/skill/references").glob(f"phase-{n}*.md")
        ]
        check(f"Phase key: {args[1]}" in keys, "Read the active phase reference")
        if n:
            check(str(n - 1) in ctx.get("gates", {}), "Missing prior gate")
        journal.append(root, "phase", {"phase": n}, expected_seq=state["seq"])
        return f"Phase {n} opened"
    if op == "step" and len(args) == 1:
        journal.append(root, "step", {"title": args[0]}, expected_seq=state["seq"])
        return "Step opened"
    if op == "cancel" and len(args) == 1:
        journal.append(root, "cancel", {"id": match(args[0])}, expected_seq=state["seq"])
        return "Unsent request cancelled"
    if op == "plan" and len(args) == 1:
        from host import admission

        request = proposal(root, "request.json")
        tool, fp, cost = admission(state, root, ctx["config"]["server"] + request["tool"], request["arguments"])
        journal.append(
            root,
            "plan",
            dict(id=match(args[0]), tool=tool, fingerprint=fp, cost=cost),
            expected_seq=state["seq"],
        )
        return "Planned; no call authorized by planning"
    if argv == ["decision"]:
        journal.append(root, "decision", proposal(root, "decision.json"), expected_seq=state["seq"])
        return "Decision recorded"
    if (op == "sources" and len(args) in (1, 2)) or (op == "location" and len(args) == 4):
        return canonical(source_map.locate(root, ctx, args))
    if argv == ["workflow"]:
        check(ctx.get("config"), "Configure a scope first")
        return canonical(route(ctx))
    if argv == ["compare"]:
        data = proposal(root, "comparison.json")
        check(isinstance(data, dict) and data.keys() <= {"current", "previous"}, "Invalid comparison record")
        target = ctx.get("config", {}).get("target")
        result = diagnostics.compare(data.get("current"), data.get("previous"))
        if not target or any(isinstance(row, dict) and row.get("target") != target for row in data.values()):
            result.update(comparable=False, quality="not-comparable", deltas={})
            result["reasons"].append("Both windows must refer to the configured deployment.")
        return canonical(result)
    if argv == ["versions"] or op == "fetch" and len(args) == 1:
        check(ctx.get("config"), "Configure a scope before public lookups")
        return _research(root, state, op, args)
    if op == "quote" and 1 <= len(args) <= 2:
        return research.quote(root, args)
    if op == "validate" and len(args) == 2 and args[0] == "--phase":
        return check_phase(root, state, int(match(args[1], "[0-5]")))
    if op == "validate" and args in ([], ["--partial"]):
        return delivery(root, state, bool(args))
    raise ValueError("Unknown command or invalid arguments; consult shell-and-recording.md")
