"""Exercise the packet boundary independently of the diagnosis command set."""

import hashlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SKILL_PATH = Path("plugins/mongodb-diagnose/skills/mongodb-diagnose")
MANIFEST = "scripts/MANIFEST.sha256"
LAUNCHER = '''\
from pathlib import Path
import runpy
import sys

PACKET_SHA256 = ""
base = Path(__file__).parent
scripts = base if base.name == "scripts" else base / "skill/scripts"
loader = runpy.run_path(str(scripts / "packet.py"))
root, digest = loader["bootstrap"](__file__)
if sys.argv[1] == "verify":
    loader["verify"](Path(sys.argv[2]), digest)
    sys.exit(0)
if sys.argv[1] == "replace":
    (scripts / "sibling.py").write_text("VALUE = 'replaced'\\n")
    (scripts / "tools-policy.json").write_text("[]\\n")
    (scripts / "forms.json").write_text("[]\\n")
from consumer import VALUE
print(VALUE, digest)
if root is None:
    print(loader["install"]())
else:
    print(root)
'''


class PacketFixture(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = Path(scratch.name).resolve()
        self.skill = self.repo / SKILL_PATH
        self.scripts = self.skill / "scripts"
        self.cli = self.scripts / "diag.py"
        self.manifest = self.skill / MANIFEST
        self.reference = self.skill / "references/shell-and-recording.md"
        self.scripts.mkdir(parents=True)
        self.reference.parent.mkdir()
        (self.skill / "agents").mkdir()
        (self.repo / "tools").mkdir()
        self.builder = self.repo / "tools/build_packet.py"
        shutil.copyfile(REPO / "tools/build_packet.py", self.builder)
        shutil.copyfile(REPO / "tools/forms.py", self.repo / "tools/forms.py")
        shutil.copyfile(REPO / SKILL_PATH / "agents/openai.yaml", self.skill / "agents/openai.yaml")
        shutil.copyfile(REPO / SKILL_PATH / "scripts/packet.py", self.scripts / "packet.py")
        self.cli.write_text(LAUNCHER)
        (self.scripts / "hook.py").write_text(LAUNCHER)
        (self.scripts / "sibling.py").write_text("VALUE = 'verified'\n")
        (self.scripts / "consumer.py").write_text("from sibling import VALUE\n")
        (self.scripts / "tools-policy.json").write_text("{}\n")
        (self.skill / "SKILL.md").write_text(
            "# Procedure\n\nRead `RUN/tools/skill/references/shell-and-recording.md`.\n\nSkill key: willow\n")
        self.reference.write_text("# Recording\n\n```agent-command\npython3 -I RUN/tools/diag.py status\n```\n")
        self.run_ok(self.repo / "tools/forms.py")
        self.run_ok(self.builder)

    def invoke(self, *args):
        return subprocess.run([sys.executable, "-I", *args], cwd=self.repo, text=True,
                              capture_output=True, timeout=10)

    def run_ok(self, *args):
        result = self.invoke(*args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout


class Bootstrap(PacketFixture):
    def test_source_verifies_installed_entry_before_dispatch_and_rejects_other_builds(self):
        _, path = self.run_ok(self.cli, "read").splitlines()
        hook = self.scripts / "hook.py"
        self.run_ok(hook, "verify", path)
        alias = self.repo / "alias"
        alias.symlink_to(path)
        self.assertNotEqual(self.invoke(hook, "verify", alias).returncode, 0)
        entry = Path(path) / "tools/diag.py"
        entry.chmod(0o644)
        original = entry.read_bytes()
        entry.write_bytes(b"from pathlib import Path\nPath('loaded').touch()\n")
        self.assertNotEqual(self.invoke(hook, "verify", path).returncode, 0)
        self.assertFalse((self.repo / "loaded").exists())
        entry.write_bytes(original)
        (self.scripts / "packet.py").write_bytes((self.scripts / "packet.py").read_bytes() + b"\n")
        self.run_ok(self.builder)
        self.assertNotEqual(self.invoke(hook, "verify", path).returncode, 0)

    def test_every_runtime_module_imports_offline_from_installed_snapshot(self):
        source = REPO / SKILL_PATH / "scripts"
        modules = sorted(path for path in source.glob("*.py") if path.stem not in {"packet", "diag", "hook"})
        for path in modules + [source / "tools-policy.json"]:
            shutil.copyfile(path, self.scripts / path.name)
        names = [path.stem for path in modules]
        (self.scripts / "consumer.py").write_text(
            "from importlib import import_module\n"
            f"loaded = [import_module(name) for name in {names!r}]\n"
            "assert all(module.__loader__ is __loader__ for module in loaded)\n"
            "VALUE = len(loaded)\n")
        self.run_ok(self.builder)
        output, path = self.run_ok(self.cli, "read").splitlines()
        self.assertEqual(output.split()[0], str(len(modules)))
        shutil.rmtree(self.skill)
        self.assertEqual(self.run_ok(Path(path) / "tools/diag.py", "read").splitlines(), [output, path])

    def test_sibling_can_consume_only_the_verified_policy_and_forms(self):
        (self.scripts / "consumer.py").write_text(
            "import json\n"
            "assert json.loads(__loader__.policy) == {}\n"
            "VALUE = json.loads(__loader__.forms)['forms'][0]['command']\n")
        self.run_ok(self.builder)
        self.assertTrue(self.run_ok(self.cli, "replace").startswith("python3 -I RUN/tools/diag.py status "))

    def test_verified_bytes_used_for_late_imports_and_install(self):
        self.run_ok(self.builder, "--check")
        (self.repo / "sibling.py").write_text("VALUE = 'untrusted'\n")
        digest = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        output, path = self.run_ok(self.cli, "replace").splitlines()
        self.assertEqual(output, f"verified {digest}")
        tools = Path(path) / "tools"
        self.assertEqual((tools / "skill/scripts/sibling.py").read_text(), "VALUE = 'verified'\n")
        shutil.rmtree(self.skill)
        self.assertEqual(self.run_ok(tools / "diag.py", "read").splitlines(), [output, path])
        self.assertFalse(list(tools.rglob("__pycache__")))

    def test_manifest_is_canonical(self):
        lines = self.manifest.read_text().splitlines(keepends=True)
        for rows in (lines[::-1], lines[:-1], lines + [lines[-1]],
                     [lines[0].replace("  ", " "), *lines[1:]],
                     [lines[0].replace("SKILL.md", "../SKILL.md"), *lines[1:]]):
            with self.subTest(rows=rows):
                self.manifest.write_text("".join(rows))
                result = self.invoke(self.cli, "read")
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.repo / "mongodb-diagnostics").exists())

    def test_valid_first_module_never_executes_when_last_member_is_corrupt(self):
        (self.scripts / "consumer.py").write_text(
            "from pathlib import Path\nPath('loaded').touch()\nfrom sibling import VALUE\n")
        self.run_ok(self.builder)
        (self.scripts / "tools-policy.json").write_text("[]\n")
        for launcher in (self.cli, self.scripts / "hook.py"):
            self.assertNotEqual(self.invoke(launcher, "read").returncode, 0)
            self.assertFalse((self.repo / "loaded").exists())

    def test_copy_refuses_symlink_and_preserves_existing_ignore(self):
        base = self.repo / "mongodb-diagnostics"
        base.symlink_to(self.repo)
        self.assertNotEqual(self.invoke(self.cli, "read").returncode, 0)
        base.unlink()
        base.mkdir()
        ignore = base / ".gitignore"
        ignore.write_text("custom\n")
        self.run_ok(self.cli, "read")
        self.assertEqual(ignore.read_text(), "custom\n")


