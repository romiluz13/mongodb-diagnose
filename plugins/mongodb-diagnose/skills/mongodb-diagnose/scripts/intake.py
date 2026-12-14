"""Validate local proposals. Only the separate terminal ceremony creates grants."""

import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time

import capabilities
import diagnostics
import journal
from contracts import check, match, read, text

MODES = {"triage", "incident", "baseline", "deep-dive", "verification"}
FLAGS = {"query_text", "documents", "counts", "atlas", "local", "allow_proposals"}
SCOPE = {
    "target",
    "mode",
    "server",
    "connection",
    "databases",
    "collections",
    "members",
    "signals",
    "installed",
    "app_roots",
    "skills",
    "skill_sources",
    "project",
    "cluster",
    "tier",
    "predecessor",
    "reviewed_siblings",
    "bundle_digest",
    "members_by_collection",
} | FLAGS
RUN = r"\d{8}T\d{6}Z"
MEMBER = r"[\w.-]+(?::\d+)?|\[[a-fA-F0-9:]+\](?::\d+)?"


def canonical(data):
    return json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(canonical(data).encode()).hexdigest()


def atomic(path, data):
    """Same-directory replacement; never follow a pre-existing destination."""
    check(path.parent.resolve() == path.parent, "Invalid output directory")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def proposal(root, name, default=None):
    def distinct(pairs):
        obj = dict(pairs)
        check(len(obj) == len(pairs), "Repeated JSON field")
        return obj

    if default is not None and not (root / name).exists():
        return default
    try:
        check((root / name).stat(follow_symlinks=False).st_nlink == 1, "Invalid link")
        raw = read(root, name, 2_000_000)
        result = json.loads(raw, object_pairs_hook=distinct)
        canonical(result)
        return result
    except (ValueError, OSError, RecursionError):
        raise ValueError(f"Missing, linked or invalid {name}") from None


def strings(obj, key, pattern=None):
    values = obj.get(key, [])
    check(isinstance(values, list) and len(values) <= 512, "Invalid list")
    for value in values:
        match(value, pattern) if pattern else text(value, 120)
    check(len(values) == len(set(values)), "Duplicate entry")
    return values


def local_roots(root, paths):
    project = root.parent.parent
    for path in paths:
        folder = project / path
        check(
            not Path(path).is_absolute()
            and folder == folder.resolve()
            and folder.is_dir()
            and folder.is_relative_to(project)
            and not folder.is_relative_to(root.parent),
            "Application folders must be relative to the project",
        )
        yield str(folder)


def specialist_text(path, name):
    """Only operator-confirmed local specialist bodies, never arbitrary folder searches."""
    folder = Path(path)
    check(
        folder.is_absolute() and folder.name == name and folder.resolve() == folder,
        "Expected an installed specialist directory",
    )
    return read(folder, "SKILL.md", 256_000).decode("utf-8")


def configure(root, state):
    """Freeze scope during preflight. A different connection means a new run."""
    old = state["context"]
    check(
        not old.get("approved") and not state["attempts"] and state["phase"] == 0 and not state["recovery"],
        "Start a new run for a scope or connection change",
    )
    config = proposal(root, "scope.json")
    check(isinstance(config, dict) and set(config) <= SCOPE, "Unknown scope field")
    check(config.get("mode") in MODES, "Choose a diagnostic mode")
    match(config.get("target"), r"[a-zA-Z][\w.-]{1,95}")
    check(
        config["target"].lower() not in {"unknown", "none", "not-shown", "unavailable", "preconfigured"},
        "Provide a stable deployment alias, not a visible database set",
    )
    match(config.get("server"), r"mcp__[a-zA-Z0-9_.-]+__")
    match(config.get("connection"))
    check(all(type(config.get(key, False)) is bool for key in FLAGS), "Permissions must be boolean")
    dbs = strings(config, "databases", r"[\w-]{1,63}")
    ns = strings(config, "collections", r"[\w-]+\.[\w.-]+")
    check(dbs and all(name.partition(".")[0] in dbs for name in ns), "Confirm all databases")
    strings(config, "members", MEMBER)
    strings(config, "signals")
    skills = strings(config, "skills", r"mongodb(?:-[a-z-]+)?")
    sources = config.get("skill_sources", {})
    check(isinstance(sources, dict) and set(sources) <= set(skills), "Unknown specialist")
    for name, source in sources.items():
        check(
            isinstance(source, dict)
            and set(source) == {"directory", "sha256"}
            and isinstance(source["directory"], str)
            and source["directory"].isprintable(),
            "Invalid specialist location",
        )
        match(source["sha256"], r"[a-f0-9]{64}")
    strings(config, "reviewed_siblings", RUN)
    list(local_roots(root, strings(config, "app_roots")))
    if config.get("atlas"):
        for key in ("project", "cluster", "tier"):
            match(config.get(key))
    if "bundle_digest" in config:
        match(config["bundle_digest"], r"[0-9a-f]{64}")
    if "predecessor" in config:
        match(config["predecessor"], RUN)
    installed = config.get("installed", {})
    check(isinstance(installed, dict) and len(installed) <= 16, "Invalid installed version map")
    for k, v in installed.items():
        match(k)
        match(v, r"[\w.<>=^~ +|-]{1,64}")
    shards = config.get("members_by_collection", {})
    check(isinstance(shards, dict), "Invalid shard inventory")
    for name in shards:
        check(name in ns and strings(shards, name, r"[\w.-]+"), "Confirm each shard")
    inv = capabilities.inventory(proposal(root, "inventory.json"))
    check(
        all("__" not in name or name.startswith(config["server"]) for name in inv["callables"].values()),
        "Inventory belongs to a different server",
    )
    # Never copy free-form descriptions or schema examples into the event stream.
    ctx = {
        "config": config,
        "inventory_digest": digest(inv),
        "scope": config["mode"],
        "constraints": [key + "=" + str(config.get(key, False)) for key in sorted(FLAGS)],
        "guard": old.get("guard", "instructed"),
        "approved": False,
        "challenge": secrets.token_hex(6),
    }
    return journal.append(root, "context", {"context": ctx}, expected_seq=state["seq"])


