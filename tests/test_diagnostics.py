"""Offline regression tests for workflow guidance and comparison arithmetic."""

import math
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts"
with patch.object(sys, "dont_write_bytecode", True), patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
    import diagnostics


class WorkflowTests(unittest.TestCase):
    def test_scopes_are_distinct_and_do_not_assume_missing_signals(self):
        modes = ["triage", "incident", "baseline", "deep-dive", "verification"]
        plans = [diagnostics.plan(mode, [], []) for mode in modes]
        self.assertEqual([p["mode"] for p in plans], modes)
        self.assertEqual(len({p["stop_when"] for p in plans}), len(modes))
        for workflow in plans:
            self.assertEqual(workflow["skills"], [])
            self.assertTrue(workflow["steps"])
            self.assertTrue(workflow["stop_when"])
            self.assertIn("compatible", workflow["versions"])

    def test_scope_specific_priorities(self):
        checks = {
            "triage": ("one symptom", "escalation"),
            "incident": ("decision", "rollback", "baseline", "comparison unavailable"),
            "baseline": ("denominators", "gaps", "peak"),
            "deep-dive": ("one bounded hypothesis", "alternative"),
            "verification": ("prior finding", "guardrails", "inconclusive"),
        }
        for mode, terms in checks.items():
            workflow = diagnostics.plan(mode, ["connection"], [])
            steps = " ".join(workflow["steps"]).lower()
            for term in terms:
                with self.subTest(mode=mode, term=term):
                    self.assertIn(term, steps)
        first = diagnostics.plan("incident", [], [])["steps"][0].lower()
        self.assertIn("decision", first)
        self.assertIn("before optional research", first)

    def test_bad_modes_and_invalid_lists_do_not_broaden_scope(self):
        for args in (("everything", [], []), ([], [], []), ("triage", "schema", []),
                     ("baseline", [None], []), ("incident", [" "], []), ("triage", [], [{}])):
            with self.subTest(args=args), self.assertRaises(ValueError):
                diagnostics.plan(*args)

    def test_each_signal_only_routes_its_specialist(self):
        routes = {
            "pool exhaustion": "mongodb-connection",
            "slow query": "mongodb-query-optimizer",
            "unbounded arrays": "mongodb-schema-design",
            "vector search": "mongodb-search-and-ai",
            "stream processing": "mongodb-atlas-stream-processing",
            "queryable encryption": "mongodb-qe-size-estimation",
            "mcp setup": "mongodb-mcp-setup",
            "query writing": "mongodb-natural-language-querying",
        }
        for signal, name in routes.items():
            with self.subTest(signal=signal):
                workflow = diagnostics.plan("deep-dive", [signal], list(routes.values()))
                self.assertEqual([item["name"] for item in workflow["skills"]], [name])
                self.assertTrue(workflow["skills"][0]["installed"])
                self.assertTrue(workflow["skills"][0]["reason"])
        self.assertEqual(diagnostics.plan("baseline", [], list(routes.values()))["skills"], [])

    def test_signal_deduplication_exact_matching_and_fallback(self):
        workflow = diagnostics.plan(
            "triage", [" Pool_Exhaustion ", "connection", "unrelated connection notes", "index"],
            ["mongodb-query-optimizer", "unrelated"],
        )
        choices = {item["name"]: item for item in workflow["skills"]}
        self.assertEqual(len(workflow["skills"]), 2)
        self.assertFalse(choices["mongodb-connection"]["installed"])
        self.assertTrue(choices["mongodb-connection"]["fallback"])
        self.assertTrue(choices["mongodb-query-optimizer"]["installed"])
        self.assertNotIn("unrelated connection notes", str(workflow))
        self.assertEqual(diagnostics.plan("baseline", ["not a slow query"], [])["skills"], [])

    def test_router_is_separate_and_not_a_default_specialist(self):
        for signals in (["other"], ["pool", "other"]):
            workflow = diagnostics.plan("triage", signals, ["mongodb-connection"])
            self.assertTrue(workflow["router"]["needed"])
            self.assertEqual(len(workflow["skills"]), len(signals) - 1)
        self.assertFalse(diagnostics.plan("triage", ["pool"], [])["router"]["needed"])
        workflow = diagnostics.plan("triage", ["pool"], ["mongodb"])
        self.assertTrue(workflow["router"]["installed"])
        self.assertFalse(workflow["skills"][0]["installed"])


def sample(**changes):
    return {
        "target": "shop-primary-cluster",
        "member": "node-a",
        "role": "primary",
        "namespace": "shop.orders",
        "shape": "orders-by-customer",
        "window_start": "2026-03-02T10:00:00Z",
        "window_seconds": 600,
        "workload": "checkout",
        "population": "ordinary-interactive-requests",
        "source": "checkout-traces",
        "sampling": "all-requests",
        "complete": True,
        "counter_reset": False,
        "coverage": 1,
        "samples": 100,
        "metrics": {"p95_ms": 60, "errors_count": 0},
        **changes,
    }


