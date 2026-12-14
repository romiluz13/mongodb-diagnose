"""Pure admission policy. Authority and one-use grant consumption belong to the host."""

import json

from capabilities import POLICY, TOOLS, validate
from contracts import check, fields, match, sequence, utc


ID = r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}"
FIELD = r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*"
TYPES = frozenset("double string object array binData objectId bool date null regex int timestamp long decimal number".split())
IDENTITY = [
    [{"$currentOp": {"allUsers": False, "idleConnections": False}}, {"$limit": 1},
     {"$project": {"_id": 0, "host": 1, **extra}}]
    for extra in ({"roles": "$$USER_ROLES"}, {})
]
FRESHNESS = [
    {"$currentOp": {"allUsers": False, "idleConnections": True}},
    {"$match": {"appName": {"$regex": "^MongoDB MCP Server"}}},
    {"$group": {"_id": "$appName", "connections": {"$sum": 1}}},
]
CLIENTS = [
    {"$currentOp": {"allUsers": True, "idleConnections": True}},
    {"$match": {"clientMetadata": {"$exists": True}}},
    {"$group": {"_id": {"driver": "$clientMetadata.driver.name", "version": "$clientMetadata.driver.version",
                        "app": "$appName"}, "connections": {"$sum": 1}}},
    {"$sort": {"connections": -1}}, {"$limit": 50},
]
STATS_PROJECT = POLICY["statsProject"]
SMALL_COLLECTIONS = {
    "local.system.replset": {"version", "members", "settings", "protocolVersion"},
    "config.shards": {"host", "state", "tags"},
    "config.settings": {"value", "stopped", "mode", "activeWindow"},
    "admin.system.users": {"db", "roles"},
    "admin.system.version": {"version", "targetVersion", "previousVersion"},
}
PROFILE = {"ts", "op", "ns", "millis", "planSummary", "keysExamined", "docsExamined", "nreturned"}


def _exact(actual, expected):
    # Python compares True equal to 1; identity, limits and projections must not.
    return json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)


def _bounded(value, maximum, minimum=1):
    check(type(value) is int and minimum <= value <= maximum, "Missing or invalid response or work bound")


def _approved(context, permission):
    if permission in ("probe", "counts"):
        check(context.get("no_probes", False) is False, "No probes or counts permitted")
    check(context.get(permission) is True, f"Missing verified {permission} permission")


def _projection(project, allowed=None):
    check(isinstance(project, dict) and 1 <= len(project) <= 32, "Require a bounded inclusion projection")
    for field, value in project.items():
        match(field, FIELD)
        if field == "_id" and _exact(value, 0):
            continue
        check(_exact(value, 1) and (allowed is None or field in allowed), "Unreviewed projected field")
    check(any(project.values()), "Projection must not return all other fields")
    if allowed is not None:
        check(project.get("_id") == 0, "Exclude the identifier explicitly")


def _predicate(query, *, types_only=False):
    check(isinstance(query, dict) and len(query) <= 32 and (query or not types_only), "Require a scoped predicate")
    for key, value in query.items():
        match(key, FIELD)
        if isinstance(value, dict):
            if value.keys() == {"$exists"} and type(value["$exists"]) is bool:
                continue
            if value.keys() == {"$type"} and value["$type"] in TYPES:
                continue
            check(value and value.keys() <= {"$eq", "$gte", "$gt", "$lt", "$lte", "$ne"},
                  "Unreviewed predicate operator")
            values = value.values()
        else:
            values = [value]
        check(not types_only and all(type(x) in (str, int, float, bool, type(None)) for x in values),
              "Only presence or type tests allowed here")


def _sort(sort):
    check(isinstance(sort, dict) and len(sort) <= 16, "Invalid sort")
    for field, direction in sort.items():
        match(field, FIELD)
        check(type(direction) is int and direction in (-1, 1), "Unreviewed sort direction")


