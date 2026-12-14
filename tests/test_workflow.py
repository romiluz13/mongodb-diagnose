"""Offline, packet-backed integration tests. No application, network or database."""

import json
import sys
import unittest
from unittest.mock import patch

from test_invocation import Invocation, PREFIX, SRC, IDENTITY

sys.path.insert(0, str(SRC))
import host
import journal
import receipts
import workflow
import verify


DB = {"connectionId": "preconfigured", "database": "shop"}
NS = {**DB, "collection": "orders"}
STATS = {**NS, "pipeline": [{"$collStats": {"storageStats": {}}}]}
PLAN = {**NS, "method": [{"name": "find", "arguments": {"filter": {}}}], "verbosity": "executionStats"}
CAT = {"count": 25, "size": 1500, "nindexes": 1}
VERSION = {
    key: {"source": "unknown", "latest_stable": "unknown", "latest_compatible": "unknown"}
    for key in ("mcp", "skills", "server", "driver")
}


def schema(args):
    props = {}
    for k, v in args.items():
        props[k] = {"type": {str: "string", list: "array", int: "integer", dict: "object"}[type(v)]}
        if isinstance(v, list):
            props[k]["items"] = {"type": "object"}
    return {
        "type": "object",
        "properties": props,
        "required": [k for k in props if k != "verbosity"],
        "additionalProperties": False,
    }