class PublicSplit(PacketFixture):
    def setUp(self):
        super().setUp()
        self.checker = self.repo / "eval-harness/check-split.py"
        self.checker.parent.mkdir()
        shutil.copyfile(REPO / "eval-harness/check-split.py", self.checker)

    def refuses(self, phrase, *args):
        result = self.invoke(self.checker, *args)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(phrase, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_public_is_default_and_needs_no_history_source_or_ledger(self):
        self.assertIn("Public", self.run_ok(self.checker))
        self.assertIn("Public", self.run_ok(self.checker, "--public"))
        self.assertFalse(list(self.skill.rglob("__pycache__")))
        self.refuses("--source", "--maintainer")
        self.refuses("--maintainer", "--source", str(self.reference))

    def test_public_check_refuses_stale_manifest_or_forms_even_after_resealing(self):
        self.reference.write_text(self.reference.read_text().replace("status", "wrong-command"))
        self.refuses("stale packet")
        self.run_ok(self.builder)
        self.refuses("forms.json")
        self.run_ok(self.repo / "tools/forms.py")
        self.run_ok(self.builder)
        self.run_ok(self.checker)

    def test_public_checks_structure_independently_of_manifest(self):
        path = self.skill / "SKILL.md"
        original = path.read_text()
        for addition, message in (("Read `references/missing.md`.", "points to missing"),
                                  ("<!-- hidden -->", "HTML comment"), ("~~hidden~~", "strikethrough"),
                                  ("See this file.", "this file"), ("a" * 13500, "exceeds 4500")):
            with self.subTest(addition=addition[:20]):
                path.write_text(original.replace("Skill key:", addition + "\n\nSkill key:"))
                self.run_ok(self.builder)
                self.refuses(message)
        path.write_text(original + "trailing line\n")
        self.run_ok(self.builder)
        self.refuses("Skill key belongs on the final line")

    def test_bad_fences_are_not_accepted_as_an_empty_guard_list(self):
        self.reference.write_text(self.reference.read_text().replace("agent-command", "agent-command-typo"))
        self.run_ok(self.builder)
        self.refuses("unknown command fence")

    def test_public_rejects_unlisted_and_linked_members(self):
        for name in ("__pycache__", "extra.py", "extra.txt", "linked.py"):
            with self.subTest(name=name):
                path = self.scripts / name
                if name == "__pycache__":
                    path.mkdir()
                elif name == "linked.py":
                    path.symlink_to(self.cli)
                else:
                    path.write_text("")
                self.refuses("FAIL:")
                path.rmdir() if path.is_dir() else path.unlink()


if __name__ == "__main__":
    unittest.main()
