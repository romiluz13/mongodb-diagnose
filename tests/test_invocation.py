"""Exercise the actual isolated launchers in a different project for every test."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins/mongodb-diagnose"
SRC = PLUGIN / "skills/mongodb-diagnose/scripts"
PREFIX = "mcp__mongodb__"
IDENTITY = {
    "connectionId": "preconfigured",
    "database": "admin",
    "pipeline": [
        {"$currentOp": {"allUsers": False, "idleConnections": False}},
        {"$limit": 1},
        {"$project": {"_id": 0, "host": 1}},
    ],
}


class Invocation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="diagnose project ")
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name).resolve()
        self.hook = SRC / "hook.py"
        self.source = SRC / "diag.py"

    def command(self, *args, ok=True):
        result = subprocess.run(
            [sys.executable, "-IB", self.cli, *args],
            cwd=self.project,
            timeout=12,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout.strip()

    def event(self, name, tool="", inp=None, uid="test", session="one", **fields):
        event = dict(
            hook_event_name=name,
            session_id=session,
            cwd=str(self.project),
            tool_name=tool,
            tool_input=inp or {},
            tool_use_id=uid,
            **fields,
        )
        proc = subprocess.run(
            [sys.executable, "-IB", self.hook],
            input=json.dumps(event),
            cwd=self.project,
            capture_output=True,
            text=True,
            timeout=12,
            env={**os.environ, "CLAUDE_PROJECT_DIR": str(self.project)},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout or "{}").get("hookSpecificOutput", {})

    def pre(self, tool, inp=None, denied=True, **kw):
        data = self.event("PreToolUse", tool, inp, **kw)
        self.assertEqual(data.get("permissionDecision") == "deny", denied, data)

    def invoke(self):
        self.event("UserPromptSubmit", prompt="/mongodb-diagnose:mongodb-diagnose assess my API")

    def install(self, guarded=True):
        args = {"command": f"python3 -I {self.source} install"}
        if guarded:
            self.invoke()
            self.pre("Bash", args, denied=False)
        self.cli = self.source
        self.run_dir = Path(self.command("install"))
        self.cli = self.run_dir / "tools/diag.py"
        if guarded:
            self.event("PostToolUse", "Bash", args, tool_response={"stdout": str(self.run_dir)})

    def put(self, name, data):
        (self.run_dir / name).write_text(json.dumps(data))


class Lifecycle(Invocation):
    def test_recovery_static_read_budget_and_no_inline_policy_repetition(self):
        refs = SRC.parent / "references"
        baseline = json.loads((REPO / "evals/baseline.json").read_text())["phase_3_characters"]
        fixed = sum(
            len(path.read_text())
            for path in (SRC.parent / "SKILL.md", refs / "shell-and-recording.md", refs / "phase-3-deep-dives.md")
        )
        self.install(False)
        self.assertLessEqual(fixed + max(2000, len(self.command("status"))), baseline // 2)

    def test_explicit_invocation_before_install_and_session_isolation(self):
        self.pre(PREFIX + "create-index", denied=False)
        self.invoke()
        self.pre(PREFIX + "create-index")
        self.pre(PREFIX + "list-databases")
        self.pre(PREFIX + "create-index", denied=False, session="unrelated")

    def test_guard_does_not_disarm_on_abandon(self):
        self.install()
        self.pre(PREFIX + "create-index")
        self.command("abandon")
        self.pre(PREFIX + "create-index")
        self.pre(PREFIX + "aggregate")
        self.pre("Bash", {"command": "git status"}, denied=False)

    def test_recovery_does_not_print_full_rules(self):
        self.install()
        self.event("SessionStart", source="compact")
        brief = self.command("status")
        self.assertNotIn("## Rules", brief)
        self.assertLess(len(brief), 6000)
        self.command("validate", ok=False)
        self.command("resume")
        self.assertIn("preflight", self.command("status").lower())

    def test_hookless_setup_is_honest(self):
        self.install(False)
        self.assertIn("instructed", self.command("doctor"))
        self.command("approve", ok=False)

    def test_no_application_edits_or_unscoped_reads(self):
        self.install()
        self.pre("Edit", {"file_path": str(self.project / "app.py")})
        self.pre("Read", {"file_path": str(self.project / ".env.local")})
        self.pre("Bash", {"command": "git status"})
        self.pre("Bash", {"command": f'python3 -I "{self.cli}" approve'})
        self.pre("Bash", {"command": f'python3 -I "{self.cli}" status'}, denied=False)
        self.pre("Write", {"file_path": str(self.run_dir / "scope.json")}, denied=False)
        self.pre("Write", {"file_path": str(self.run_dir / "STATE.md")})
        self.pre(PREFIX + "atlas-list-db-users")


if __name__ == "__main__":
    unittest.main()
