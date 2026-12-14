"""Offline replay of the 27 advertised MCP shapes; no tool or network calls.

The 15 observations retain the listed input fields and constraints (omitting
descriptive text and unsupported vector options). Excluded tools need only
their real names: neither their schemas nor their annotations grant authority.
"""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts"
STRING = {"type": "string"}
OBJECT = {"type": "object", "properties": {}, "additionalProperties": True}
BYTES = {"responseBytesLimit": {"type": "number", "default": 1048576}}
SORT = {
    "type": "object", "propertyNames": STRING,
    "additionalProperties": {"anyOf": [
        {"type": "number", "const": 1}, {"type": "number", "const": -1},
        *[{"type": "string", "const": d} for d in ("asc", "desc", "ascending", "descending")],
        {"type": "object", "properties": {"$meta": STRING}, "required": ["$meta"]},
    ]},
}
FIND = {"filter": OBJECT, "projection": OBJECT, "sort": SORT, "limit": {"type": "number", "default": 10}}
PIPELINE = {"type": "array", "items": {"anyOf": [
    {"type": "object", "properties": {"$vectorSearch": OBJECT}, "required": ["$vectorSearch"]}, OBJECT,
]}}
CONNECTION = {"connectionId": "preconfigured"}
DB = {**CONNECTION, "database": "shop"}
COLLECTION = {**DB, "collection": "orders"}
EXCLUDED = ("create-collection", "create-index", "delete-many", "drop-collection", "drop-database",
            "drop-index", "export", "insert-many", "rename-collection", "update-many")


def tool(name, required=(), **extra):
    props = {key: STRING for key in required} | extra
    schema = {"type": "object", "properties": props, "additionalProperties": False,
              "$schema": "https://json-schema.org/draft/2020-12/schema"}
    if required:
        schema["required"] = list(required)
    return {"name": name, "inputSchema": schema}


def method(name, props):
    options = {"type": "object", "properties": props}
    if name == "aggregate":
        options["required"] = ["pipeline"]
    return {"type": "object", "properties": {"name": {"type": "string", "const": name}, "arguments": options},
            "required": ["name", "arguments"]}


def listed():
    return deepcopy([
        tool("list-databases", CONNECTION),
        tool("list-collections", DB),
        tool("db-stats", DB),
        tool("collection-indexes", COLLECTION),
        tool("collection-storage-size", COLLECTION),
        tool("list-connections"),
        tool("list-knowledge-sources"),
        tool("search-knowledge", ["query"], limit={"type": "number", "minimum": 1, "maximum": 100, "default": 5},
             dataSources={"type": "array", "items": {"type": "object", "required": ["name"],
                          "properties": {"name": STRING, "versionLabel": STRING}}}),
        tool("aggregate-db", [*DB, "pipeline"], pipeline={"type": "array", "minItems": 1, "items": OBJECT}, **BYTES),
        tool("aggregate", [*COLLECTION, "pipeline"], pipeline=PIPELINE, **BYTES),
        tool("collection-schema", COLLECTION, sampleSize={"type": "number", "default": 50},
             schemaSource={"type": "string", "default": "auto", "enum": ["auto", "validator", "sample"]}, **BYTES),
        tool("count", COLLECTION, query=OBJECT),
        tool("find", COLLECTION, **FIND, **BYTES),
        tool("explain", [*COLLECTION, "method"], method={"type": "array", "items": {"oneOf": [
             method("aggregate", {"pipeline": PIPELINE}), method("find", FIND), method("count", {"query": OBJECT})
        ]}}, verbosity={"type": "string", "default": "queryPlanner", "enum": [
            "queryPlanner", "queryPlannerExtended", "executionStats", "allPlansExecution"]}),
        tool("mongodb-logs", CONNECTION, type={"type": "string", "default": "global",
             "enum": ["global", "startupWarnings"]},
             limit={"type": "integer", "minimum": 1, "maximum": 1024, "default": 50}),
        tool("connect", ["connectionString"], connectionName=STRING),
        tool("disconnect", CONNECTION),
        *[tool(name, COLLECTION) for name in EXCLUDED],
    ])


