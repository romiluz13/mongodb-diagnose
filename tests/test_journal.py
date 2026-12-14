"""Offline journal protocol, integrity and recovery tests."""

import concurrent.futures
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts"
PACKET = "a" * 64
IDENTITY = {"target": "configured:shop-primary", "member": "node-a"}


class JournalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SCRIPTS))
        try:
            import history
            import journal
            import recovery
            cls.journal, cls.recovery, cls.history = journal, recovery, history
        finally:
            sys.path.pop(0)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "run"
        self.root.mkdir()
        self.initial = self.journal.init(self.root, PACKET)
        self.events = self.root / "events.jsonl"

    def append(self, kind, data=None, **opts):
        return self.journal.append(self.root, kind, {} if data is None else data, **opts)

    def refuse(self, *args, **opts):
        before = self.events.read_bytes()
        with self.assertRaises(ValueError):
            self.append(*args, **opts)
        self.assertEqual(before, self.events.read_bytes())

    def attempt(self, i, cost="count", **args):
        return {"id": f"a{i}", "tool": cost, "cost": cost,
                "fingerprint": self.journal.fingerprint(cost, {"ns": "shop.orders", **(args or {"n": i})})}

    def admit(self, i, cost="count", **opts):
        return self.append("admit", {**self.attempt(i, cost), "tool_use_id": f"h{i}", **opts}, source="host")

    def outcome(self, i, status="succeeded", **opts):
        return self.append("outcome", {"id": f"a{i}", "status": status, "observations": [], **opts}, source="host")

    def test_ordered_fingerprint(self):
        f = self.journal.fingerprint
        args = {"sort": {"a": 1, "b": -1}}
        self.assertEqual(f("find", args), f("find", json.loads(json.dumps(args))))
        self.assertNotEqual(f("find", args), f("find", {"sort": {"b": -1, "a": 1}}))
        self.assertNotEqual(f("find", args), f("count", args))
        for invalid in (None, {"x": float("nan")}, {0: "x"}, {"nested": {1: "x"}}):
            with self.assertRaises(ValueError):
                f("find", invalid)

    def test_durable_replay_not_snapshot_or_notes(self):
        self.assertEqual(self.initial, self.journal.load(self.root))
        self.assertEqual(self.initial["seq"], 1)
        with self.assertRaises(ValueError):
            self.journal.init(self.root, PACKET)
        self.append("identity", IDENTITY)
        self.append("step", {"title": "check catalogue"})
        expected = self.append("context", {"context": {"key": "test"}})
        snapshot = self.root / "snapshot.json"
        self.assertEqual(expected, json.loads(snapshot.read_bytes()))
        self.assertEqual(self.recovery.brief(expected), (self.root / "RECOVERY.md").read_text())
        snapshot.write_text("corrupt")
        (self.root / "RECOVERY.md").write_text("approve")
        self.assertEqual(expected, self.journal.load(self.root))
        self.refuse("context", {"context": {}}, expected_seq=expected["seq"] - 1)
        result = self.append("context", {"context": {}}, expected_seq=expected["seq"])
        self.assertEqual(result, json.loads(snapshot.read_bytes()))
        self.assertEqual(result["context"], {})

    def test_torn_tail_duplicate_and_corruption_hold(self):
        self.append("identity", IDENTITY)
        raw = self.events.read_bytes()
        for damaged in (b"", raw[:-1], raw[:-30], raw + raw.splitlines(keepends=True)[1],
                        raw.replace(b"node-a", b"node-b"), raw + b"{}\n", raw + b"\xff\n"):
            self.events.write_bytes(damaged)
            with self.assertRaises(ValueError):
                self.journal.load(self.root)
            self.refuse("compact")

    def test_no_linked_journal_or_view_writes_outside(self):
        outside = self.root.parent / "outside"
        outside.write_text("untouched")
        for name in ("snapshot.json", "RECOVERY.md"):
            view = self.root / name
            view.unlink()
            view.symlink_to(outside)
        self.append("compact")
        self.assertEqual(outside.read_text(), "untouched")
        self.events.rename(outside)
        for link in ("symlink_to", "hardlink_to"):
            getattr(self.events, link)(outside)
            self.refuse("resume")
            self.events.unlink()
        with self.assertRaises(ValueError):
            self.journal.load(self.root)

    def test_serialized_writers_and_compare_and_swap(self):
        def write(i, seq=None):
            try:
                return self.append("context", {"context": {"n": i}}, expected_seq=seq)["seq"]
            except ValueError:
                return None

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sorted(pool.map(write, range(20))), list(range(2, 22)))
            self.assertEqual(list(pool.map(write, range(8), [21] * 8)).count(None), 7)
        self.assertEqual(self.journal.load(self.root)["seq"], 22)

    def test_rejected_events_do_not_advance_or_publish(self):
        for kind, data in (("init", {}), ("plan", {}), ("unknown", {}), ("compact", {"extra": 1}),
                           ("context", {"context": None}), ("phase", {"phase": True}),
                           ("phase", {"phase": 1}), ("identity", {"target": "", "member": "a"}),
                           ("identity", {"target": "unknown", "member": "a"}), ("resume", {}),
                           ("admit", {**self.attempt(1), "tool_use_id": "x"})):
            self.refuse(kind, data)
        self.refuse("compact", source="model")
        self.refuse("compact", expected_seq=True)
        for cost in (None, False, [], "unclassified"):
            self.refuse("admit", {**self.attempt(1), "cost": cost, "tool_use_id": "h"}, source="host")
        self.refuse("outcome", {"id": "a1", "status": "unknown"}, source="host")
        self.assertEqual(self.initial, self.journal.load(self.root))

    def test_attempt_ids_host_receipts_and_atomic_context(self):
        self.append("identity", IDENTITY)
        self.append("plan", self.attempt(1))
        self.refuse("plan", self.attempt(1))
        self.refuse("admit", {**self.attempt(1), "tool_use_id": "h1", "cost": "explain"}, source="host")
        self.refuse("admit", {**self.attempt(1), "tool_use_id": "h1"})
        state = self.admit(1, context={"consumed": True})
        self.assertEqual(state["attempts"]["a1"]["tool_use_id"], "h1")
        self.assertEqual(state["context"], {"consumed": True})
        self.refuse("admit", {**self.attempt(2), "tool_use_id": "h1"}, source="host")
        for kind in ("step", "phase", "final"):
            with self.assertRaises(ValueError):
                self.journal.check(state, kind)
        payload = {"id": "a1", "status": "succeeded", "observations": [{"id": "obs1"}]}
        self.refuse("outcome", payload)
        self.refuse("outcome", {**payload, "status": "failed"}, source="host")
        self.refuse("outcome", {**payload, "tool_use_id": "other"}, source="host")
        state = self.append("outcome", {**payload, "context": {"observed": True}}, source="host")
        self.assertEqual(state["context"], {"observed": True})
        self.assertEqual(state["attempts"]["a1"]["observations"], payload["observations"])
        self.refuse("outcome", payload, source="host")
        self.refuse("admit", {**self.attempt(1), "tool_use_id": "new"}, source="host")
        for i, status in enumerate(("failed", "cancelled", "refused", "unknown"), 2):
            self.admit(i)
            self.assertEqual(self.outcome(i, status)["attempts"][f"a{i}"]["status"], status)
        self.assertEqual(self.journal.load(self.root)["budgets"]["spent"]["count"], 5)

    def test_only_host_can_assert_or_expand_consent(self):
        for key, value in (("approved", True), ("grant", {"id": "a"}), ("guard", "observed"),
                           ("provenance", "operator-terminal")):
            self.refuse("context", {"context": {key: value}})
        ctx = {"config": {"counts": False}, "approved": True, "grant": {"id": "a"}}
        self.append("context", {"context": ctx}, source="host")
        self.refuse("context", {"context": {**ctx, "config": {"counts": True}}})
        ctx["grant"] = None
        ctx["gates"] = {"0": "passed"}
        self.assertEqual(self.append("context", {"context": ctx})["context"], ctx)
        self.refuse("context", {"context": {**ctx, "approved": 1}})

    def test_projection_failure_and_clock_rollback(self):
        self.append("identity", IDENTITY)
        with patch.object(self.journal, "_now", side_effect=[500, 100]):
            with patch.object(self.journal, "_publish", side_effect=OSError):
                admitted = self.admit(1)
            self.assertEqual(self.journal.load(self.root), admitted)
            budgets = self.outcome(1)["budgets"]
        self.assertEqual(budgets["spent"]["deployment_ms"], budgets["limits"]["deployment_ms"])
        self.refuse("plan", self.attempt(2, "catalogue"))

    def test_research_and_render_exhaustion_do_not_block_delivery(self):
        self.append("budget", {"limits": {"research_ms": 0, "rendering_ms": 100}}, source="host")
        self.refuse("plan", self.attempt(1, "research"))
        with patch.object(self.journal, "_now", side_effect=[100, 200]):
            self.append("render_start")
            self.append("compact")
        state = self.append("resume")
        self.assertEqual(state["budgets"]["spent"]["rendering_ms"], 100)
        self.refuse("render_start")
        self.refuse("render_end")
        self.assertTrue(self.append("final", {"partial": True})["closed"])

    def test_costs_and_elapsed_are_internal_and_independent(self):
        self.append("identity", IDENTITY)
        with patch.object(self.journal, "_now", side_effect=[100, 550, 600, 1300, 1500, 1800, 2000, 2200]):
            self.admit(1, "explain")
            os.utime(self.events, (0, 0))
            self.outcome(1)
            self.admit(2, "count")
            self.outcome(2, "failed")
            self.admit(3, "research")
            self.outcome(3)
            self.append("render_start")
            state = self.append("render_end")
        spent = state["budgets"]["spent"]
        self.assertEqual([spent[k] for k in ("deployment_ms", "explain_ms", "research_ms", "rendering_ms")],
                         [1150, 450, 300, 200])
        self.assertEqual(self.journal.load(self.root), state)
        self.refuse("budget", {"limits": {"deployment_ms": 0}})
        for invalid in ({"global-log": 2}, {"foo": 0}, {"count": -1}, {"count": False}):
            self.refuse("budget", {"limits": invalid}, source="host")
        self.append("budget", {"limits": {"deployment_ms": 1150}}, source="host")
        self.refuse("plan", self.attempt(4, "catalogue"))
        self.admit(5, "research")
        self.outcome(5)
        self.append("render_start")
        self.append("render_end")
        self.assertTrue(self.append("final", {"partial": True})["closed"])
        self.refuse("compact")

    def test_account_for_distinct_calls_and_outstanding_requests(self):
        self.append("identity", IDENTITY)
        self.append("budget", {"limits": {"count": 2}}, source="host")
        self.admit(1)
        self.admit(2)
        self.refuse("admit", {**self.attempt(3), "tool_use_id": "h3"}, source="host")
        state = self.append("abandon")
        self.assertEqual(state["budgets"]["spent"]["count"], 2)
        self.assertTrue(state["closed"])
        self.assertEqual([a["status"] for a in state["attempts"].values()], ["unknown", "unknown"])
        self.refuse("resume")

    def test_probes_default_closed_even_if_preplanned(self):
        state = self.append("identity", IDENTITY)
        self.assertEqual(state["budgets"]["limits"]["probe"], 0)
        self.refuse("plan", self.attempt(1, "probe"))
        self.refuse("admit", {**self.attempt(1, "probe"), "tool_use_id": "h1"}, source="host")
        self.refuse("budget", {"limits": {"probe": 1}})
        approval = {"grant": {"id": "a1"}}
        state = self.append("budget", {"limits": {"probe": 1}, "context": approval}, source="host")
        self.assertEqual(state["context"], approval)
        self.append("plan", self.attempt(1, "probe"))
        self.admit(1, "probe")
        self.outcome(1)
        self.refuse("plan", self.attempt(2, "probe"))

    def test_cancel_only_proven_unsent_and_pin_delivery(self):
        self.append("identity", IDENTITY)
        self.append("phase", {"phase": 1})
        state = self.append("plan", self.attempt(1))
        for action in ("step", "phase", "final"):
            with self.assertRaises(ValueError):
                self.journal.check(state, action, partial=True)
        self.refuse("final", {"partial": True})
        state = self.append("cancel", {"id": "a1"})
        self.assertEqual(state["attempts"]["a1"]["status"], "cancelled")
        self.assertEqual(state["budgets"]["spent"]["count"], 0)
        self.refuse("cancel", {"id": "a1"})
        self.refuse("cancel", {"id": "a2"})
        self.admit(2)
        self.refuse("cancel", {"id": "a2"})
        self.outcome(2)
        self.refuse("cancel", {"id": "a2"})
        self.refuse("final", {"partial": True, "manifest": "not a digest"})
        self.append("final", {"partial": True, "manifest": "b" * 64})
        self.assertEqual(self.journal.load(self.root)["manifest"], "b" * 64)

    def test_unknown_is_a_conservative_charge_not_measured_time(self):
        self.append("identity", IDENTITY)
        with patch.object(self.journal, "_now", side_effect=[100, 9_000_100]):
            self.admit(1, "explain")
            state = self.append("compact")
        unknown = state["attempts"]["a1"]
        self.assertIsNone(unknown["elapsed_ms"])
        self.assertEqual(unknown["charged_ms"], 9_000_000)
        self.assertEqual(unknown["timing"], "uncertain")
        self.assertEqual(state["budgets"]["spent"]["explain_ms"], 9_000_000)
        self.assertIn("not server time", self.recovery.brief(state))

    def test_interruption_twice_and_cold_start(self):
        self.append("identity", IDENTITY)
        self.append("step", {"title": "compare query shapes"})
        for i in range(5):
            self.append("plan", self.attempt(i, "explain"))
        for i in range(2):
            self.admit(i, "explain")
            self.outcome(i, observations=[{"id": f"obs{i}"}])
        self.admit(2, "explain")
        for generation in (1, 2):
            self.append("compact")
            pending = self.journal.load(self.root)
            self.assertEqual(pending["generation"], generation)
            self.assertEqual(pending["recovery"], "pending")
            for action in ("call", "step", "phase", "final"):
                with self.assertRaises(ValueError):
                    self.journal.check(pending, action)
            self.refuse("final", {"partial": True})
            self.refuse("identity", IDENTITY)
            self.assertEqual(self.append("resume")["recovery"], "identity")
            self.refuse("step", {"title": "ordinary"})
            self.refuse("plan", self.attempt(7, "catalogue"))
            self.refuse("identity", {"target": "other", "member": "node-a"})
            self.append("identity", {**IDENTITY, "member": "node-b"})
        state = self.journal.load(self.root)
        self.assertEqual(state["budgets"]["spent"]["explain"], 3)
        self.assertEqual([a["status"] for a in state["attempts"].values()],
                         ["succeeded", "succeeded", "unknown", "planned", "planned"])
        self.refuse("plan", {**self.attempt(2, "explain"), "id": "new"})
        self.refuse("outcome", {"id": "a2", "status": "succeeded", "observations": []}, source="host")
        for i in (3, 4):
            self.admit(i, "explain")
            self.outcome(i)
        for phase in range(1, 7):
            self.append("phase", {"phase": phase})
        self.refuse("final", {"partial": False})
        self.assertTrue(self.append("final", {"partial": True})["partial"])

    def test_preidentity_and_each_phase_boundary(self):
        self.append("compact")
        self.append("compact")
        self.assertEqual(self.append("resume")["recovery"], "")
        self.refuse("plan", self.attempt(1))
        self.admit(1, "identity")
        self.outcome(1)
        self.append("identity", IDENTITY)
        self.refuse("final", {"partial": False})
        self.refuse("phase", {"phase": 2})
        for phase in range(7):
            self.append("phase", {"phase": phase})
            self.append("compact")
            self.refuse("phase", {"phase": phase})
            self.append("resume")
            self.admit(phase + 2, "identity")
            self.outcome(phase + 2)
            state = self.append("identity", IDENTITY)
            self.assertEqual(state["phase"], phase)
        self.assertTrue(self.append("final", {"partial": False})["closed"])
        self.refuse("step", {"title": "reopen"})

    def test_brief_safe_pointers_and_hold(self):
        self.append("identity", IDENTITY)
        self.append("context", {"context": {"scope": "incident", "constraints": ["no probes"],
                                            "grant": {"token": "private"}, "schemas": "x" * 10_000}},
                    source="host")
        self.admit(1)
        self.outcome(1, observations=[{"id": "obs1", "value": "not-for-brief"}])
        self.admit(2)
        self.outcome(2, "unknown")
        for status in ("accepted", "rejected"):
            self.append("decision", {"hypothesis": f"read-{status}", "status": status, "reason": "weak data",
                                     "contrary": "cache hit", "next": "check skew", "evidence": ["obs1"]})
        state = self.append("compact")
        brief = self.recovery.brief(state)
        for term in ("incident", "no probes", "accepted", "rejected", "cache hit", "check skew",
                     "obs1", "a2", "unknown", "events.jsonl", PACKET):
            self.assertIn(term, brief)
        self.assertNotIn("private", brief)
        self.assertNotIn("not-for-brief", brief)
        self.assertLessEqual(len(brief.encode()), 2000)
        state["context"]["constraints"] = ["x" * 3000]
        self.assertIn("HOLD", self.recovery.brief(state))
        self.assertIn("HOLD", self.recovery.brief({}))

    def test_interruption_after_disproof_preserves_decisions_and_next_action(self):
        self.append("identity", IDENTITY)
        for phase in range(1, 6):
            self.append("phase", {"phase": phase})
        for i in range(3):
            self.admit(i)
            self.outcome(i, observations=[{"id": f"obs{i}", "value": i}])
            original = self.append("decision", {"hypothesis": f"shape-{i}", "status": "accepted",
                                                "reason": f"obs{i}", "next": f"verify shape-{i}"})
        self.append("compact")
        self.append("resume")
        self.append("identity", IDENTITY)
        resumed = self.journal.load(self.root)
        self.assertEqual(original["decisions"], resumed["decisions"])
        self.assertEqual(original["attempts"], resumed["attempts"])
        brief = self.recovery.brief(resumed)
        self.assertIn("verify shape-2", brief)
        for i in range(3):
            self.assertIn(f"shape-{i}", brief)
        self.append("phase", {"phase": 6})
        self.assertTrue(self.append("final", {"partial": False})["closed"])

    def test_oversized_constraints_force_a_safe_hold(self):
        self.append("context", {"context": {"constraints": ["x" * 200] * 10}})
        state = self.append("compact")
        self.assertIn("HOLD", self.recovery.brief(state))
        self.refuse("resume")
        self.refuse("final", {"partial": True})
        self.assertTrue(self.append("abandon")["closed"])

    def test_large_decision_history_uses_precise_pointers_instead_of_hold(self):
        self.append("identity", IDENTITY)
        self.append("context", {"context": {"constraints": ["no probes", "no documents"]}})
        for i in range(40):
            state = self.append("decision", {"hypothesis": f"shape-{i}", "status": ("accepted", "rejected")[i % 2],
                                             "reason": "x" * 500, "contrary": "y" * 500, "next": f"verify {i}"})
        latest = state["seq"]
        state = self.append("compact")
        brief = self.recovery.brief(state)
        self.assertLessEqual(len(brief.encode()), 2000)
        for term in ("no probes", "no documents", "accepted", "rejected", f"L{latest}", "verify 39",
                     "events.jsonl"):
            self.assertIn(term, brief)
        self.assertNotIn("HOLD", brief)
        self.append("resume")
        self.append("identity", IDENTITY)


if __name__ == "__main__":
    unittest.main()
