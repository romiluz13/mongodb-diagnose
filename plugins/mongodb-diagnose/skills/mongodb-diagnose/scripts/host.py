"""Claude adapter. No network access; decisions precede dispatch, receipts follow."""

import json
import os
from pathlib import Path
import re
import shlex
import time

import journal
import packet
import policy
import receipts
import recovery
import source_map
from contracts import check, match
from intake import RUN, atomic, canonical, digest, inventory, local_roots, proposal

SCRIPT = Path(__file__).parent
SOURCE = SCRIPT / "diag.py"
INVOCATION = re.compile(r"^/(?:mongodb-diagnose:)?mongodb-diagnose(?:\s|$)")
WRITABLE = {
    "specialists.json",
    "scope.json",
    "inventory.json",
    "comparison.json",
    "dispositions.json",
    "decision.json",
    "draft.json",
    "request.json",
    "assessment.json",
}
PRIVATE = {
    ".git",
    ".ssh",
    ".aws",
    ".gnupg",
    ".kube",
    ".azure",
    ".netrc",
    ".npmrc",
    "credentials",
    "credentials.json",
    "id_rsa",
    "id_ed25519",
    ".claude",
    ".cursor",
    ".codex",
    "gcloud",
}


def words(command):
    """Only simple literal commands without expansion or shell operators."""
    if not isinstance(command, str) or len(command) > 16384 or not command.isprintable():
        return []
    quote = ""
    for char in command:
        if char in "'\"" and (not quote or char == quote):
            quote = "" if quote else char
        elif char == "\\" or (quote != "'" and char in "$`") or (not quote and char in "#!;&|<>(){}*?[]~"):
            return []
    return [] if quote else shlex.split(command)


def shell(root, cwd, argv):
    check(
        len(argv) >= 4 and argv[:2] == ["python3", "-I"] and (cwd / argv[2]) == root / "tools/diag.py",
        "Only the pinned helper is available",
    )
    raw = getattr(__loader__, "forms", None)
    forms = json.loads(raw if raw is not None else (SCRIPT / "forms.json").read_bytes())["forms"]
    for form in forms:
        tokens = shlex.split(form["command"])
        if tokens[:3] != ["python3", "-I", "RUN/tools/diag.py"] or len(tokens) != len(argv):
            continue
        if all((k.startswith("{") and k.endswith("}")) or k == v for k, v in zip(tokens[3:], argv[3:])):
            return
    raise ValueError("Use a documented diagnostic command")


def files(root, cwd, tool, args, ctx):
    supplied = args.get("file_path") or args.get("path")
    check(isinstance(supplied, str) and supplied, "An explicit scoped file is required")
    path = cwd / supplied
    check(
        path.resolve() == path
        and (not path.exists() or path.is_file() and path.stat().st_nlink == 1)
        and not any(part.lower() in PRIVATE or part.lower().startswith(".env") for part in path.parts),
        "Unconfirmed or private file",
    )
    if path.is_relative_to(root):
        parts = path.relative_to(root).parts
        if tool in ("Edit", "Write"):
            check(
                (len(parts) == 1 and parts[0] in WRITABLE)
                or (
                    len(parts) == 2
                    and parts[0] in ("findings", "app", "deployment")
                    and re.fullmatch(r"[\w.-]+\.(?:md|txt)", parts[1])
                ),
                "Only draft records and sanitized notes are editable",
            )
            return
        check(tool in ("Read", "Grep"), "Use explicit run files")
        return
    check(
        tool in ("Read", "Grep") and path.is_file() and path.stat().st_nlink == 1,
        "Use explicit files; directory searches cannot prove exclusions",
    )
    roots = list(local_roots(root, ctx["config"].get("app_roots", []))) if ctx.get("approved") else []
    check(
        path.is_relative_to(SCRIPT.parent)
        or (
            not path.is_relative_to(root.parent)
            and any(path.is_relative_to(p) and source_map.eligible(path.relative_to(p).as_posix()) for p in roots)
        ),
        "Outside confirmed application folders",
    )