class Trace(Invocation):
    def setUp(self):
        super().setUp()
        self.install()
        self.root = self.run_dir
        self.packet = self.state()["packet"]
        self.scope = {
            "mode": "incident",
            "target": "cluster-alias",
            "server": PREFIX,
            "members": ["db:27017"],
            "databases": ["shop"],
            "collections": ["shop.orders"],
            "connection": "preconfigured",
            "signals": ["query"],
            "app_roots": ["."],
            "allow_proposals": True,
        }
        self.tools = {"aggregate-db": IDENTITY, "aggregate": STATS, "explain": PLAN}
        self.uid = 0

    def state(self):
        return journal.load(self.run_dir)

    def call(self, *args):
        return workflow.command(self.root, self.packet, list(args))

    def configure(self):
        self.put("scope.json", self.scope)
        self.put(
            "inventory.json",
            [{"tools": [{"name": name, "inputSchema": schema(args)} for name, args in self.tools.items()]}],
        )
        self.call("configure")
        with patch("versions.check", return_value=VERSION):
            self.call("versions")

    def approve(self):
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("builtins.input", side_effect=lambda prompt: prompt[5:].split(" to confirm:")[0]),
            patch("builtins.print"),
        ):
            self.call("approve")

    def dispatch(self, tool, args, reply, **extras):
        self.uid += 1
        event = dict(tool_name=PREFIX + tool, tool_use_id=f"test-{self.uid}", tool_input=args)
        host.dispatch_call(self.root, self.state(), {**event, "hook_event_name": "PreToolUse"})
        host.dispatch_call(
            self.root,
            self.state(),
            {
                **event,
                "hook_event_name": "PostToolUse",
                "tool_response": {"structuredContent": reply},
                **extras,
            },
        )

    def ready(self):
        self.configure()
        self.approve()
        self.dispatch("aggregate-db", IDENTITY, {"documents": [{"host": "db:27017"}]})
        self.call("identity")
        self.call("validate", "--phase", "0")
        self.call("phase", "1", "birch")

    def test_full_report_replay_and_seal(self):
        self.ready()
        self.assertIn("mongodb-query-optimizer", self.call("workflow"))
        self.pre(PREFIX + "aggregate", STATS, denied=False, uid="stats")
        self.event(
            "PostToolUse",
            PREFIX + "aggregate",
            STATS,
            uid="stats",
            tool_response={
                "structuredContent": {
                    "documents": [
                        {
                            "ns": "shop.orders",
                            "host": "db:27017",
                            "storageStats": CAT,
                            "private": "private-marker",
                        }
                    ],
                    "count": 1,
                }
            },
        )
        facts = json.loads(self.call("facts"))
        self.assertEqual(facts[0]["value"], 25)
        self.assertNotIn("private-marker", (self.root / "events.jsonl").read_text())
        self.put("dispositions.json", {"explain": "Not applicable: no representative shape"})
        self.put(
            "assessment.json",
            {str(n): {"result": "passed", "basis": "Mapped relevant observations"} for n in range(1, 6)},
        )
        self.put(
            "decision.json",
            {
                "hypothesis": "Growth",
                "status": "held",
                "reason": "Missing interval",
                "contrary": "Small collection",
                "next": "Request a prior snapshot",
                "evidence": [facts[0]["id"]],
            },
        )
        self.call("decision")
        for n, key in enumerate(["cedar", "chestnut", "cypress", "dogwood", "hazel"], 1):
            self.call("validate", "--phase", str(n))
            self.call("phase", str(n + 1), key)
        claim = {
            "id": "C1",
            "kind": "hypothesis",
            "title": "Investigate growth",
            "statement": "Count is 768543",
            "confidence": "low",
            "severity": "info",
            "receipts": ["R1"],
            "disproof": {"test": "Compare a prior snapshot", "receipts": ["R1"], "outcome": "inconclusive"},
        }
        draft = {
            "schema": 2,
            "receipts": [{"id": "R1", "type": "observation", "observation": facts[0]["id"]}],
            "claims": [claim],
        }
        self.put("draft.json", draft)
        with self.assertRaises(ValueError):
            self.call("validate")
        self.assertFalse(self.state()["closed"])
        claim["statement"] = "A prior snapshot is needed to assess growth."
        self.put("draft.json", draft)
        result = json.loads(self.command("validate"))
        self.assertEqual(result, json.loads(self.command("verify")))
        self.assertEqual(result, verify.verify(self.root / "handoff"))
        self.assertIn("25 documents", (self.root / "REPORT.md").read_text())
        self.pre(PREFIX + "create-index")
        self.pre("Write", {"file_path": str(self.root / "REPORT.md")})
        self.command("step", "late", ok=False)
        (self.root / "REPORT.md").write_text("unsupported")
        self.command("verify", ok=False)

    def test_authorized_probe_is_one_use(self):
        self.ready()
        self.pre(PREFIX + "explain", PLAN)
        self.put(
            "request.json",
            {
                "tool": "explain",
                "arguments": PLAN,
                "cost": "Collection scan",
                "decision": "Decide whether to investigate the plan",
            },
        )
        self.call("probe", "probe1")
        self.event(
            "UserPromptSubmit",
            prompt="confirm read-only cluster-alias " + self.state()["context"]["challenge"],
        )
        self.pre(PREFIX + "explain", PLAN)
        self.approve()
        self.pre(PREFIX + "explain", dict(PLAN, collection="other"))
        self.call("plan", "probe1")
        self.dispatch(
            "explain",
            PLAN,
            {
                "explainResult": {
                    "executionStats": {"executionSuccess": True, "totalDocsExamined": 42},
                    "queryPlanner": {"winningPlan": {"stage": "COLLSCAN"}},
                }
            },
        )
        self.assertIn("COLLSCAN", self.call("facts"))
        self.pre(PREFIX + "explain", PLAN, uid="again")
        self.assertEqual(self.state()["budgets"]["spent"]["probe"], 1)
        with self.assertRaises(ValueError):
            self.approve()

    def test_scoped_code_discovery_and_receipt(self):
        self.command("sources","0",ok=False)
        self.ready()
        (self.project/".git").mkdir()
        (self.project/".git/HEAD").write_text("a"*40)
        (self.project/".env").write_text("never")
        (self.project/"client.py").write_text("client.find()\\n")
        (self.project/"private.py").symlink_to(self.project/".env")
        self.assertEqual(json.loads(self.call("sources","0"))["paths"],["client.py"])
        location=json.loads(self.call("location","0","client.py","1","1"))
        self.assertEqual(location["revision"],"a"*40)
        self.assertNotIn("find",str(location))
        for path in (".env","private.py","mongodb-diagnostics/notes.md","../file"):
            with self.assertRaises(ValueError):
                self.call("location","0",path,"1","1")

    def test_changed_application_cannot_be_read_by_default(self):
        self.ready()
        self.pre("Grep",{"path":str(self.project)})
        self.pre("Read",{"file_path":str(self.project/".env.test")})
        (self.project/"file.py").write_text("print(1)")
        self.pre("Read",{"file_path":str(self.project/"file.py")},denied=False)
        self.pre("Read",{"file_path":str(self.project/"../top.py")})

    def test_unknown_response_holds_work_but_not_delivery(self):
        self.ready()
        self.dispatch("aggregate",STATS,{},tool_response={"content":[]})
        self.pre(PREFIX+"aggregate",STATS)
        self.command("step","more",ok=False)
        self.put("dispositions.json",{"explain":"Deferred: incomplete observation"})
        self.put("draft.json",{"schema":2,"receipts":[],"claims":[]})
        self.assertEqual(json.loads(self.call("validate","--partial"))["readiness"],"partial")

    def test_budget_and_phase_constraints_survive_new_generation(self):
        self.ready()
        self.put("request.json",{"tool":"aggregate","arguments":STATS})
        self.call("plan","Aplanned")
        self.command("step","unresolved",ok=False)
        self.call("cancel","Aplanned")
        self.call("step","reconciled")
        self.put("assessment.json",{"1":{"result":"failed","basis":"Missing repository"}})
        self.call("validate","--phase","1")
        self.assertEqual(self.state()["context"]["gates"]["1"],"failed")
        self.call("resume","--begin")
        with self.assertRaises(ValueError):
            self.call("resume","--begin")

    def test_mismatch_is_held(self):
        self.configure()
        self.approve()
        self.dispatch("aggregate-db", IDENTITY, {"documents": [{"host": "other:27017"}]})
        self.command("identity", ok=False)
        self.pre(PREFIX + "aggregate", STATS)

    def test_hostless_identity_and_generation(self):
        self.scope["members"] = []
        self.tools["list-databases"] = {"connectionId": "preconfigured"}
        self.configure()
        self.approve()
        for n in range(2):
            self.dispatch("list-databases", self.tools["list-databases"], {"databases": [{"name": "shop"}]})
            if n:
                self.command("identity", ok=False)
                self.approve()
            self.call("identity")
            self.call("resume", "--begin")
            self.call("resume")

    def test_missing_receipt_interrupts_and_uncertain_request_does_not_replay(self):
        self.ready()
        planner = {**PLAN, "verbosity": "queryPlanner"}
        self.pre(PREFIX + "explain", planner, denied=False)
        self.pre(PREFIX + "aggregate", STATS, uid="next")
        self.event("PreCompact")
        self.event("SessionStart", source="compact")
        self.command("validate", "--partial", ok=False)
        self.call("resume")
        self.dispatch("aggregate-db", IDENTITY, {"documents": [{"host": "db:27017"}]})
        self.call("identity")
        self.pre(PREFIX + "explain", planner, uid="next")
        self.assertIn("unknown", self.call("status"))

    def test_not_applicable_is_not_a_successful_call(self):
        self.ready()
        self.put("dispositions.json", {"aggregate": "Use later", "explain": "Phase 2 on every database"})
        with self.assertRaises(ValueError):
            self.call("validate", "--partial")
        self.put(
            "dispositions.json", {"aggregate": "Deferred: no workload trace", "explain": "Deferred: no shape"}
        )
        self.put("draft.json", {"schema": 2, "receipts": [], "claims": []})
        self.assertEqual(json.loads(self.call("validate", "--partial"))["readiness"], "partial")

    def test_discovery_drift(self):
        self.ready()
        self.put("inventory.json", [{"tools": []}])
        self.pre(PREFIX + "aggregate", STATS)
        self.command("configure", ok=False)

    def test_operator_declines_and_legacy_inspection(self):
        self.configure()
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("builtins.input", return_value="no"),
            patch("builtins.print"),
            self.assertRaises(ValueError),
        ):
            self.call("approve")
        self.assertFalse(self.state()["context"]["approved"])
        legacy = self.root.parent / "20220101T010101Z"
        legacy.mkdir()
        (legacy / "STATE.md").write_text("no consent")
        (legacy / "VALIDATION.md").write_text("legacy")
        self.assertFalse(json.loads(self.call("inspect", legacy.name))["verified"])
        with self.assertRaises(ValueError):
            self.approve()


