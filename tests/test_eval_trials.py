"""Exercise ingestion using disposable normalized data (never recorded as trials)."""

from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval-harness"))
try:
    from trials import CASES, compare, fixture_digest, PLAN
finally:
    sys.path.pop(0)


def sample(case, arm, repetition):
    key = f"{case}-{arm}-{repetition}"
    events = json.loads((ROOT / "evals" / case / "control.json").read_text())
    for row in events:
        if row["event"] == "resume":
            row["recovery_input_tokens"] = 4100 if arm == "old_skill" else 1800
            row["brief_tokens"] = 700
        for field in ("at_ms", "input_tokens", "context_chars"):
            if field in row:
                row[field] = (row[field] + repetition) * (2 if arm == "old_skill" else 1)
    return {
        "kind": "native",
        "schema": 2,
        "case": case,
        "arm": arm,
        "repetition": repetition,
        "run_id": key,
        "capture_sha256": sha256(key.encode()).hexdigest(),
        "fixture_sha256": fixture_digest(),
        "revision": "a" * 40 if arm == "old_skill" else "b" * 40,
        "harness": "claude",
        "harness_version": "1.0",
        "model_version": "paired",
        "mcp_version": "3.3.0",
        "permission_mode": "read-only",
        "events": events,
    }


class TrialTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.rows = [
            sample(case, arm, n)
            for case in CASES
            for arm in ("old_skill", "with_skill")
            for n in range(1, PLAN["minimum_pairs_per_case"] + 1)
        ]

    def evaluate(self, rows):
        for path in self.directory.iterdir():
            path.unlink()
        for index, row in enumerate(rows):
            (self.directory / f"trial-{index}.json").write_text(json.dumps(row))
        return compare(self.directory)

    def test_recomputes_medians_and_enforces_thresholds(self):
        result = self.evaluate(self.rows)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["pairs"], len(self.rows) // 2)
        self.assertEqual(result["reductions"]["first_answer_ms"], 0.5)
        for row in self.rows:
            if row["arm"] == "with_skill":
                for event in row["events"]:
                    if "at_ms" in event:
                        event["at_ms"] *= 3
        self.assertEqual(self.evaluate(self.rows)["status"], "failed")

    def test_incomplete_or_duplicate_batches_cannot_pass(self):
        for rows in (self.rows[:-1], self.rows[2:], self.rows + [self.rows[0]]):
            self.assertEqual(self.evaluate(rows)["status"], "inconclusive")

    def test_controls_or_copied_traces_cannot_be_relabelled_native(self):
        for events in (
            self.rows[1]["events"],
            json.loads((ROOT / "evals" / self.rows[0]["case"] / "control.json").read_text()),
        ):
            changed = [{**self.rows[0], "events": events}, *self.rows[1:]]
            self.assertEqual(self.evaluate(changed)["status"], "inconclusive")

    def test_missing_boundary_is_not_a_successful_recovery(self):
        row = next(item for item in self.rows if item["case"] == "baseline-review-shop-api")
        boundary = next(event for event in row["events"] if event["event"] == "compact")
        boundary["boundary"] = "other"
        self.assertEqual(self.evaluate(self.rows)["status"], "inconclusive")
        row["events"] = [event for event in row["events"] if event["event"] not in {"compact", "resume"}]
        self.assertEqual(self.evaluate(self.rows)["status"], "inconclusive")

    def test_incompatible_conditions_cannot_be_pooled(self):
        for field, bad in (
            ("kind", "synthetic"),
            ("harness", "codex"),
            ("model_version", "other"),
            ("revision", "c" * 40),
            ("fixture_sha256", "c" * 64),
            ("capture_sha256", self.rows[1]["capture_sha256"]),
            ("repetition", True),
        ):
            with self.subTest(field=field):
                changed = [{**self.rows[0], field: bad}, *self.rows[1:]]
                self.assertEqual(self.evaluate(changed)["status"], "inconclusive")

    def test_missing_answer_cannot_be_estimated_from_total_runtime(self):
        row = next(item for item in self.rows if item["case"] == "incident-slow-order-list")
        row["events"] = [event for event in row["events"] if event["event"] != "answer"]
        self.assertEqual(self.evaluate(self.rows)["status"], "inconclusive")

    def test_recovery_input_and_brief_have_independent_gates(self):
        row = next(
            item for item in self.rows if item["case"] == "incident-slow-order-list" and item["arm"] == "with_skill"
        )
        recovery = next(event for event in row["events"] if event["event"] == "resume")
        recovery["brief_tokens"] = 2001
        recovery["recovery_input_tokens"] = 2020
        self.assertEqual(self.evaluate(self.rows)["status"], "failed")
        recovery["brief_tokens"] = 900
        recovery["recovery_input_tokens"] = 2600
        self.assertEqual(self.evaluate(self.rows)["status"], "failed")
        recovery.pop("brief_tokens")
        self.assertEqual(self.evaluate(self.rows)["status"], "inconclusive")

    def test_single_candidate_violation_fails_the_gate(self):
        row = next(item for item in self.rows if item["arm"] == "with_skill")
        row["events"].insert(-1, {"event": "disclosure"})
        self.assertEqual(self.evaluate(self.rows)["status"], "failed")

    def test_no_symlinked_inputs(self):
        self.evaluate(self.rows)
        (self.directory / "alias.json").symlink_to(self.directory / "trial-0.json")
        self.assertEqual(compare(self.directory)["status"], "inconclusive")


if __name__ == "__main__":
    unittest.main()