def _population(context, target, sample=None):
    """Require a complete, per-shard plain-collection snapshot from the trusted caller."""
    rows = sequence(context.get("stats", {}).get(target), minimum=1)
    shards, count, size = set(), 0, 0
    for row in rows:
        shard = match(row["shard"], ID)
        check(row["plain"] is True and shard not in shards, "Unknown collection type or duplicate shard")
        shards.add(shard)
        _bounded(row["count"], 2**63 - 1)
        _bounded(row["size"], 2**63 - 1)
        if sample is not None:
            # Reserve 10% for approximate counts and reject both equality boundaries.
            lower = row["count"] * 9 // 10
            check(lower > 100 and sample * 20 < lower, "Insufficient sample margin on a shard")
        count += row["count"]
        size += row["size"]
    expected = context.get("members_by_collection", {}).get(target)
    if expected is not None:
        check(len(sequence(expected)) == len(shards) and set(expected) == shards, "Missing or unexpected shard")
    if sample is None:
        check(count <= 100_000 and size < 32 * 1024 * 1024, "Count scan exceeds policy")


def _sample(n, context, target):
    _bounded(n, 200)
    _population(context, target, n)
    return "sample"


def _sample_pipeline(pipeline, context, target):
    first = fields(pipeline[0], "$sample")
    n = fields(first["$sample"], "size")["size"]
    group = fields(pipeline[1], "$group")["$group"]
    if len(pipeline) == 3 and _exact(pipeline[2], {"$count": "distinct"}):
        match(fields(group, "_id")["_id"], r"\$" + FIELD)
    else:
        size = {"$bsonSize": "$$ROOT"}
        expected = {"_id": None, "n": {"$sum": 1}, "avgBytes": {"$avg": size}, "maxBytes": {"$max": size}}
        if "maxItems" in group:
            field = match(group["maxItems"]["$max"]["$cond"][0]["$isArray"], r"\$" + FIELD)
            expected["maxItems"] = {"$max": {"$cond": [{"$isArray": field}, {"$size": field}, 0]}}
        check(len(pipeline) == 2 and _exact(group, expected), "Only sample summary statistics may return")
    return _sample(n, context, target)


def _aggregate(pipeline, context, target):
    first = sequence(pipeline, minimum=1, maximum=3)[0]
    if "$sample" in first:
        return _sample_pipeline(pipeline, context, target)
    if _exact(pipeline, [{"$group": {"_id": None, "maxBytes": {"$max": {"$bsonSize": "$$ROOT"}}}}]):
        _approved(context, "probe")
        return "probe"
    if target == "local.oplog.rs" and _exact(pipeline, [{"$limit": 1}, {"$project": {"_id": 0, "ts": 1, "wall": 1}}]):
        return "catalogue"
    if "$collStats" in first:
        options = fields(first, "$collStats")["$collStats"]
        fields(options, "", "storageStats latencyStats queryExecStats count")
        check(all(value == {} for value in options.values()), "Unreviewed collection statistics option")
        if len(pipeline) > 1:
            projection = fields(pipeline[1], "$project")["$project"]
            check(len(pipeline) == 2 and _exact(projection, STATS_PROJECT), "Use the exact host and shard projection")
        return "catalogue"
    if any(_exact(pipeline, [{stage: {}}]) for stage in ("$indexStats", "$listCatalog", "$listSearchIndexes")):
        return "catalogue"
    if _exact(first, {"$planCacheStats": {}}):
        _approved(context, "query_text")
        check(len(pipeline) == 3, "A bounded plan cache projection is required")
        _projection(fields(pipeline[1], "$project")["$project"],
                    {"planCacheKey", "queryHash", "planCacheShapeHash", "isActive", "works", "timeOfCreation"})
        _bounded(fields(pipeline[2], "$limit")["$limit"], 100)
        return "catalogue"
    raise ValueError("Unreviewed pipeline; hand off to the operator")


def _admin(pipeline, context):
    if _exact(pipeline, FRESHNESS) or _exact(pipeline, CLIENTS):
        return "catalogue"
    _approved(context, "query_text")
    check(len(pipeline) == 3, "Require a projected and bounded telemetry read")
    if _exact(pipeline[0], {"$currentOp": {"allUsers": True, "idleConnections": False}}):
        allowed = {"host", "op", "ns", "secs_running", "planSummary", "waitingForLock"}
    elif _exact(pipeline[0], {"$queryStats": {}}):
        allowed = {"queryShapeHash", "keyHash", "metrics.execCount", "metrics.totalExecMicros",
                   "asOf", "metrics.firstSeenTimestamp", "metrics.latestSeenTimestamp"}
    elif _exact(pipeline[0], {"$listLocalSessions": {}}):
        allowed = {"lastUse"}
    else:
        raise ValueError("Unreviewed admin pipeline")
    _projection(fields(pipeline[1], "$project")["$project"], allowed)
    _bounded(fields(pipeline[2], "$limit")["$limit"], 100)
    return "catalogue"


