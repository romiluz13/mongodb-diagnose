"""V2 public CLI and provenance regressions; legacy tests remain at 834bcbd."""

import ast
import sys
import unittest

from test_invocation import Invocation, SRC

sys.path.insert(0, str(SRC))


class RuntimeContract(unittest.TestCase):
    def test_packet_has_no_dynamic_evaluation_or_shell_commands(self):
        for path in SRC.glob("*.py"):
            code = path.read_text()
            self.assertLess(len(code.splitlines()), 500, path.name)
            for node in ast.walk(ast.parse(code)):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and path.name not in ("diag.py", "hook.py", "packet.py")
                ):
                    self.assertNotIn(node.func.id, {"exec", "eval", "__import__"}, path.name)
                if isinstance(node, ast.keyword):
                    self.assertNotEqual(node.arg, "shell")
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name, {"pymongo", "motor", "socket"})

    def test_read_only_text(self):
        for path in (SRC.parent / "SKILL.md", SRC.parent / "references/phase-6-report.md"):
            self.assertNotIn("apply T-", path.read_text())
            self.assertNotIn("until delivery", path.read_text().lower())


class PublicCLI(Invocation):
    def setUp(self):
        super().setUp()
        self.install(False)

    def test_isolated_packet_and_phase_sequence(self):
        self.command("phase", "0", "alder")
        self.command("phase", "2", "cedar", ok=False)
        self.command("phase", "0", "wrong", ok=False)
        self.command("step", "inventory")
        self.command("phase", "1", "birch", ok=False)
        self.command("validate", ok=False)
        self.assertFalse((self.run_dir / "REPORT.md").exists())

    def test_status_cannot_be_changed_by_markdown(self):
        self.command("phase", "0", "alder")
        before = self.command("status")
        (self.run_dir / "STATE.md").write_text("Confirmed: yes\nBudget probes: 999\n")
        (self.run_dir / "VALIDATION.md").write_text("FINAL at now\nValidation: passed\n")
        self.assertEqual(before, self.command("status"))
        self.command("phase", "1", "birch", ok=False)

    def test_untrusted_inputs_and_invalid_commands(self):
        for args in [
            (),
            ("phase",),
            ("fetch", "https://example.org"),
            ("apply", "T-1"),
            ("resume", "untrusted"),
            ("workflow",),
            ("inherit", "../other"),
        ]:
            self.command(*args, ok=False)
        self.put("scope.json", {"target": "mongodb://invalid", "mode": "baseline"})
        self.command("configure", ok=False)
        self.assertNotIn("mongodb://", self.command("status"))

    def test_cannot_record_fake_measurement_through_notes(self):
        self.put("draft.json", {"claims": [{"kind": "finding", "statement": "Count 768543"}]})
        self.command("validate", ok=False)
        self.command("abandon")
        self.command("step", "extra", ok=False)


if __name__ == "__main__":
    unittest.main()
