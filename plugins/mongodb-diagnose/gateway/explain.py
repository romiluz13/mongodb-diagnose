"""Explain ordinary queries. Refuse anything that writes, runs code or leaves the database."""
import json

from basics import check, keys, label, number

# Every read-only stage a normal application uses. Not listed means refused, with this list in the message.
STAGES = {"$addFields", "$bucket", "$bucketAuto", "$count", "$densify", "$documents", "$facet", "$fill", "$geoNear", "$graphLookup",
          "$group", "$limit", "$lookup", "$match", "$project", "$redact", "$replaceRoot", "$replaceWith", "$sample", "$search",
          "$searchMeta", "$set", "$setWindowFields", "$skip", "$sort", "$sortByCount", "$unionWith", "$unset", "$unwind",
          "$vectorSearch", "$rankFusion", "$scoreFusion"}
FORBIDDEN = {"$out", "$merge", "$where", "$function", "$accumulator", "$currentOp", "$listSessions", "$changeStream"}
FROM = {"$lookup", "$graphLookup", "$unionWith"}


def _walk(value, depth=0):
    check(depth <= 40, "The query is nested too deeply.")
    if isinstance(value, dict):
        for key, item in value.items():
            check(key not in FORBIDDEN, f"{key} is not a read that Diagnose allows.")
            yield key, item
            yield from _walk(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item, depth + 1)


def _pipeline(stages):
    check(isinstance(stages, list) and 1 <= len(stages) <= 50, "A pipeline is a list of 1 to 50 stages.")
    for stage in stages:
        check(isinstance(stage, dict) and len(stage) == 1, "Each pipeline stage is an object with one key.")
        name, value = next(iter(stage.items()))
        check(name in STAGES, f"{name[:40]} is not a read that Diagnose allows. Allowed stages: " + ", ".join(sorted(STAGES)) + ".")
        source = value.get("from", value.get("coll", "")) if isinstance(value, dict) else value if name == "$unionWith" else ""
        if name in FROM:
            check(isinstance(source, str) and not source.startswith("system."), f"{name} must name an application collection.")
            if isinstance(value, dict) and "pipeline" in value:
                _pipeline(value["pipeline"])
        if name == "$facet":
            check(isinstance(value, dict), "$facet takes named pipelines.")
            for branch in value.values():
                _pipeline(branch)


def method(arguments):
    """The official server's explain takes only filter, projection, sort and limit for a find.
    A find with skip, hint or collation is explained as the aggregation MongoDB would plan the same way."""
    pipeline, query = arguments.get("pipeline"), arguments.get("filter")
    check((pipeline is None) != (query is None), "Give either a filter (for a find) or a pipeline (for an aggregation).")
    check(len(json.dumps(arguments)) <= 65536, "The query is larger than 64 KB.")
    list(_walk(arguments))
    if pipeline is not None:
        check(not {"sort", "projection", "limit", "skip"} & arguments.keys(), "Put sort, projection, limit and skip inside the pipeline.")
        _pipeline(pipeline)
        return {"name": "aggregate", "arguments": {"pipeline": pipeline}}
    check(isinstance(query, dict), "A filter is an object.")
    for key in ("sort", "projection"):
        check(isinstance(arguments.get(key, {}), dict), f"{key} is an object.")
    for key in ("limit", "skip"):
        value = arguments.get(key, 0)
        check(type(value) is int and 0 <= value <= 1_000_000, f"{key} is a whole number.")
    if arguments.get("skip"):
        stages = [{"$match": query}]
        stages += [{"$sort": arguments["sort"]}] if arguments.get("sort") else []
        stages += [{"$skip": arguments["skip"]}]
        stages += [{"$limit": arguments["limit"]}] if arguments.get("limit") else []
        stages += [{"$project": arguments["projection"]}] if arguments.get("projection") else []
        return {"name": "aggregate", "arguments": {"pipeline": stages}}
    options = {k: arguments[k] for k in ("projection", "sort", "limit") if arguments.get(k)}
    return {"name": "find", "arguments": {"filter": query, "limit": 0, **options}}


CHILDREN = ("queryPlan", "inputStage", "outerStage", "innerStage", "thenStage", "elseStage", "winningPlan", "queryPlanner", "$cursor")