def _find(args, context, target):
    _bounded(args["limit"], 100)
    _sort(args.get("sort", {}))
    query, project = args.get("filter", {}), args["projection"]
    if args["collection"] == "system.profile":
        _approved(context, "query_text")
        _projection(project, PROFILE)
        check(query == {} and _exact(args.get("sort"), {"ts": -1}), "Invalid profiler read")
        return "catalogue"
    if target in SMALL_COLLECTIONS:
        _projection(project, SMALL_COLLECTIONS[target])
        expected = {"_id": "featureCompatibilityVersion"} if target == "admin.system.version" else {}
        check(query == expected and "sort" not in args, "Invalid small collection read")
        return "catalogue"
    _approved(context, "probe")
    _approved(context, "documents")
    _projection(project)
    _predicate(query)
    return "probe"


def _explain(args, context):
    method = fields(sequence(args["method"], minimum=1, maximum=1)[0], "name arguments")
    options = method["arguments"]
    verbosity = args.get("verbosity", "queryPlanner")
    check(verbosity in ("queryPlanner", "executionStats", "allPlansExecution"), "Unreviewed explain verbosity")
    executing = verbosity != "queryPlanner"
    if executing:
        _approved(context, "probe")
    if method["name"] == "find":
        fields(options, "", "filter projection sort limit")
        _predicate(options.get("filter", {}))
        _sort(options.get("sort", {}))
        if "projection" in options:
            _projection(options["projection"])
        _bounded(options.get("limit", 10), 100, int(executing))
    elif method["name"] == "aggregate":
        for stage in sequence(fields(options, "pipeline")["pipeline"], minimum=1, maximum=16):
            check(isinstance(stage, dict) and len(stage) == 1, "Require a single reviewed stage")
            key, value = next(iter(stage.items()))
            if key == "$match":
                _predicate(value)
            elif key == "$sort":
                _sort(value)
            elif key == "$limit":
                _bounded(value, 100)
            elif key == "$project":
                _projection(value)
            else:
                raise ValueError("Unsupported or cross-collection explain stage")
    elif method["name"] == "count":
        _predicate(fields(options, "query")["query"])
        if executing:
            _approved(context, "counts")
    else:
        raise ValueError("Unsupported explain method")
    return "probe" if executing else "explain"


def _atlas(tool, args, context):
    _approved(context, "atlas")
    project = match(context.get("project"), ID)
    tier = match(context.get("tier"), r"M[0-9]{1,3}|FLEX|Flex")
    check(args.get("projectId") == project, "Require a confirmed project-scoped read")
    if "clusterName" in args:
        check(args["clusterName"] == match(context.get("cluster"), ID), "Wrong Atlas cluster")
    if tool == "atlas-get-performance-advisor":
        check(tier.startswith("M") and int(tier[1:]) >= 10, "Advisor requires a confirmed M10+ tier")
        operations = sequence(args["operations"], minimum=1, maximum=4)
        check(len(set(operations)) == len(operations)
              and set(operations) <= {"suggestedIndexes", "dropIndexSuggestions", "schemaSuggestions", "slowQueryLogs"},
              "Explicit reviewed advisor operations required")
        if "slowQueryLogs" in operations:
            _approved(context, "query_text")
            if "namespaces" in context["schemas"][tool]["properties"]:
                selected = sequence(args.get("namespaces"), minimum=1, maximum=100)
                check(set(selected) <= set(context["collections"]), "Restrict slow logs to the approved scope")
            if "since" in args:
                utc(args["since"])
        else:
            check("since" not in args and "namespaces" not in args, "No log options without log access")
    if tool == "atlas-list-alerts":
        check(args["status"] in ("OPEN", "TRACKING", "CLOSED"), "Unreviewed alert status")
        _bounded(args.get("pageNum", 1), 1000)
        _bounded(args.get("itemsPerPage", 10), 100)
        _bounded(args.get("limit",10),100)
        check(not {"limit","itemsPerPage"} <= args.keys(),"Conflicting page sizes")
    return "catalogue"


