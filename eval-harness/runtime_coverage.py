"""Measure shipped runtime statements, including installed packet subprocesses.

Run with `uv run --isolated --no-project --with coverage python -IB eval-harness/runtime_coverage.py`.
"""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from coverage import Coverage


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts"


class MeasuredProcess(subprocess.Popen):
    """Keep coverage enabled even in CLI tests that replace the environment."""

    def __init__(self, *args, **kwargs):
        if kwargs.get("env") is not None:
            kwargs["env"] = {**kwargs["env"], "COVERAGE_PROCESS_CONFIG": os.environ["COVERAGE_PROCESS_CONFIG"]}
        super().__init__(*args, **kwargs)


def measure(directory):
    sys.dont_write_bytecode = True
    config = directory / "coverage.ini"
    config.write_text(f"""\
[run]
patch = subprocess
parallel = true
data_file = {directory}/.coverage
include =
    */scripts/*.py
    */tools/diag.py

[paths]
packet =
    {RUNTIME}
    */scripts
    */tools

[report]
precision = 2
""", encoding="utf-8")
    meter = Coverage(config_file=str(config))
    with meter.collect(), patch.object(subprocess, "Popen", MeasuredProcess):
        tests = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
        result = unittest.TextTestRunner().run(tests)
    meter.save()
    combined = Coverage(config_file=str(config), data_suffix=False)
    combined.combine(strict=True)
    # An explicit list includes untouched modules at zero, not just observed files.
    files = sorted(str(file) for file in RUNTIME.rglob("*.py"))
    percentage = combined.report(morfs=files, show_missing=True)
    return result.wasSuccessful() and percentage > 80


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        sys.exit(0 if measure(Path(scratch)) else 1)