def stages(plan):
    """Every stage of the chosen plan from the top down, through $cursor, shards and sorts. Rejected plans are not walked."""
    found = []

    def visit(node):
        if isinstance(node, list):
            for item in node:
                visit(item)
        elif isinstance(node, dict):
            if isinstance(node.get("stage"), str):
                found.append(node)
            pipeline = node.get("stages")
            for part in pipeline if isinstance(pipeline, list) else []:
                if isinstance(part, dict):
                    name = next((k for k in part if k.startswith("$")), None)
                    if name and name != "$cursor":
                        found.append({"stage": name})
                    visit(part.get("$cursor"))
            for key in CHILDREN:
                visit(node.get(key))
            for key in ("inputStages", "shards"):
                value = node.get(key)
                visit(list(value.values()) if isinstance(value, dict) else value)

    visit(plan)
    return found


def totals(plan):
    """Sum the execution counters wherever this server version puts them."""
    rows = []

    def visit(node):
        if isinstance(node, dict):
            stats = node.get("executionStats")
            if isinstance(stats, dict) and number(stats.get("totalDocsExamined")) is not None:
                rows.append(stats)
                return
            for key in ("stages", "shards", "$cursor"):
                visit(node.get(key))
            if isinstance(node.get("shards"), dict):
                for value in node["shards"].values():
                    visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(plan)
    if not rows:
        return None
    return {k: (max if k == "executionTimeMillis" else sum)(number(r.get(k)) or 0 for r in rows)
            for k in ("totalDocsExamined", "totalKeysExamined", "nReturned", "executionTimeMillis")}


def run(deployment, database, collection, arguments, execute):
    form = method(arguments)
    data, why, attempt = deployment._call(
        "explain", {"database": database, "collection": collection, "method": [form],
                    "verbosity": "executionStats" if execute else "queryPlanner"},
        cost="run" if execute else "explain", seconds=20)
    check(data is not None, f"MongoDB did not explain the query: {why}.")
    plan = data.get("explainResult") or {}
    found = stages(plan)
    names = [s["stage"] for s in found]
    used = [{"name": label(s.get("indexName", "")), "keys": keys(s.get("keyPattern")), "multikey": s.get("isMultiKey") is True}
            for s in found if s["stage"] in ("IXSCAN", "COUNT_SCAN", "DISTINCT_SCAN", "EXPRESS_IXSCAN", "TEXT_MATCH", "GEO_NEAR_2DSPHERE")]
    on = f"{database}.{label(collection)}"
    member = deployment.alias(_host(plan) or deployment.host)
    source = f"{attempt} explain"

    def row(metric, value, unit):
        return {"metric": metric, "value": value, "unit": unit, "on": on, "member": member, "window": "one plan", "source": source}

    rows = [row("chosen plan", " < ".join(names) or "not shown", "plan")]
    if used:
        rows.append(row("indexes used", ", ".join(dict.fromkeys(u["name"] for u in used)), "index"))
    counts = totals(plan) if execute else None
    if counts:
        rows += [row("documents examined", counts["totalDocsExamined"], "documents"), row("index keys examined", counts["totalKeysExamined"], "keys"),
                 row("documents returned", counts["nReturned"], "documents"), row("run time", counts["executionTimeMillis"], "ms")]
    facts = deployment.case.record(rows)
    result = {"plan": names, "indexes": used, "evidence": [f["id"] for f in facts], "reads_whole_collection": "COLLSCAN" in names,
              "sorts_in_memory": "SORT" in names or "$sort" in names,
              "read_this": "The planner chose this plan for these values. It is not a measurement of time." if not execute else
              "One run on one member, possibly with a warm cache."}
    if counts:
        for key, fact in zip(("documents_examined", "keys_examined", "documents_returned", "run_time"), facts[-4:]):
            result[key] = {"value": fact["value"], "unit": fact["unit"], "fact": fact["id"]}
    return result


def _host(plan):
    if isinstance(plan, dict):
        info = plan.get("serverInfo")
        if isinstance(info, dict) and isinstance(info.get("host"), str):
            return f"{info['host']}:{info.get('port', 27017)}"
    return None
