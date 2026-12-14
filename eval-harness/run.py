#!/usr/bin/env python3
"""Run public controls or grade operator-supplied native traces. Never start a model."""

import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from grading import EVALS, grade, load
from legacy_smoke import CASE_STATES, PAIRED_MCP
from replay import offline
from trials import PLAN, compare, fixture_digest


def plan():
    """Keep the original plan discovery fields; private staging is not required."""
    return {
        "baseline": load(EVALS, "baseline.json"),
        "fixture_sha256": fixture_digest(), "paired_mcp": PAIRED_MCP,
        "cases": [{"name": name, "auto_compact": "100k" if boundary else None, "boundary": boundary}
                  for name, boundary in CASE_STATES.items()],
        "held": {"docker": "No live fixture started.", "token": "No authentication or model calls.",
                 "graded runs": "Supply normalized paired native trials to --compare."},
        "criteria": PLAN,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--plan", action="store_true", help="show baseline, inputs and acceptance gates")
    modes.add_argument("--offline", action="store_true", help="run synthetic replay and runtime controls")
    modes.add_argument("--compare", type=Path, metavar="DIR", help="grade a directory of native trials")
    modes.add_argument("--grade", type=Path, metavar="TRACE", help="score a single normalized case and events")
    args = parser.parse_args()
    try:
        if args.plan:
            result = plan()
        elif args.offline:
            result = offline()
        elif args.compare:
            result = compare(args.compare)
        else:
            trial = load(args.grade.parent, args.grade.name)
            if not isinstance(trial, dict) or trial.keys() != {"case", "events"}:
                raise ValueError("expected case and events")
            result = {"kind": "single-trace", **grade(trial["case"], trial["events"])}
    except (OSError, ValueError, RecursionError):
        result = {"status": "inconclusive", "reasons": ["missing or invalid evaluation evidence"]}
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return {"passed": 0, "failed": 1, "inconclusive": 2}[result.get("status", "passed")]


if __name__ == "__main__":
    sys.exit(main())
