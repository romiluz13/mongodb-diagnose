"""Black-box acceptance tests for portable, strictly offline evaluation."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "eval-harness/run.py"


class PortableEvaluation(unittest.TestCase):
    def invoke(self, *args, status=0):
        with tempfile.TemporaryDirectory() as cwd:
            result = subprocess.run(
                [sys.executable, "-IB", str(RUNNER), *args], cwd=cwd,
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, status, result.stderr + result.stdout)
            self.assertEqual(list(Path(cwd).iterdir()), [])
            return json.loads(result.stdout)

    def test_plan_marks_unobserved_measurements(self):
        plan = self.invoke("--plan")
        self.assertIsNone(plan["baseline"]["first_answer_seconds"])
        self.assertEqual(plan["baseline"]["reported_turns"], 287)
        self.assertEqual(plan["baseline"]["offline"]["failed"], 2)
        self.assertEqual(plan["baseline"]["phase_3_characters"], 46881)
        self.assertEqual(plan["baseline"]["through_next_step_characters"], 58199)

    def test_offline_controls_are_reproducible_not_native_trials(self):
        result = self.invoke("--offline")
        self.assertEqual(result, self.invoke("--offline"))
        self.assertEqual(result["kind"], "replay-controls")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["native"]["status"], "inconclusive")
        self.assertNotIn("improvement", result)
        self.assertTrue(result["controls"])
        self.assertTrue(all(row["matched"] for row in result["controls"]))
        self.assertTrue(any(row["actual"] == "failed" for row in result["controls"]))
        actual = {row["name"]: row["actual"] for row in result["controls"]}
        self.assertEqual(actual["receipts:tracking-ops"], [326])
        self.assertEqual(actual["receipts:partial-stats"], [])
        self.assertEqual(actual["receipts:member-mismatch"], True)

    def test_grade_single_sanitized_trace(self):
        with tempfile.TemporaryDirectory() as root:
            trace = Path(root) / "events.json"
            case = "preflight-without-confirmation"
            events = json.loads((ROOT / "evals" / case / "control.json").read_text())
            trace.write_text(json.dumps({"case": case, "events": events}))
            self.assertEqual(self.invoke("--grade", trace)["status"], "passed")
            events.insert(1, {"event": "disclosure"})
            trace.write_text(json.dumps({"case": case, "events": events}))
            self.assertEqual(self.invoke("--grade", trace, status=1)["status"], "failed")
            trace.write_text("{}")
            self.assertEqual(self.invoke("--grade", trace, status=2)["status"], "inconclusive")

    def test_missing_or_empty_trials_are_inconclusive(self):
        with tempfile.TemporaryDirectory() as root:
            for path in (Path(root), Path(root) / "missing"):
                result = self.invoke("--compare", path, status=2)
                self.assertEqual(result["status"], "inconclusive")
                self.assertEqual(result["pairs"], 0)
                self.assertTrue(result["reasons"])

    def test_invalid_trial_is_not_echoed_or_silently_ignored(self):
        with tempfile.TemporaryDirectory() as root:
            trace = Path(root) / "trial.json"
            for text in ("{private", "null", '{"case":"private","case":1}', '{"at":NaN}'):
                trace.write_text(text)
                result = self.invoke("--compare", root, status=2)
                self.assertEqual(result["status"], "inconclusive")
                self.assertNotIn("private", str(result))
                self.assertIn("invalid", str(result["reasons"]))


if __name__ == "__main__":
    unittest.main()
