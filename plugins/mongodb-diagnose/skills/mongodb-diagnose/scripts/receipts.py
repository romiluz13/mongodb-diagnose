"""Map supported structured MongoDB results to bounded, typed observations.

Unstructured results, unknown projections, partial batches and document values
cannot become trusted facts. Local aliases keep hosts out of the handoff.
"""

from datetime import datetime, timezone
import math
import re

from intake import MEMBER, canonical, digest
from contracts import UNITS


def number(value):
    if isinstance(value, dict) and len(value) == 1:
        tag, raw = next(iter(value.items()))
        if tag in ("$numberLong", "$numberInt") and isinstance(raw, str) and re.fullmatch(r"\d{1,19}", raw):
            value = int(raw)
    if type(value) in (int, float) and 0 <= value <= 1e100 and math.isfinite(value):
        return value
    return None


def member_alias(name):
    return "member-" + digest(name.lower())[:16] if name else "not-shown"


def identity(ctx, data, tool, state):
    scope = ctx["config"]
    if tool == "aggregate-db":
        rows = data.get("documents", [])
        if data.get("appliedLimits") or not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            return
        member = rows[0].get("host")
        if not isinstance(member, str) or not re.fullmatch(MEMBER, member):
            return
        if member.lower() not in {m.lower() for m in scope.get("members", [])}:
            ctx["mismatch"] = True
            return
    elif tool == "list-databases" and not scope.get("members"):
        dbs = data.get("databases")
        if not isinstance(dbs, list) or data.get("appliedLimits"):
            return
        names = [entry.get("name") if isinstance(entry, dict) else entry for entry in dbs]
        if not set(scope["databases"]) <= set(names):
            ctx["mismatch"] = True
            return
        member = ""
    else:
        return
    ctx["identity"] = {"member": member_alias(member), "generation": state["generation"]}


def _plain_stats(rows, args, scope):
    """Only an unfiltered statistics pipeline can establish eligibility."""
    ns = args["database"] + "." + args["collection"]
    if not rows or len(args["pipeline"]) != 1:
        return []
    by_shard = {}
    for raw in rows:
        stats = raw.get("storageStats", {})
        if raw.get("ns") != ns or not isinstance(stats, dict) or "timeseries" in stats:
            return []
        count, size = number(stats.get("count")), number(stats.get("size"))
        shard = raw.get("shard", "local")
        if (
            type(count) is not int
            or type(size) is not int
            or stats.get("scaleFactor", 1) != 1
            or not isinstance(shard, str)
            or not re.fullmatch(r"[\w.-]+", shard)
            or shard in by_shard
        ):
            return []
        by_shard[shard] = dict(count=count, size=size, plain=True, shard=shard)
    expected = scope.get("members_by_collection", {}).get(ns, ["local"])
    if set(by_shard) != set(expected) or (
        "shard" in rows[0] and ns not in scope.get("members_by_collection", {})
    ):
        return []
    return list(by_shard.values())


def capture(attempt, response, args, state, ctx):
    """Return facts only for recognized sources; update local identity and stats."""
    if not isinstance(response, dict) or response.get("isError"):
        return []
    data = response.get("structuredContent")
    if not isinstance(data, dict) or len(canonical(data)) > 2_000_000:
        raise ValueError("Unsupported or oversized result")
    tool = attempt["tool"]
    if attempt["cost"] == "identity":
        identity(ctx, data, tool, state)
        return []
    facts = []
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ns = args.get("database", "") + "." + args.get("collection", "")
    alias = "scope-" + digest(ns)[:12]

    def emit(field, value, unit, host=None):
        if len(facts) >= 128:
            return
        if not isinstance(host, str) or not re.fullmatch(MEMBER, host):
            host = ""
        facts.append(
            dict(
                id=f"O-{attempt['id']}-{len(facts) + 1}",
                attempt=attempt["id"],
                field=f"{alias}.{field}",
                value=value,
                unit=unit,
                member=member_alias(host),
                target=state["target"],
                time=now,
                window="snapshot",
                source=tool,
            )
        )

    def metrics(row, fields, prefix="", host=None):
        for key in fields:
            if (value := number(row.get(key))) is not None:
                emit(prefix + key, value, UNITS[key], host)

    if tool == "count":
        metrics(data, ["count"])
    elif tool == "collection-schema":
        if data.get("source") in ("merged", "sample", "validator"):
            emit("schemaSource", data["source"], "provenance")
            metrics(data, ["fieldsCount"])
    elif tool == "aggregate-db":
        rows=data.get("documents",[])
        for i,row in enumerate(rows[:100]):
            metrics(row,["connections"],f"client{i+1}.")
            stats=row.get("metrics",{})
            if (value:=number(stats.get("execCount"))) is not None:
                emit(f"shape{i+1}.ops",value,UNITS["ops"])
            if (elapsed:=number(stats.get("totalExecMicros",{}).get("sum"))) is not None:
                emit(f"shape{i+1}.latency",elapsed,UNITS["latency"])
    elif tool == "find" and args.get("collection")=="system.profile":
        for i,row in enumerate(data.get("documents",[])[:100]):
            metrics(row,["nreturned"],f"profile{i+1}.")
            if (value:=number(row.get("millis"))) is not None:
                emit(f"profile{i+1}.executionTimeMillis",value,"ms")
    elif tool == "db-stats":
        stats = data.get("stats", data)
        if isinstance(stats, dict) and stats.get("scaleFactor", 1) == 1:
            metrics(stats, ["collections", "objects", "indexes", "dataSize", "storageSize", "indexSize"])
    elif tool == "explain":
        plan = data.get("explainResult", {})
        host = plan.get("serverInfo", {}).get("host")
        stats = plan.get("executionStats", {})
        if attempt["cost"] == "probe" and stats.get("executionSuccess") is True:
            metrics(
                stats,
                ["totalDocsExamined", "totalKeysExamined", "executionTimeMillis", "nReturned"],
                host=host,
            )
        winner = plan.get("queryPlanner", {}).get("winningPlan", {})
        stage = winner.get("queryPlan", winner).get("stage")
        if stage in (
            "IXSCAN",
            "COLLSCAN",
            "FETCH",
            "IDHACK",
            "SORT",
            "LIMIT",
            "COUNT_SCAN",
            "PROJECTION_SIMPLE",
        ):
            emit("winningPlan.stage", stage, "planner stage", host)
    elif tool == "aggregate":
        pipeline = args["pipeline"]
        rows = data.get("documents", [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            return []
        if "$collStats" in pipeline[0]:
            ctx.setdefault("stats", {}).pop(ns, None)
            if data.get("appliedLimits") or number(data.get("count")) != len(rows):
                return []
            if eligible := _plain_stats(rows, args, ctx["config"]):
                ctx["stats"][ns] = eligible
            if len(pipeline) == 1:
                for i, row in enumerate(rows):
                    metrics(
                        row.get("storageStats", {}),
                        ["count", "size", "storageSize", "avgObjSize", "nindexes", "totalIndexSize"],
                        f"row{i + 1}.",
                        row.get("host"),
                    )
        elif "$indexStats" in pipeline[0] and len(pipeline) == 1:
            for row in rows:
                label = "index-" + digest(row.get("name"))[:12]
                metrics(row.get("accesses", {}), ["ops"], label + ".", row.get("host"))
        elif "$sample" in pipeline[0] and len(rows) == 1 and attempt["cost"] == "sample":
            metrics(rows[0], ["n", "avgBytes", "maxBytes", "maxItems"], "sample.")
    return facts
