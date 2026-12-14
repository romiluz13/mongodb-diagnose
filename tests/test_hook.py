import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPOSITORY = Path(__file__).resolve().parents[1]
PLUGIN = REPOSITORY / "plugins/mongodb-diagnose"
SKILL = PLUGIN / "skills/mongodb-diagnose"
HELPER = SKILL / "scripts/diag.py"


class FormsCLI(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=REPOSITORY / "tests")
        self.addCleanup(scratch.cleanup)
        self.workspace = Path(scratch.name)
        self.refs = self.workspace / "references"
        self.refs.mkdir()
        self.output = self.workspace / "forms.json"

    def run_forms(self):
        return subprocess.run(
            [
                sys.executable,
                "-I",
                str(REPOSITORY / "tools/forms.py"),
                "--references",
                str(self.refs),
                "--output",
                str(self.output),
            ],
            cwd=self.workspace,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def test_forms_extracts_only_guarded_markers_in_stable_file_order(self):
        (self.refs / "b.md").write_text(
            "# B\n\n```agent-command\nls mongodb-diagnostics\n```\n",
            encoding="utf-8",
        )
        (self.refs / "a.md").write_text(
            "# A\n\n```agent-command-hookless\npython3 -c 'print(1)'\n```\n"
            "\n~~~text\n```agent-command\nexample only\n```\n~~~\n"
            "\n```sh\noperator fixture\n```\n"
            "\n```agent-command\ndate -u +%FT%TZ\n```\n",
            encoding="utf-8",
        )
        result = self.run_forms()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        before = self.output.read_bytes()
        self.assertEqual(
            json.loads(before)["forms"],
            [
                {"command": "date -u +%FT%TZ", "source": "a.md:18"},
                {"command": "ls mongodb-diagnostics", "source": "b.md:4"},
            ],
        )
        result = self.run_forms()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.output.read_bytes(), before)

    def test_forms_refuses_an_unterminated_guarded_fence(self):
        (self.refs / "a.md").write_text("```agent-command\nls mongodb-diagnostics\n", encoding="utf-8")
        result = self.run_forms()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("unterminated fence", result.stderr)
        self.assertFalse(self.output.exists())

    def test_task54_k8_shipped_forms_match_generator(self):
        result = subprocess.run(
            [sys.executable, "-I", str(REPOSITORY / "tools/forms.py"), "--output", str(self.output)],
            cwd=REPOSITORY,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.output.read_bytes(), (SKILL / "scripts/forms.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
