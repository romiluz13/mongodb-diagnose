"""End-to-end checks for source and installed packets under isolated Python."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SKILL = REPO / "plugins/mongodb-diagnose/skills/mongodb-diagnose"
MANIFEST = "scripts/MANIFEST.sha256"


class PacketCLI(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name).resolve()
        self.skill = self.work / "source skill"
        shutil.copytree(SKILL, self.skill)
        self.cli = self.skill / "scripts/diag.py"
        self.marker = self.work / "loaded"
        self.effect = f"from pathlib import Path\nPath({str(self.marker)!r}).touch()\n".encode()

    def invoke(self, entry, *args):
        return subprocess.run(
            [sys.executable, "-I", str(entry), *args],
            capture_output=True, text=True, cwd=self.work, timeout=10,
        )

    def install(self):
        result = self.invoke(self.cli, "install")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return Path(result.stdout.strip()) / "tools"

    def refused(self, entry, *args):
        published = set(self.work.glob("mongodb-diagnostics/*/tools"))
        result = self.invoke(entry, *args)
        self.assertFalse(self.marker.exists(), "ran a sibling before checking the entire packet")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(published, set(self.work.glob("mongodb-diagnostics/*/tools")))

    def test_installed_packet_is_exact_read_only_and_independent(self):
        tools = self.install()
        expected = {}
        for line in (self.skill / MANIFEST).read_text().splitlines():
            digest, name = line.split("  ")
            expected["diag.py" if name == "scripts/diag.py" else "skill/" + name] = digest
        expected["skill/" + MANIFEST] = hashlib.sha256((self.skill / MANIFEST).read_bytes()).hexdigest()
        self.assertIn("skill/scripts/packet.py", expected)
        self.assertEqual({path.relative_to(tools).as_posix() for path in tools.rglob("*") if path.is_file()},
                         expected.keys())
        for name, digest in expected.items():
            path = tools / name
            self.assertEqual(path.stat().st_mode & 0o222, 0, name)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest, name)
        shutil.rmtree(self.skill)
        (self.work / "packet.py").write_bytes(self.effect)
        phase = next((tools / "skill/references").glob("phase-0a-*.md"))
        key = phase.read_text().splitlines()[-1].split(": ")[1]
        result = self.invoke(tools / "diag.py", "phase", "0", key)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.marker.exists())
        self.assertFalse(list(tools.rglob("__pycache__")))

    def test_unexpected_source_and_installed_members_are_rejected(self):
        tools = self.install()
        for root, entry, command in ((self.skill, self.cli, "install"),
                                     (tools / "skill", tools / "diag.py", "status")):
            for name in ("scripts/extra.py", "scripts/stale.pyc", "scripts/__pycache__", "references/extra.txt"):
                with self.subTest(root=root, name=name):
                    path = root / name
                    if path.suffix:
                        path.write_bytes(self.effect)
                    else:
                        path.mkdir()
                    try:
                        self.refused(entry, command)
                    finally:
                        path.unlink() if path.suffix else path.rmdir()

    def test_tampered_loader_never_runs(self):
        tools = self.install()
        for root, entry, command in ((self.skill, self.cli, "install"),
                                     (tools / "skill", tools / "diag.py", "status")):
            with self.subTest(root=root):
                loader = root / "scripts/packet.py"
                loader.chmod(0o644)
                loader.write_bytes(self.effect)
                self.refused(entry, command)

    def test_source_hook_denies_before_importing_any_damaged_module(self):
        scripts = self.skill / "scripts"
        for name in ("host.py", "packet.py"):
            with self.subTest(module=name):
                module = scripts / name
                data = module.read_bytes()
                try:
                    module.write_bytes(self.effect)
                    result = subprocess.run(
                        [sys.executable, "-I", str(scripts / "hook.py")], cwd=self.work,
                        input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"}),
                        capture_output=True, text=True, timeout=10,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
                    self.assertFalse(self.marker.exists())
                finally:
                    module.write_bytes(data)

    def test_installed_packet_rejects_links_and_extra_top_level_files(self):
        tools = self.install()
        extra = tools / "other.py"
        extra.write_bytes(self.effect)
        self.refused(tools / "diag.py", "status")
        extra.unlink()
        scripts = tools / "skill/scripts"
        outside = self.work / "other scripts"
        scripts.rename(outside)
        scripts.symlink_to(outside)
        self.refused(tools / "diag.py", "status")

    def test_same_bytes_behind_links_are_not_accepted(self):
        path = self.skill / "scripts/packet.py"
        outside = self.work / "external.py"
        path.rename(outside)
        for kind in ("symlink_to", "hardlink_to"):
            with self.subTest(kind=kind):
                getattr(path, kind)(outside)
                self.refused(self.cli, "install")
                path.unlink()

    def build(self, *args, success=True):
        result = self.invoke(REPO / "tools/build_packet.py", "--skill", str(self.skill), *args)
        self.assertEqual(result.returncode, 0 if success else 1, result.stdout + result.stderr)
        return result

    def test_deterministic_builder_and_non_mutating_check(self):
        self.build("--check")
        scripts = self.skill / "scripts"
        before = {path: path.read_bytes() for path in scripts.iterdir()}
        self.build()
        self.assertEqual(before, {path: path.read_bytes() for path in scripts.iterdir()})
        extra = scripts / "new_runtime.py"
        extra.write_bytes(self.effect)
        self.build("--check", success=False)
        self.assertEqual(before, {path: path.read_bytes() for path in before})
        self.build()
        self.build("--check")
        self.assertFalse(self.marker.exists())
        lines = (self.skill / MANIFEST).read_text().splitlines()
        names = [line.split("  ")[1] for line in lines]
        self.assertEqual(names, sorted(set(names)))
        self.assertIn("scripts/new_runtime.py", names)
        self.assertIn("scripts/tools-policy.json", names)
        for script in ("packet.py", "diag.py", "hook.py", "MANIFEST.sha256"):
            self.assertNotEqual(before[scripts / script], (scripts / script).read_bytes(), script)

    def test_rehashing_tampered_module_in_manifest_does_not_authorize_it(self):
        scripts = self.skill / "scripts"
        extra = scripts / "new_runtime.py"
        extra.write_text("VALUE = 1\n")
        self.build()
        tools = self.install()
        for root, entry, command in ((self.skill, self.cli, "install"),
                                     (tools / "skill", tools / "diag.py", "status")):
            with self.subTest(root=root):
                module = root / "scripts/new_runtime.py"
                manifest = root / MANIFEST
                old = hashlib.sha256(module.read_bytes()).hexdigest()
                module.chmod(0o644)
                module.write_bytes(self.effect)
                self.refused(entry, command)
                manifest.chmod(0o644)
                manifest.write_text(manifest.read_text().replace(old, hashlib.sha256(self.effect).hexdigest()))
                self.refused(entry, command)

    def test_builder_rejects_unexpected_and_linked_files_even_when_writing(self):
        scripts = self.skill / "scripts"
        for name in ("__pycache__", "extra.txt", "bad-name.py", "json.py", "linked.py"):
            with self.subTest(name=name):
                path = scripts / name
                if name == "__pycache__":
                    path.mkdir()
                elif name == "linked.py":
                    path.symlink_to(self.cli)
                else:
                    path.write_text("")
                self.build(success=False)
                path.rmdir() if path.is_dir() else path.unlink()


if __name__ == "__main__":
    unittest.main()
