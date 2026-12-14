"""Capability discovery and accounting must never infer success from intent."""

import sys
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts"
EMPTY = {"type": "object", "properties": {}, "additionalProperties": False}


def described(name, schema=EMPTY):
    return {"name": name, "inputSchema": schema}


def snapshot():
    return [
        {"tools": [described("list_connections"), described("insert-many")], "nextCursor": "page-b"},
        {"tools": [described("new-tool"), described("list-knowledge-sources"), described("find")]},
    ]


class InventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        old = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(SCRIPTS))
        try:
            import capabilities
            cls.api = capabilities
        finally:
            sys.path.pop(0)
            sys.dont_write_bytecode = old

    def test_pages_are_frozen_and_normalized_without_losing_callable_names(self):
        pages = snapshot()
        ctx = self.api.inventory(pages)
        self.assertEqual(set(ctx["tools"]), {"list-connections", "insert-many", "new-tool",
                                            "list-knowledge-sources", "find"})
        pages[0]["tools"][0]["inputSchema"] = None
        self.assertEqual(ctx["schemas"]["list-connections"], EMPTY)
        self.assertEqual(ctx["callables"]["list-connections"], "list_connections")
        self.assertEqual(ctx["schema_digests"], self.api.inventory(snapshot())["schema_digests"])
        self.assertEqual(set(ctx["changed"]), {"find"})

    def test_missing_repeated_or_mixed_pages_are_not_a_complete_inventory(self):
        first, last = snapshot()
        for pages in [[], [first], [last, first], [last, last], [first, first, last],
                      [first, {**last, "cursor": "other"}], [{"tools": None}],
                      [{"tools": [described("find"), described("find")]}],
                      [{"tools": [described("list-databases"), described("list_databases")]}],
                      [{"tools": [described("mcp__server__find"), described("mcp__other__count")]}],
                      [{"tools": [described("")]}], [{"tools": [], "nextCursor": ""}]]:
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                self.api.inventory(pages)

    def test_coverage_requires_receipts_or_reasons_for_reviewed_live_tools(self):
        ctx = self.api.inventory(snapshot())
        attempts = {"A-1": {"tool": "list-connections", "status": "succeeded"}}
        for reason in [{}, {"list-knowledge-sources": ""}, {"list-knowledge-sources": "Phase 2 on each scoped database"},
                       {"list-knowledge-sources": "use later"}]:
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                self.api.coverage(ctx, attempts, reason)
        reasons = {"list-knowledge-sources": "Deferred: operator requested an offline review"}
        rows = self.api.coverage(ctx, attempts, reasons)
        index = {row["tool"]: row for row in rows}
        self.assertEqual(len(rows), 55)
        self.assertEqual(index["list-connections"]["status"], "succeeded")
        self.assertEqual(index["list-knowledge-sources"]["status"], "deferred")
        self.assertEqual(index["find"]["status"], "changed")
        self.assertEqual(index["count"]["status"], "absent")
        self.assertEqual(index["insert-many"]["status"], "excluded")
        self.assertEqual(index["new-tool"]["status"], "unreviewed")
        self.assertEqual(index["list-connections"]["attempts"], ["A-1"])
        self.assertEqual(self.api.coverage(ctx, attempts, reasons), rows)

    def test_no_credit_for_unsent_or_contradictory_outcomes(self):
        ctx = self.api.inventory([{"tools": [described("list-connections"), described("export")]}])
        for name, status in [("export", "succeeded"), ("list-connections", "planned"),
                             ("list-connections", "admitted"), ("count", "succeeded")]:
            with self.subTest(tool=name, status=status), self.assertRaises(ValueError):
                self.api.coverage(ctx, {"A-1": {"tool": name, "status": status}}, {})
        attempts = {"A-1": {"tool": "list-connections", "status": "succeeded"},
                    "A-2": {"tool": "list-connections", "status": "failed"}}
        rows = self.api.coverage(ctx, attempts, {})
        result = next(row for row in rows if row["tool"] == "list-connections")
        self.assertEqual(result["attempts"], ["A-1", "A-2"])
        self.assertEqual(result["successes"], ["A-1"])
        self.assertEqual(result["status"], "partial")

    def test_response_provenance_is_not_inferred_from_request(self):
        for source in ["validator", "sample", "merged"]:
            observed = self.api.schema_provenance({"source": source, "sampleSize": 8})
            self.assertEqual(observed["source"], source)
            self.assertEqual(observed["sampleSize"], 8 if source != "validator" else None)
        for response in [{}, {"source": "auto"}, {"schemaSource": "sample"}, {"source": "sample", "sampleSize": 0}]:
            self.assertEqual(self.api.schema_provenance(response)["source"], "unknown")

    def test_unknown_callables_and_missing_schemas_fail_closed(self):
        ctx = self.api.inventory([{"tools": [{"name": "mcp__selected__count"}, {"name": "mcp__selected__new"}]}])
        self.assertEqual(ctx["callables"]["count"], "mcp__selected__count")
        self.assertEqual(ctx["changed"], ["count"])
        self.assertEqual(ctx["schemas"]["count"], None)
        for invalid in [{"name": "mcp__selected__"}, {"name": "mcp__other__bad name"},
                        {"name": "tool", "inputSchema": {"value": float("nan")}}]:
            with self.assertRaises(ValueError):
                self.api.inventory([{"tools": [invalid]}])

    def test_a_deferred_plan_is_not_a_reason(self):
        ctx = self.api.inventory([{"tools": [described("list-connections")]}])
        for reason in ["deferred: phase 2 on each database", "deferred: will use later",
                       "not applicable: see above", "deferred: read credentials://here"]:
            with self.assertRaises(ValueError):
                self.api.coverage(ctx, {}, {"list-connections": reason})
        rows = self.api.coverage(ctx, {}, {"list-connections": "not applicable: disconnected offline review"})
        self.assertEqual(next(row["status"] for row in rows if row["tool"] == "list-connections"), "not applicable")