def previous(**changes):
    return sample(**{"window_start": "2026-03-01T10:00:00Z", **changes})


class ComparisonTests(unittest.TestCase):
    def assert_unavailable(self, current, prior):
        result = diagnostics.compare(current, prior)
        self.assertFalse(result["comparable"])
        self.assertEqual(result["quality"], "not-comparable")
        self.assertTrue(result["reasons"])
        self.assertEqual(result["deltas"], {})
        return result

    def test_current_minus_previous_and_zero_denominator(self):
        result = diagnostics.compare(sample(metrics={"p95_ms": 45, "errors_count": 3}), previous())
        self.assertTrue(result["comparable"])
        self.assertEqual(result["quality"], "matched")
        self.assertEqual(result["deltas"]["p95_ms"]["change"], -15)
        self.assertEqual(result["deltas"]["p95_ms"]["percent"], -25)
        self.assertEqual(result["deltas"]["errors_count"]["change"], 3)
        self.assertIsNone(result["deltas"]["errors_count"]["percent"])
        self.assertIn("not evidence", result["basis"])

    def test_matching_absences_do_not_fabricate_context(self):
        for key in sample():
            current, prior = sample(), previous()
            del current[key], prior[key]
            with self.subTest(missing=key):
                self.assert_unavailable(current, prior)

    def test_changed_context_is_not_comparable(self):
        for key in ("target", "member", "role", "namespace", "shape", "workload", "population",
                    "sampling", "source", "deployment"):
            for value in ["different", None, "  "]:
                with self.subTest(key=key, value=value):
                    result = self.assert_unavailable(sample(), previous(**{key: value}))
                    self.assertIn(key, " ".join(result["reasons"]))
        self.assert_unavailable(sample(deployment="a"), previous(deployment="b"))
        self.assert_unavailable(sample(member="unknown"), previous(member="unknown"))
        self.assert_unavailable(sample(shape="unresolved"), previous(shape="unresolved"))

    def test_same_unverified_labels_or_unrecognized_context_are_not_a_match(self):
        for context in ({"member": "not-shown"}, {"target": "preconfigured"},
                        {"member": "unavailable"}, {"sampling": "not known"},
                        {"unsupported": "private note"}):
            with self.subTest(context=context):
                result = self.assert_unavailable(sample(**context), previous(**context))
                self.assertNotIn("private note", str(result))

    def test_window_order_overlap_and_duration(self):
        for start in ("2026-03-02T10:00:01Z", "2026-03-02T09:50:01Z", "2026-03-02T09:50:00",
                      "2026-02-30T10:00:00Z", 0, None):
            with self.subTest(start=start):
                self.assert_unavailable(sample(), previous(window_start=start))
        self.assert_unavailable(sample(), sample())
        for duration in (True, 0, -1, 300, 1e308):
            with self.subTest(duration=duration):
                self.assert_unavailable(sample(), previous(window_seconds=duration))
        prior = previous(window_start="2026-03-02T09:50:00+00:00")
        self.assertTrue(diagnostics.compare(sample(), prior)["comparable"])

    def test_malformed_records_and_incomplete_observations(self):
        for bad in (None, [], {}, sample(shape=""), sample(workload=[]), sample(complete=False),
                    sample(counter_reset=True), sample(samples=0), sample(samples=False),
                    sample(coverage=0.8), sample(coverage="full"), sample(coverage=True)):
            with self.subTest(bad=bad):
                self.assert_unavailable(bad, previous())
        self.assertTrue(diagnostics.compare(sample(samples=100), previous(samples=150))["comparable"])

    def test_no_arithmetic_on_invalid_metrics_or_incompatible_series(self):
        for bad in (True, None, "3", math.nan, math.inf, -math.inf, 10**400):
            with self.subTest(value=bad):
                self.assert_unavailable(sample(metrics={"p95_ms": bad}), previous())
        for bad in ([], {}, {"p95_s": 0.25}, {" ": 1}):
            self.assert_unavailable(sample(metrics=bad), previous())

    def test_overflow_does_not_make_a_nonfinite_delta(self):
        current = sample(metrics={"p95_ms": 1e308})
        result = diagnostics.compare(current, previous(metrics={"p95_ms": 1e-300}))
        self.assertTrue(result["comparable"])
        self.assertIsNone(result["deltas"]["p95_ms"]["percent"])
        self.assert_unavailable(current, previous(metrics={"p95_ms": -1e308}))

    def test_partial_or_untrusted_metrics_cannot_hide_missing_data(self):
        for bad in ({"errors_count": True}, {"unsafe\nlabel": 4}, {"unsafe://example": 5}, {}):
            with self.subTest(bad=bad):
                current = sample(metrics={"p95_ms": 42, **bad})
                prior = previous(metrics={**previous()["metrics"], **bad})
                result = diagnostics.compare(current, prior)
                self.assertEqual(list(result["deltas"]), ["p95_ms"])
                self.assertEqual(result["quality"], "partial")
                self.assertTrue(result["reasons"])
                self.assertNotIn("unsafe", str(result))


if __name__ == "__main__":
    unittest.main()
