"""Offline dispatch tests. The reviewed names are an independent regression fixture."""

import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "plugins/mongodb-diagnose/skills/mongodb-diagnose"
SCRIPTS = SKILL / "scripts"
OBSERVE = frozenset("""
    aggregate aggregate-db atlas-get-performance-advisor atlas-get-regions atlas-inspect-access-list
    atlas-inspect-cluster atlas-list-alerts atlas-list-clusters atlas-list-db-users atlas-list-orgs
    atlas-list-projects atlas-local-list-deployments atlas-streams-discover collection-indexes
    collection-schema collection-storage-size count db-stats explain find list-collections
    list-connections list-databases list-knowledge-sources mongodb-logs search-knowledge
""".split())
TRANSITIONS = frozenset("connect disconnect atlas-local-connect-deployment remote-atlas-connect".split())
EXCLUDED = frozenset("""
    insert-many update-many delete-many create-index drop-index create-collection drop-collection
    rename-collection drop-database atlas-local-create-deployment atlas-local-delete-deployment
    atlas-create-access-list atlas-create-cluster atlas-create-db-user atlas-create-free-cluster
    atlas-create-project atlas-load-sample-dataset atlas-pause-resume-cluster atlas-upgrade-cluster
    atlas-streams-build atlas-streams-manage atlas-streams-teardown export atlas-connect-cluster
""".split())


class CatalogueTests(unittest.TestCase):
    def test_reviewed_inventory(self):
        catalogue = json.loads((SCRIPTS / "tools-policy.json").read_text(encoding="utf-8"))["tools"]
        self.assertEqual(len(catalogue), 54)
        for action, names in [("observe", OBSERVE), ("transition", TRANSITIONS), ("exclude", EXCLUDED)]:
            with self.subTest(action=action):
                self.assertEqual({name for name, row in catalogue.items() if row["action"] == action}, names)

    def test_reference_is_generated(self):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(ROOT / "tools/generate_policy.py"), "--check"],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        reference = (SKILL / "references/tools.md").read_text(encoding="utf-8")
        for name in OBSERVE | TRANSITIONS | EXCLUDED:
            self.assertEqual(reference.count(f"| `{name}` |"), 1)


CONN = {"connectionId": "preconfigured"}
DB = {**CONN, "database": "shop"}
NS = {**DB, "collection": "orders"}
ATLAS = {"projectId": "af1234567890123456789012"}
CLUSTER = {**ATLAS, "clusterName": "orders"}
SMALL = {"plain": True, "size": 2048, "count": 5100, "shard": "s1"}
SAMPLE = {"$sample": {"size": 12}}
SIZE = {"$group": {"_id": None, "n": {"$sum": 1}, "avgBytes": {"$avg": {"$bsonSize": "$$ROOT"}},
                   "maxBytes": {"$max": {"$bsonSize": "$$ROOT"}}}}
IDENTITY = [{"$currentOp": {"allUsers": False, "idleConnections": False}},
            {"$limit": 1}, {"$project": {"_id": 0, "host": 1}}]
SCHEMA = {**NS, "sampleSize": 12, "schemaSource": "sample"}
FIND = {**NS, "filter": {"status": "open"}, "projection": {"status": 1, "_id": 0}, "limit": 3}
PLAN = {**NS, "method": [{"name": "find", "arguments": {"filter": {"status": "open"}}}]}
COUNT = {**NS, "query": {"total": {"$type": "string"}}}


def schema(args):
    """Closed synthetic input schema, never an assertion about a running server."""
    properties = {}
    for key, value in args.items():
        field = {str: "string", int: "number", float: "number", dict: "object", list: "array",
                 bool: "boolean"}[type(value)]
        properties[key] = {"type": field}
        if field == "array":
            properties[key]["items"] = {"type": "string" if key == "operations" else "object"}
        if key == "schemaSource":
            properties[key]["enum"] = ["auto", "validator", "sample"]
    required = [k for k in args if k in {*NS, "pipeline", "method", "projectId", "clusterName"}]
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def context(tool, args, **changes):
    return {
        "preflight": True, "identity_only": False, "connection": CONN["connectionId"], "databases": ["shop"],
        "collections": ["shop.orders"], "tools": [tool], "schemas": {tool: schema(args)},
        "stats": {"shop.orders": [SMALL]}, **changes,
    }


class DispatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        old = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(SCRIPTS))
        try:
            import policy
            cls.policy = policy
        finally:
            sys.path.pop(0)
            sys.dont_write_bytecode = old

    def cost(self, expected, tool, args, **changes):
        ctx = context(tool, args, **changes)
        self.assertEqual(self.policy.decide(tool, args, ctx), expected)

    def deny(self, tool, args, **changes):
        ctx = context(tool, args, **changes)
        with self.subTest(tool=tool, args=args, changes=changes), self.assertRaises(ValueError):
            self.policy.decide(tool, args, ctx)

    def test_exclusions_cannot_be_granted(self):
        for tool in EXCLUDED | {"new-tool", "list_connections", "mcp__other__find"}:
            self.deny(tool, {}, instructed=True, atlas=True, query_text=True, documents=True, probe=True)

    def test_identity_is_exact_and_does_not_unlock_deployment(self):
        for changes in [{"preflight": False}, {"identity_only": True}]:
            self.cost("identity", "list-databases", CONN, **changes)
            for project in [{"roles": "$$USER_ROLES"}, {}]:
                call = {**CONN, "database": "admin",
                        "pipeline": IDENTITY[:2] + [{"$project": {"_id": 0, "host": 1, **project}}]}
                self.cost("identity", "aggregate-db", call, **changes)
            for stages in [IDENTITY[:1], IDENTITY + [{"$out": "x"}], [IDENTITY[0], {"$limit": True}, IDENTITY[2]],
                           [IDENTITY[0], IDENTITY[1], {"$project": {"command": 1}}]]:
                self.deny("aggregate-db", {**CONN, "database": "admin", "pipeline": stages}, **changes)
            self.deny("db-stats", DB, **changes)
            self.deny("list-databases", {"connectionId": "other"}, **changes)
            self.deny("list-databases", {}, **changes)

    def test_arguments_scope_and_strict_booleans(self):
        self.cost("catalogue", "db-stats", DB)
        for change in [{"tools": []}, {"tools": "db-stats"}, {"connection": ""}, {"databases": "shop"},
                       {"databases": []}, {"preflight": "yes"}]:
            self.deny("db-stats", DB, **change)
        for change in [{"databases": []}, {"collections": ["shop.other"]}, {"collections": "shop.orders"}]:
            self.deny("collection-indexes", NS, **change)
        self.deny("db-stats", {**DB, "write": True})
        self.deny("collection-indexes", {**NS, "database": "shop.orders", "collection": "x"},
                  databases=["shop.orders"], collections=["shop.orders.x"])
        for bad in [None, "", 1, [], {"name": "find"}]:
            with self.assertRaises(ValueError):
                self.policy.decide("db-stats", bad, {})

    def test_permissions_are_not_interchangeable(self):
        log = {**CONN, "type": "global", "limit": 1024}
        self.cost("global-log", "mongodb-logs", log, query_text=True)
        self.cost("catalogue", "mongodb-logs", {**CONN, "type": "startupWarnings"})
        self.deny("mongodb-logs", log, documents=True, probe=True)
        self.deny("mongodb-logs", CONN)
        self.deny("mongodb-logs", {**log, "limit": 1025}, query_text=True)
        self.cost("probe", "find", FIND, documents=True, probe=True)
        for changes in [{"query_text": True, "probe": True}, {"documents": True}, {"documents": 1, "probe": True}]:
            self.deny("find", FIND, **changes)
        for change in [{"limit": 0}, {"limit": True}, {"limit": 101}, {"projection": {"credentials": 0}},
                       {"projection": {"data": "$$ROOT"}}, {"filter": {"$where": "code"}},
                       {"responseBytesLimit": 1048577}, {"responseBytesLimit": 0}]:
            self.deny("find", {**FIND, **change}, probe=True, documents=True)

    def test_explain_and_nested_work(self):
        self.cost("explain", "explain", PLAN)
        executing = {**PLAN, "verbosity": "executionStats"}
        self.deny("explain", executing, counts=True, query_text=True, documents=True)
        self.cost("probe", "explain", executing, probe=True)
        for stage in ["$merge", "$out", "$changeStream", "$lookup", "$graphLookup", "$unionWith", "$function"]:
            pipeline = [{"$facet": {"branch": [{stage: "other"}]}}]
            self.deny("explain", {**PLAN, "method": [{"name": "aggregate", "arguments": {"pipeline": pipeline}}]},
                      probe=True, documents=True)
            self.deny("aggregate", {**NS, "pipeline": [{"$collStats": {}}, *pipeline]}, probe=True, documents=True)
        for method in [[], PLAN["method"] * 2, [{"name": "drop", "arguments": {}}], [{"name": "find"}]]:
            self.deny("explain", {**PLAN, "method": method}, probe=True)

    def test_counts_need_explicit_permission_type_and_bounded_stats(self):
        self.cost("count", "count", COUNT, counts=True)
        self.deny("count", COUNT, probe=True)
        for query in [{}, {"item": {"$exists": 1}}, {"item": {"$type": "anything"}}, {"x": "y"}]:
            self.deny("count", {**NS, "query": query}, counts=True)
        for stats in [[{**SMALL, "plain": False}], [{**SMALL, "size": 32 * 1024 * 1024}],
                      [{**SMALL, "count": 96000}, {**SMALL, "shard": "s2"}], []]:
            self.deny("count", COUNT, stats={"shop.orders": stats}, counts=True)

    def test_schema_and_aggregate_samples_require_every_shard(self):
        for tool, args in [("collection-schema", SCHEMA), ("aggregate", {**NS, "pipeline": [SAMPLE, SIZE]})]:
            self.cost("sample", tool, args)
            for row in [{}, SMALL, {**SMALL, "shard": ""}, {**SMALL, "plain": False},
                        {**SMALL, "count": 100}, {**SMALL, "count": 240}, {**SMALL, "count": True},
                        {**SMALL, "count": 241}, {**SMALL, "size": -1}]:
                shard = row if row is SMALL else {**row, "shard": "s2"} if row.get("shard") else row
                self.deny(tool, args, stats={"shop.orders": [SMALL, shard]}, probe=True, documents=True)
            self.deny(tool, args, stats={})
            self.deny(tool, args, schemas={})
            for n in [0, 201, True, -1, 1.2]:
                invalid = ({**args, "sampleSize": n} if tool == "collection-schema" else
                           {**NS, "pipeline": [{"$sample": {"size": n}}, SIZE]})
                self.deny(tool, invalid)
        for stages in [[SAMPLE], [SAMPLE, {"$limit": 1}], [SAMPLE, {"$project": {"raw": "$$ROOT"}}],
                       [{"$limit": 1}, SAMPLE, SIZE], [SAMPLE, SIZE, {"$merge": "x"}]]:
            self.deny("aggregate", {**NS, "pipeline": stages}, probe=True, documents=True)

    def test_schema_source_is_explicit_when_supported(self):
        old = {**NS, "sampleSize": 12}
        self.cost("sample", "collection-schema", old)
        self.deny("collection-schema", old, schemas={"collection-schema": schema(SCHEMA)})
        self.deny("collection-schema", SCHEMA, schemas={"collection-schema": schema(old)})
        self.deny("collection-schema", {**SCHEMA, "schemaSource": "auto"})
        self.cost("catalogue", "collection-schema", {**NS, "schemaSource": "validator"}, stats={})

    def test_atlas_is_separately_bound(self):
        scope = dict(atlas=True, project=ATLAS["projectId"], cluster="orders", tier="M10")
        tool = "atlas-get-performance-advisor"
        args = {**CLUSTER, "operations": ["suggestedIndexes", "schemaSuggestions"]}
        self.cost("catalogue", tool, args, **scope)
        for change in [{"atlas": False}, {"tier": ""}, {"tier": "M0"}, {"cluster": "else"}, {"project": "else"}]:
            self.deny(tool, args, **{**scope, **change})
        for operations in [[], ["slowQueryLogs"], ["unreviewed"], ["suggestedIndexes"] * 2]:
            self.deny(tool, {**args, "operations": operations}, **scope)
        self.deny(tool, CLUSTER, query_text=True, **scope)
        self.cost("catalogue", tool, {**CLUSTER, "operations": ["slowQueryLogs"]}, query_text=True, **scope)

    def test_generic_knowledge_queries(self):
        self.cost("research", "search-knowledge", {"query": "MongoDB compound indexes"})
        for query in ["shop.orders", "customerEmail", "mongodb://host", "shop orders index", "x@example.com"]:
            self.deny("search-knowledge", {"query": query})

    def test_every_reviewed_tool_has_a_simulated_dispatch(self):
        granted = dict(atlas=True, project=ATLAS["projectId"], cluster="orders", tier="M10", local=True,
                       instructed=True, probe=True, documents=True, query_text=True, counts=True)
        cases = {
            "list-connections": ("identity", {}),
            "list-knowledge-sources": ("research", {}),
            "search-knowledge": ("research", {"query": "MongoDB schema validation", "limit": 3}),
            "list-databases": ("identity", CONN),
            "list-collections": ("catalogue", DB),
            "db-stats": ("catalogue", DB),
            "collection-indexes": ("catalogue", NS),
            "collection-storage-size": ("catalogue", NS),
            "aggregate": ("catalogue", {**NS, "pipeline": [{"$indexStats": {}}]}),
            "aggregate-db": ("catalogue", dict(CONN, database="admin", pipeline=self.policy.CLIENTS)),
            "collection-schema": ("sample", SCHEMA),
            "find": ("probe", FIND),
            "count": ("count", COUNT),
            "explain": ("explain", PLAN),
            "mongodb-logs": ("global-log", {**CONN, "type": "global"}),
            "atlas-local-list-deployments": ("catalogue", {}),
            "atlas-list-orgs": (None, {}),
            "atlas-list-projects": (None, {"orgId": "org-01"}),
            "atlas-get-regions": (None, {}),
            "atlas-list-clusters": ("catalogue", ATLAS),
            "atlas-inspect-cluster": ("catalogue", CLUSTER),
            "atlas-get-performance-advisor": ("catalogue", {**CLUSTER, "operations": ["dropIndexSuggestions"]}),
            "atlas-list-alerts": ("catalogue", {**ATLAS, "status": "TRACKING", "pageNum": 2, "itemsPerPage": 10}),
            "atlas-inspect-access-list": ("catalogue", ATLAS),
            "atlas-list-db-users": ("catalogue", ATLAS),
            "atlas-streams-discover": ("catalogue", ATLAS),
            "connect": (None, {"connectionString": "redacted", "connectionName": "new"}),
            "disconnect": ("catalogue", CONN),
            "remote-atlas-connect": ("catalogue", CLUSTER),
            "atlas-local-connect-deployment": ("catalogue", {"deploymentName": "orders"}),
            **{tool: (None, {}) for tool in EXCLUDED},
        }
        self.assertEqual(set(cases), OBSERVE | TRANSITIONS | EXCLUDED)
        for tool, (kind, args) in cases.items():
            with self.subTest(name=tool):
                if kind is None:
                    self.deny(tool, args, **granted)
                else:
                    self.cost(kind, tool, args, **granted)
                    self.deny(tool, {**args, "unexpected": 1}, **granted)
                if tool in TRANSITIONS:
                    self.deny(tool, args, **{**granted, "instructed": False})
                if tool.startswith("atlas-") and "local" not in tool:
                    self.deny(tool, args, **{**granted, "atlas": False})

    def test_projected_telemetry_rejects_raw_workload(self):
        admin = dict(CONN, database="admin")
        for stage, key in [({"$currentOp": {"allUsers": True, "idleConnections": False}}, "op"),
                           ({"$queryStats": {}}, "metrics.execCount"), ({"$listLocalSessions": {}}, "lastUse")]:
            pipeline = [stage, {"$project": {"_id": 0, key: 1}}, {"$limit": 10}]
            args = {**admin, "pipeline": pipeline}
            self.cost("catalogue", "aggregate-db", args, query_text=True)
            self.deny("aggregate-db", args)
            self.deny("aggregate-db", {**args, "database": "shop"}, query_text=True)
            for invalid in [[stage], [stage, {"$project": {"_id": 0, "command": 1}}, pipeline[2]],
                            [*pipeline[:2], {"$limit": 101}]]:
                self.deny("aggregate-db", {**args, "pipeline": invalid}, query_text=True)
        self.cost("catalogue", "aggregate-db", {**admin, "pipeline": self.policy.FRESHNESS})
        profile = {**DB, "collection": "system.profile", "limit": 100, "sort": {"ts": -1},
                   "projection": {"_id": 0, "op": 1, "millis": 1}}
        self.cost("catalogue", "find", profile, collections=["shop.system.profile"], query_text=True)
        self.deny("find", profile, collections=["shop.system.profile"], documents=True, probe=True)
        users = {**admin, "collection": "system.users", "limit": 50, "projection": {"_id": 0, "roles": 1}}
        scope = dict(databases=["admin"], collections=["admin.system.users"])
        self.cost("catalogue", "find", users, **scope)
        for bad in [{"credentials": 0}, {"_id": 0, "credentials": 1}, {"_id": 0, "any": "$credentials"}]:
            self.deny("find", {**users, "projection": bad}, **scope, query_text=True, documents=True, probe=True)

    def test_no_cross_collection_explain_or_metadata_aliases(self):
        options = {"pipeline": [{"$match": {"rank": {"$gte": 3}}}, {"$sort": {"rank": -1}},
                                {"$limit": 10}, {"$project": {"rank": 1}}]}
        self.cost("explain", "explain", {**NS, "method": [{"name": "aggregate", "arguments": options}]})
        self.cost("explain", "explain", {**NS, "method": [{"name": "count", "arguments": {"query": {}}}]})
        self.cost("count", "count", {**NS, "query": {"rank": {"$exists": False}}}, counts=True)
        stats = {"$collStats": {"storageStats": {}}}
        for p in [{"host": 1, "shard": 1, "count": "$storageStats.count"}, {"host": 1}, {"host": 1, "shard": "$$ROOT"}]:
            self.deny("aggregate", {**NS, "pipeline": [stats, {"$project": p}]})
        cache = {**NS, "pipeline": [{"$planCacheStats": {}}, {"$project": {"_id": 0, "works": 1}}, {"$limit": 3}]}
        self.cost("catalogue", "aggregate", cache, query_text=True)
        self.deny("aggregate", cache)
        distinct = [SAMPLE, {"$group": {"_id": "$status"}}, {"$count": "distinct"}]
        self.cost("sample", "aggregate", {**NS, "pipeline": distinct})
        self.deny("aggregate", {**NS, "pipeline": [*distinct[:1], {"$group": {"_id": "$$ROOT"}}, distinct[-1]]})

    def test_versioned_sampling_contracts(self):
        # Minimal capability fixtures, not claims about the latest installed version.
        legacy = {**NS, "sampleSize": 12}
        for version, args in [("2.1.2", legacy), ("3.3.0", legacy), ("3.4.0", SCHEMA), ("3.5.0", SCHEMA)]:
            with self.subTest(version=version):
                live = schema({**args, "responseBytesLimit": 1_048_576})
                if "schemaSource" in args:
                    live["properties"]["schemaSource"]["default"] = "auto"
                self.cost("sample", "collection-schema", args, schemas={"collection-schema": live})
                self.deny("collection-schema", NS, schemas={"collection-schema": live})
                if "schemaSource" in args:
                    self.deny("collection-schema", legacy, schemas={"collection-schema": live})

    def test_nested_schema_and_digest_mismatch(self):
        tool = "explain"
        live = schema(PLAN)
        live["properties"]["method"]["items"] = {"oneOf": [
            {"type": "object", "properties": {"name": {"type": "string", "const": method},
             "arguments": {"type": "object"}}, "required": ["name", "arguments"]}
            for method in ("find", "aggregate", "count")
        ]}
        self.cost("explain", tool, PLAN, schemas={tool: live})
        self.deny(tool, PLAN, schemas={tool: live}, schema_digests={tool: "0" * 64})
        live["properties"]["method"]["items"]["oneOf"].pop(0)
        self.deny(tool, PLAN, schemas={tool: live})
        for change in [{"required": ["missing"]}, {"additionalProperties": True}, {"$ref": "offline"}]:
            self.deny(tool, PLAN, schemas={tool: {**schema(PLAN), **change}})

    def test_schema_defaults_and_reviewed_connection_are_pinned(self):
        oversized = schema({**FIND, "responseBytesLimit": 1})
        oversized["properties"]["responseBytesLimit"]["default"] = 20_000_000
        self.deny("find", FIND, schemas={"find": oversized}, documents=True, probe=True)
        wrong = schema(COUNT)
        wrong["required"].remove("connectionId")
        self.deny("count", COUNT, counts=True, schemas={"count": wrong})
        self.deny("count", COUNT, counts=True, changed=["count"])
        self.deny("count", COUNT, counts=True, no_probes=True)
        self.deny("find", FIND, documents=True, probe=True, no_probes=True)
        self.deny("collection-indexes", NS, server="mcp__approved__",
                  callables={"collection-indexes": "mcp__other__collection_indexes"})
        self.deny("list-knowledge-sources", {}, identity_only=True)
        self.deny("collection-schema", SCHEMA, members_by_collection={"shop.orders": ["s1", "s2"]})
        self.deny("collection-schema", {**NS, "sampleSize": 12}, installed={"mcp": "3.5.0"})

    def test_system_namespaces_do_not_inherit_document_probe_permissions(self):
        for collection in ["system.users", "system.profile", "system.keys"]:
            ctx = dict(databases=["admin"], collections=["admin." + collection], probe=True, documents=True)
            base = {**CONN, "database": "admin", "collection": collection}
            self.deny("find", {**base, "projection": {"credentials": 1}, "limit": 1}, **ctx)
            self.deny("collection-schema", {**base, "sampleSize": 2}, **ctx,
                      stats={"admin." + collection: [SMALL]})

    def test_approved_size_probe_has_no_document_return_path(self):
        maximum = {"$group": {"_id": None, "maxBytes": {"$max": {"$bsonSize": "$$ROOT"}}}}
        args = {**NS, "pipeline": [maximum]}
        self.deny("aggregate", args)
        self.cost("probe", "aggregate", args, probe=True)
        self.deny("aggregate", {**NS, "pipeline": [maximum, {"$project": {"x": "$$ROOT"}}]}, probe=True)