class Capture(unittest.TestCase):
    def test_shard_set_source_and_truncation(self):
        ctx = {"config": {"members_by_collection": {"shop.orders": ["A", "B"]}}}
        state = {"target": "alias"}

        def observe(data, tool="aggregate", cost="catalogue"):
            attempt = {"id": "A", "tool": tool, "cost": cost}
            return receipts.capture(attempt, {"structuredContent": data}, STATS, state, ctx)

        docs = [{"ns": "shop.orders", "shard": s, "storageStats": CAT} for s in ("A", "B")]
        observe({"documents": docs[:1], "count": 1})
        self.assertFalse(ctx["stats"])
        observe({"documents": docs, "count": 2})
        self.assertEqual(len(ctx["stats"]["shop.orders"]), 2)
        observe({"documents": docs, "count": 2, "appliedLimits": ["limit"]})
        self.assertFalse(ctx["stats"])
        for src in ("sample", "validator", "merged"):
            self.assertEqual(observe({"source": src}, "collection-schema")[0]["value"], src)
        self.assertEqual(observe({"count": {"$numberLong": "25"}}, "count")[0]["value"], 25)
        self.assertFalse(observe({"count": True}, "count"))
        self.assertEqual(observe({"stats": {"objects": 3}}, "db-stats")[0]["value"], 3)
        self.assertEqual(observe({"schemaSource": "sample"}, "collection-schema"), [])


if __name__ == "__main__":
    unittest.main()