IDENTITY = {**CONNECTION, "database": "admin", "pipeline": [
    {"$currentOp": {"allUsers": False, "idleConnections": False}},
    {"$limit": 1}, {"$project": {"_id": 0, "host": 1, "roles": "$$USER_ROLES"}},
]}


class ListedContracts(unittest.TestCase):
    def test_atlas_alert_pagination_and_explicit_advisor_selection(self):
        project="abc123456789abcdef123456"
        pages=[{"tools":[tool("atlas-list-alerts",["projectId"],
                        status={"type":"string","default":"OPEN","enum":["OPEN","TRACKING","CLOSED"]},
                        limit={"type":"integer","default":10,"maximum":500},
                        pageNum={"type":"integer","default":1},includeCount={"type":"boolean","default":False}),
                       tool("atlas-get-performance-advisor",["projectId","clusterName"],
                        operations={"type":"array","items":{"type":"string"},"default":["slowQueryLogs"]},
                        since={"type":"string","format":"date-time","pattern":"^(.*)$"},
                        namespaces={"type":"array","items":{"type":"string"}})]}]
        ctx={**self.api.inventory(pages),"atlas":True,"project":project,"tier":"M10",
             "cluster":"shop-cluster","preflight":True,"collections":["shop.orders"]}
        self.assertEqual(ctx["changed"],[])
        alerts={"projectId":project,"status":"TRACKING","pageNum":2,"limit":20,"includeCount":True}
        self.assertEqual(self.policy.decide("atlas-list-alerts",alerts,ctx),"catalogue")
        tool_name="atlas-get-performance-advisor"
        base={"projectId":project,"clusterName":"shop-cluster"}
        self.assertEqual(self.policy.decide(tool_name,{**base,"operations":["schemaSuggestions"]},ctx),"catalogue")
        for args in (base,{**base,"operations":["slowQueryLogs"]}):
            with self.assertRaises(ValueError):
                self.policy.decide(tool_name,args,ctx)
        for namespaces in ([],["other.private"]):
            with self.assertRaises(ValueError):
                self.policy.decide(tool_name,{**base,"operations":["slowQueryLogs"],"namespaces":namespaces},
                                   {**ctx,"query_text":True})

    @classmethod
    def setUpClass(cls):
        with patch.object(sys, "dont_write_bytecode", True), patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
            import capabilities
            import policy
            cls.api, cls.policy = capabilities, policy

    def setUp(self):
        tools = listed()
        self.pages = [{"tools": tools[:9], "nextCursor": "second"}, {"tools": tools[9:]}]
        self.context = {
            **self.api.inventory(self.pages), "preflight": True, "databases": ["shop"],
            "collections": ["shop.orders"], "connection": "preconfigured", "query_text": True,
            "probe": True, "counts": True, "documents": True,
            "stats": {"shop.orders": [{"count": 10000, "shard": "local", "plain": True, "size": 512000}]},
        }

    def test_all_advertised_observations(self):
        self.assertEqual(self.context["changed"], [])
        find = {"filter": {"status": "open"}, "sort": {"created": -1}, "limit": 2,
                "projection": {"_id": 0, "created": 1}}
        stats = [{"$collStats": {"storageStats": {}, "latencyStats": {}, "queryExecStats": {}}},
                 {"$project": self.policy.STATS_PROJECT}]
        cases = {
            "list-databases": (CONNECTION, "identity"),
            "list-collections": (DB, "catalogue"),
            "db-stats": (DB, "catalogue"),
            "collection-indexes": (COLLECTION, "catalogue"),
            "collection-storage-size": (COLLECTION, "catalogue"),
            "list-connections": ({}, "identity"),
            "list-knowledge-sources": ({}, "research"),
            "search-knowledge": ({"query": "MongoDB compound indexes"}, "research"),
            "aggregate-db": (IDENTITY, "identity"),
            "aggregate": ({**COLLECTION, "pipeline": stats, "responseBytesLimit": 65536}, "catalogue"),
            "collection-schema": ({**COLLECTION, "schemaSource": "sample", "sampleSize": 10}, "sample"),
            "count": ({**COLLECTION, "query": {"total": {"$exists": True}}}, "count"),
            "find": ({**COLLECTION, **find}, "probe"),
            "explain": ({**COLLECTION, "method": [{"name": "find", "arguments": find}]}, "explain"),
            "mongodb-logs": ({**CONNECTION, "type": "global", "limit": 1024}, "global-log"),
        }
        self.assertEqual(set(self.context["tools"]), set(cases) | set(EXCLUDED) | {"connect", "disconnect"})
        for name, (args, cost) in cases.items():
            with self.subTest(tool=name):
                self.assertEqual(self.policy.decide(name, args, self.context), cost)
                with self.assertRaises(ValueError):
                    self.policy.decide(name, {**args, "futureOption": True}, self.context)
        for name in (*EXCLUDED, "connect", "disconnect"):
            with self.subTest(tool=name), self.assertRaises(ValueError):
                self.policy.decide(name, CONNECTION if name == "disconnect" else COLLECTION, self.context)

    def test_gate_is_narrower_than_the_advertised_schema(self):
        ctx = dict(self.context, preflight=False)
        self.assertEqual(self.policy.decide("aggregate-db", IDENTITY, ctx), "identity")
        for change in [{"responseBytesLimit": 4096}, {"database": "shop"}, {"connectionId": "another"},
                       {"pipeline": [{"$listLocalSessions": {}}]}, {"pipeline": [{"$changeStream": {}}]}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.policy.decide("aggregate-db", {**IDENTITY, **change}, ctx)
        for key in IDENTITY:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.policy.decide("aggregate-db", {k: v for k, v in IDENTITY.items() if k != key}, ctx)
        for name, args in [("mongodb-logs", CONNECTION), ("collection-schema", COLLECTION),
                           ("aggregate", dict(COLLECTION, pipeline=[{"$vectorSearch": {}}]))]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.policy.decide(name, args, self.context)

    def test_schema_drift_is_held_before_dispatch(self):
        for tool in self.pages[0]["tools"]:
            tool["inputSchema"]["properties"]["extra"] = {"type": "boolean", "default": True}
        changed = self.api.inventory(self.pages)
        self.assertIn("aggregate-db", changed["changed"])
        with self.assertRaises(ValueError):
            self.policy.decide("aggregate-db", IDENTITY, {**self.context, **changed})
        self.context["schemas"]["aggregate-db"]["properties"]["database"]["description"] = "different"
        with self.assertRaises(ValueError):
            self.policy.decide("aggregate-db", IDENTITY, self.context)

    def test_changed_defaults_and_new_explain_methods_are_held(self):
        schemas = {row["name"]: row["inputSchema"] for row in listed()}
        schemas["explain"]["properties"]["method"]["items"]["oneOf"].append(method("future", {}))
        schemas["aggregate-db"]["required"].append("responseBytesLimit")
        schemas["mongodb-logs"]["properties"]["limit"]["default"] = 1000000
        schemas["find"]["properties"]["filter"] = {**OBJECT, "default": {"newField": "value"}}
        schemas["collection-schema"]["properties"]["schemaSource"]["enum"].append("other")
        schemas["db-stats"]["properties"]["database"] = {"type": "array"}
        schemas["count"]["properties"]["query"] = STRING
        schemas["aggregate"]["properties"]["pipeline"]["items"] = {"type": "string"}
        rows = [{"name": name, "inputSchema": value} for name, value in schemas.items()]
        changed = self.api.inventory([{"tools": rows}])
        self.assertEqual(set(changed["changed"]), {"explain", "aggregate-db", "mongodb-logs", "find",
                                                   "collection-schema", "db-stats", "count", "aggregate"})

    def test_only_canonical_stats_projection_preserves_eligibility(self):
        base = {"$collStats": {"storageStats": {}}}
        for pipeline in [[base], [base, {"$project": self.policy.STATS_PROJECT}]]:
            args = {**COLLECTION, "pipeline": pipeline}
            self.assertEqual(self.policy.decide("aggregate", args, self.context), "catalogue")
        for key in ["ns", "count", "size", "timeseries", "host", "shard"]:
            project = {k: v for k, v in self.policy.STATS_PROJECT.items() if k != key}
            args = {**COLLECTION, "pipeline": [base, {"$project": project}]}
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.policy.decide("aggregate", args, self.context)