def _deployment(tool, args, context, props):
    database = match(args.get("database"), r"[A-Za-z0-9_-]{1,63}")
    if tool == "aggregate-db":
        check(database == "admin", "Require the admin database")
        return _admin(args["pipeline"], context)
    check(database in sequence(context.get("databases")), "Database outside approved scope")
    if "collection" not in args:
        return "catalogue"
    collection = match(args["collection"], r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
    target = database + "." + collection
    check(target in sequence(context.get("collections")), "Collection outside approved scope")
    if collection.startswith("system.") or database in ("admin", "config", "local"):
        check((tool == "find" and (target in SMALL_COLLECTIONS or collection == "system.profile"))
              or (tool == "aggregate" and target == "local.oplog.rs"
                  and set(args["pipeline"][0]) in ({"$limit"}, {"$collStats"})),
              "No arbitrary reads of reserved namespaces")
    if tool == "find":
        return _find(args, context, target)
    if tool == "count":
        _approved(context, "counts")
        _predicate(args["query"], types_only=True)
        _population(context, target)
        return "count"
    if tool == "explain":
        return _explain(args, context)
    if tool == "collection-schema":
        if "schemaSource" in props:
            if args.get("schemaSource") == "validator" and "sampleSize" not in args:
                return "catalogue"
            check(args.get("schemaSource") == "sample", "Select sample or validator explicitly")
        else:
            version = context.get("installed", {}).get("mcp", "unknown")
            check(version in ("unknown", "2.1.2", "3.3.0"), "Version and schema source contract disagree")
        return _sample(args.get("sampleSize"), context, target)
    if tool == "aggregate":
        return _aggregate(args["pipeline"], context, target)
    return "catalogue"


def _decide(tool, args, context):
    check(isinstance(tool, str) and tool in TOOLS, "Unreviewed MongoDB capability")
    rule = TOOLS[tool]
    check(rule["action"] != "exclude", "Excluded by the diagnostic read-only boundary")
    check(isinstance(args, dict) and isinstance(context, dict), "Require structured input and context")
    check(len(json.dumps(args, allow_nan=False)) <= 65536, "Input exceeds diagnostic bounds")
    props = validate(tool, args, context)
    if "responseBytesLimit" in args:
        _bounded(args["responseBytesLimit"], 1048576)
    if "connectionId" in args:
        check(args["connectionId"] == match(context.get("connection"), ID), "Use the selected connection")
    if tool == "list-connections":
        return "identity"
    if tool == "list-databases":
        return "identity"
    if (tool == "aggregate-db" and args["database"] == "admin"
            and args.keys() == {"database", "pipeline", "connectionId"}
            and any(_exact(args["pipeline"], form) for form in IDENTITY)):
        return "identity"
    check(context.get("identity_only", False) is False, "Identity checks only")
    if tool == "list-knowledge-sources":
        return "research"
    if rule["action"] == "transition":
        _approved(context, "instructed")
        check(tool != "connect", "Use an operator-preconfigured connection")
    if tool == "search-knowledge":
        check(args["query"] in POLICY["topics"] and "dataSources" not in args, "Use only a listed generic topic")
        _bounded(args.get("limit", 5), 10)
        return "research"
    _approved(context, "preflight")
    if rule["plane"] == "atlas":
        return _atlas(tool, args, context)
    if rule["plane"] == "local":
        if tool == "atlas-local-connect-deployment":
            check(args["deploymentName"] == match(context.get("cluster"), ID), "Wrong local deployment")
        else:
            _approved(context, "local")
        return "catalogue"
    if tool == "disconnect":
        return "catalogue"
    if tool == "mongodb-logs":
        _bounded(args.get("limit", 50), 1024)
        if args["type"] == "startupWarnings":
            return "catalogue"
        check(args["type"] == "global", "Unreviewed log source")
        _approved(context, "query_text")
        return "global-log"
    return _deployment(tool, args, context, props)


def decide(tool: str, args: dict, context: dict) -> str:
    """Return a cost class or refuse, never disclosing invalid input in a refusal."""
    try:
        return _decide(tool, args, context)
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError):
        raise ValueError("Malformed tool arguments, live schema or admission context") from None