def inventory(root, ctx):
    current = capabilities.inventory(proposal(root, "inventory.json"))
    check(digest(current) == ctx.get("inventory_digest"), "Inventory changed. Recheck in a new run.")
    return current


def challenge(root, state, name):
    """Bind a proposed one-use probe to the exact argument bytes and decision."""
    ctx = state["context"]
    check(
        ctx.get("approved")
        and ctx["config"].get("allow_proposals") is True
        and not state["recovery"]
        and state["target"]
        and state["phase"] >= 1,
        "Probe requests not enabled",
    )
    request = proposal(root, "request.json")
    check(set(request) == {"tool", "arguments", "decision", "cost"}, "Describe the probe and its cost")
    check(request["tool"] in ("explain", "find", "aggregate"), "Not an eligible probe")
    text(request["decision"])
    text(request["cost"])
    check("://" not in canonical(request), "No credentials or URLs")
    fp = journal.fingerprint(request["tool"], request["arguments"])
    change = dict(
        ctx,
        challenge=secrets.token_hex(6),
        grant=None,
        pending={
            "fingerprint": fp,
            "id": match(name),
            "generation": state["generation"],
            "expires": int(time.time()) + 300,
            "digest": digest(request),
        },
    )
    return journal.append(root, "context", {"context": change}, expected_seq=state["seq"])


def authorize(root, state):
    """Terminal only; never infer operator identity from an automated chat turn."""
    check(sys.stdin.isatty() and sys.stdout.isatty(), "Operator terminal required")
    ctx = state["context"]
    refresh = state["recovery"] == "identity" and not ctx.get("config", {}).get("members")
    check(
        not state["closed"] and (refresh or not state["recovery"] and ctx.get("challenge")),
        "No current approval request",
    )
    inv = inventory(root, ctx)
    config = ctx["config"]
    pending = None if refresh else ctx.get("pending")
    print("Review the target, scope, roles, capabilities and any sensitive reads:")
    print(canonical(config), canonical(inv["tools"]), ctx["inventory_digest"])
    if pending:
        check(
            ctx.get("guard") == "observed"
            and pending["generation"] == state["generation"]
            and pending["expires"] > time.time(),
            "Probe challenge expired or unavailable",
        )
        request = proposal(root, "request.json")
        check(digest(request) == pending["digest"], "Proposal changed")
        print(canonical(request))
    elif not refresh:
        check(not ctx.get("approved"), "Already approved")
    nonce = secrets.token_hex(6) if refresh else ctx["challenge"]
    reply = f"confirm read-only {config['target']} {nonce}"
    print("Only proceed after independently confirming a read-only channel and the deployment alias.")
    check(input(f"Type {reply} to confirm: ") == reply, "Approval declined")
    for name, source in config.get("skill_sources", {}).items():
        body = specialist_text(source["directory"], name)
        check(hashlib.sha256(body.encode()).hexdigest() == source["sha256"], "Specialist digest changed")
    change = dict(
        ctx,
        approved=True,
        challenge=None,
        grant=pending,
        pending=None,
        approved_epoch=state["generation"],
        provenance="operator-terminal",
    )
    if pending:
        check(pending["expires"] > time.time(), "Expired approval")
        limits = {"probe": state["budgets"]["spent"]["probe"] + 1}
        return journal.append(
            root, "budget", {"context": change, "limits": limits}, source="host", expected_seq=state["seq"]
        )
    return journal.append(root, "context", {"context": change}, source="host", expected_seq=state["seq"])


def route(ctx):
    scope = ctx["config"]
    return diagnostics.plan(scope["mode"], scope.get("signals", []), scope.get("skills", []))