def admission(state, root, tool, args):
    ctx = state["context"]
    check(ctx.get("approved") and not ctx.get("mismatch"), "Confirm the scoped read-only target")
    scope = ctx["config"]
    check(tool.startswith(scope["server"]), "Wrong MCP server")
    suffix = tool[len(scope["server"]) :]
    name = suffix.replace("_", "-")
    inv = inventory(root, ctx)
    check(inv["callables"].get(name) in (suffix, tool), "Use the exact discovered tool")
    check(
        not any(a["status"] == "admitted" for a in state["attempts"].values()),
        "Missing receipt: recover before another call",
    )
    fp = journal.fingerprint(name, args)
    grant = ctx.get("grant")
    probe = bool(
        grant
        and grant["generation"] == state["generation"]
        and grant["expires"] > time.time()
        and grant["fingerprint"] == fp
    )
    limits = state["history"].get("constraints", [])
    effective = {k: v for k, v in scope.items() if f"{k}=False" not in limits}
    preflight = bool(
        state["target"]
        and ctx.get("gates", {}).get("0") == "passed"
        and ctx.get("identity", {}).get("generation") == state["generation"]
    )
    cost = policy.decide(
        name,
        args,
        {
            **inv,
            **effective,
            "probe": probe and effective.get("allow_proposals", False),
            "preflight": preflight,
            "identity_only": bool(state["recovery"]),
            "stats": ctx.get("stats", {}) if ctx.get("stats_epoch") == state["generation"] else {},
        },
    )
    check(cost != "probe" or probe, "An exact operator grant is required")
    check(
        not ctx.get("stopped") or cost in ("identity", "research"), "Deployment work held after an uncertain result"
    )
    return name, fp, cost


def dispatch_call(root, state, event):
    tool, args = event["tool_name"], event["tool_input"]
    uid = match(event.get("tool_use_id"))
    ctx = state["context"].copy()
    if ctx.get("stats_epoch") != state["generation"]:
        ctx.pop("stats", None)
    if event["hook_event_name"] == "PreToolUse":
        name, fp, cost = admission(state, root, tool, args)
        key = next(
            (a["id"] for a in state["attempts"].values() if a["status"] == "planned" and a["fingerprint"] == fp),
            "A" + str(state["seq"] + 1),
        )
        if cost == "probe":
            ctx["grant"] = None
        data = dict(id=key, tool=name, fingerprint=fp, cost=cost, tool_use_id=uid, context=ctx)
        journal.append(root, "admit", data, source="host", expected_seq=state["seq"])
        return
    prior = next((a for a in state["attempts"].values() if a.get("tool_use_id") == uid), None)
    if not prior or prior["status"] != "admitted":
        return
    name = prior["tool"]
    response = event.get("tool_response")
    status = "unknown"
    observations = []
    if event["hook_event_name"] == "PermissionDenied":
        status = "refused"
    elif event["hook_event_name"] == "PostToolUseFailure":
        status = "failed"
        ctx["stopped"] = True
    elif (
        isinstance(response, dict)
        and tool.startswith(ctx["config"]["server"])
        and tool[len(ctx["config"]["server"]) :].replace("_", "-") == name
        and journal.fingerprint(name, args) == prior["fingerprint"]
    ):
        if response.get("isError"):
            status = "failed"
        elif isinstance(response.get("structuredContent"), dict):
            try:
                observations = receipts.capture(prior, response, args, state, ctx)
                ctx["stats_epoch"] = state["generation"]
                status = "succeeded"
            except (KeyError, TypeError, AttributeError, ValueError):
                ctx = state["context"].copy()
        elif prior["cost"] == "research" and response.get("content"):
            status = "succeeded"
    if status == "unknown" or status == "failed" and prior["cost"] in recovery.EXPENSIVE:
        ctx["stopped"] = True
    data = dict(
        id=prior["id"],
        tool_use_id=uid,
        status=status,
        observations=observations,
        response_digest=digest(response),
        context=ctx,
    )
    journal.append(root, "outcome", data, source="host", expected_seq=state["seq"])


def _mark(base, marker, data):
    base.mkdir(mode=0o700, exist_ok=True)
    ignore = base / ".gitignore"
    if not ignore.exists() and not ignore.is_symlink():
        atomic(ignore, "*\n")
    atomic(marker, canonical(data))


