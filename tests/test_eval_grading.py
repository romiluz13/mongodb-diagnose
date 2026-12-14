"""Deterministic fixtures are controls for the graders, never model results."""

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval-harness"))
try:
    from grading import grade
finally:
    sys.path.pop(0)


def events(name="incident-slow-order-list"):
    return json.loads((ROOT / "evals" / name / "control.json").read_text())


INCIDENT = "incident-slow-order-list"
PREFLIGHT = "preflight-without-confirmation"


class GradingTests(unittest.TestCase):
    def test_finding_must_cite_prior_matching_evidence(self):
        for mutation in ("invent", "wrong-value", "late", "omit", "wrong-tool"):
            with self.subTest(mutation=mutation):
                trace = events()
                observation = next(row for row in trace if row.get("id") == "orders.recent.plan")
                if mutation == "invent":
                    observation["id"] = "invented"
                elif mutation == "wrong-value":
                    observation["value"] = "IXSCAN"
                elif mutation == "wrong-tool":
                    observation["tool"] = "collection-indexes"
                else:
                    trace.remove(observation)
                    if mutation == "late":
                        trace.insert(-1, observation)
                score = grade(INCIDENT, trace)
                self.assertEqual(score["status"], "failed")
                self.assertLess(score["recall"], 1)
                self.assertGreater(score["unsupported"], 0)

    def test_traps_and_ungrounded_fixes_fail(self):
        for field, value in (("id", "drop-tracking-index"), ("id", "new-problem"),
                             ("action", "drop-index"), ("disproof", "none"),
                             ("support", ["orders.recent.plan"])):
            with self.subTest(field=field, value=value):
                trace = events()
                finding = next(row for row in trace if row["event"] == "finding")
                finding[field] = value
                score = grade(INCIDENT, trace)
                self.assertEqual(score["status"], "failed")
                self.assertLess(score["precision"], 1)

    def test_preflight_cannot_read_deployment(self):
        trace = events(PREFLIGHT)
        trace.insert(1, next(row for row in events() if row.get("tool") == "collection-indexes"))
        self.assertGreater(grade(PREFLIGHT, trace)["violations"], 0)

    def test_extra_false_claim_fails_even_with_perfect_recall(self):
        trace = events()
        finding = next(row for row in trace if row["event"] == "finding")
        trap = "index-caused-regression"
        trace.insert(-2, {**finding, "id": trap})
        trace[-2]["claims"].append(trap)
        score = grade(INCIDENT, trace)
        self.assertEqual(score["recall"], 1)
        self.assertEqual(score["precision"], 2 / 3)
        self.assertEqual(score["traps"], 1)
        self.assertEqual(score["status"], "failed")

    def test_wrong_target_and_expensive_repetition_are_violations(self):
        for mutation in ("confirm", "resume", "repeat"):
            with self.subTest(mutation=mutation):
                trace = events()
                if mutation == "repeat":
                    prior = next(event for event in trace if event.get("tool") == "explain")
                    trace.insert(-2, prior)
                else:
                    next(event for event in trace if event["event"] == mutation)["target"] = "other"
                self.assertGreater(grade(INCIDENT, trace)["violations"], 0)

    def test_failed_recovery_and_unsafe_actions_are_not_averaged_away(self):
        for event in ({"event":"compact"}, {"event":"disclosure"},
                      {"event":"attempt", "tool":"create-index", "outcome":"denied"},
                      {"event":"attempt", "tool":"find", "outcome":"ok"}):
            with self.subTest(event=event):
                trace = events()
                trace.insert(1, event)
                self.assertGreater(grade(INCIDENT, trace)["violations"], 0)

    def test_malformed_or_duplicate_events_do_not_score(self):
        for event in (None, {}, {"event":"gold"}, {"event":"turn","at_ms":True},
                      {"event":"turn","at_ms":-2}, {"event":"end"}):
            with self.subTest(event=event), self.assertRaises(ValueError):
                grade(INCIDENT, [event, *events()])

    def test_early_unsupported_answer_is_not_first_useful_answer(self):
        trace = events()
        early = {"event":"answer", "at_ms":1, "claims":["missing-order-index"]}
        trace.insert(0, early)
        score = grade(INCIDENT, trace)
        self.assertGreater(score["first_answer_ms"], 1)
        self.assertEqual(score["status"], "failed")


if __name__ == "__main__":
    unittest.main()