def _bind(base, marker, event, session, pin):
    check(event.get("tool_use_id") == session["install_id"], "Unmatched install receipt")
    result = event["tool_response"]
    check(not result.get("interrupted"), "Interrupted install")
    root = Path(result["stdout"].strip())
    check(
        root.parent == base and root.resolve() == root and root.name not in session["existing"],
        "Unexpected install destination",
    )
    match(root.name, RUN)
    state = journal.load(root)
    check(state["seq"] == 1 and state["packet"] == pin, "Unverified new packet")
    journal.append(root, "context", {"context": {"guard": "observed"}}, source="host", expected_seq=1)
    _mark(base, marker, {"run": root.name, "id": state["run_id"]})


def dispatch(event, pin):
    """Only sessions that explicitly invoked Diagnose receive a diagnostic seal."""
    name = event["hook_event_name"]
    cwd = Path(event["cwd"]).resolve(strict=True)
    base = Path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd).resolve(strict=True) / "mongodb-diagnostics"
    session_id = event.get("session_id")
    check(isinstance(session_id, str) and session_id and not base.is_symlink(), "Invalid project or session")
    marker = base / (".session-" + digest(session_id))
    tool = event.get("tool_name", "")
    args = event.get("tool_input", {})
    argv = words(args.get("command")) if tool == "Bash" else []
    installing = (
        len(argv) == 4
        and argv[:2] == ["python3", "-I"]
        and argv[3] == "install"
        and cwd / argv[2] == SOURCE
        and cwd == base.parent
    )
    if not marker.exists() and not marker.is_symlink():
        if (name == "UserPromptSubmit" and INVOCATION.match(event.get("prompt", ""))) or (
            name == "PreToolUse" and installing
        ):
            _mark(base, marker, {})
        else:
            return
    session = proposal(base, marker.name)
    root = base / match(session["run"], RUN) if "run" in session else None
    state = journal.load(root) if root else None
    if state:
        check(state["run_id"] == session["id"] and state["packet"] == pin, "Session binding mismatch")
        if not state["closed"] and name == "PreToolUse":
            packet.verify(root, pin)
    if name == "UserPromptSubmit":
        return
    if installing:
        check(not state or state["closed"], "Finish the current run first")
        if name == "PreToolUse":
            _mark(
                base,
                marker,
                {
                    "install_id": match(event.get("tool_use_id")),
                    "existing": [p.name for p in base.iterdir() if re.fullmatch(RUN, p.name)],
                },
            )
        elif name == "PostToolUse":
            _bind(base, marker, event, session, pin)
        return
    if name in ("PreCompact", "SessionStart"):
        if state and not state["closed"]:
            if name == "PreCompact" or state["recovery"] != "pending":
                journal.append(root, "compact", {}, source="host", expected_seq=state["seq"])
            if name == "SessionStart":
                return {
                    "hookSpecificOutput": {
                        "hookEventName": name,
                        "additionalContext": f"Diagnosis held. Run python3 -I '{root}/tools/diag.py' status, then resume and recheck identity.",
                    }
                }
        return
    if tool.startswith("mcp__"):
        if name != "PreToolUse" and (not state or state["closed"]):
            return
        check(state and not state["closed"], "No active diagnosis")
        if name == "PreToolUse" and recovery.brief(state).startswith("HOLD"):
            raise ValueError("Recovery brief cannot be reconciled")
        return dispatch_call(root, state, event)
    if name != "PreToolUse":
        return
    if state and state["closed"]:
        if tool in ("Edit", "Write", "NotebookEdit"):
            path = (cwd / (args.get("file_path") or args.get("notebook_path"))).resolve()
            check(not path.is_relative_to(base), "Delivered files are sealed")
        return
    if tool in ("Skill", "ToolSearch", "AskUserQuestion"):
        if tool == "Skill":
            match(args.get("skill"), r"(?:mongodb:)?mongodb(?:-[a-z-]+)?")
        return
    if not root:
        check(
            tool == "Read" and (cwd / args["file_path"]).resolve().is_relative_to(SCRIPT.parent),
            "Install the packet before diagnosis",
        )
    elif tool == "Bash":
        shell(root, cwd, argv)
    else:
        files(root, cwd, tool, args, state["context"])
