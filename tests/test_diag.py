import ast
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from textwrap import dedent

REPO = Path(__file__).resolve().parents[1]
HELPER = REPO / "plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts/diag.py"
PACKET_FILES = {
    "SKILL.md": "# mongodb-diagnose\n\n## Rules\n\nKeep fixture evidence.\n\n## Start\n\nSkill key: fern\n",
    "references/phase-0a-folder-and-barrier.md": "# Phase 0a\n\nPhase key: alder\n",
    "references/phase-0b-gate-and-intake.md": "# Phase 0b\n\nPhase key: alder\n",
    "references/phase-1-application.md": "# Phase 1\n\nPhase key: birch\n",
    "references/phase-2-deployment.md": "# Phase 2\n\nPhase key: cedar\n",
    "references/shell-and-recording.md": "# Recording\n",
    "scripts/forms.json": '{"forms": []}\n',
}


class HelperSourceContract(unittest.TestCase):
    def test_source_limits_file_access_and_curl_to_the_guarded_sites(self):
        tree = ast.parse(HELPER.read_text(encoding="utf-8"))
        self.assertCountEqual(
            [ast.unparse(node) for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))],
            ["import datetime", "import html", "import json", "import re", "import subprocess", "import sys",
             "from fcntl import LOCK_EX, flock", "from hashlib import sha256", "from ipaddress import IPv6Address",
             "from pathlib import Path"],
        )
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                self.assertNotIn(node.id, {"eval", "exec", "compile", "__import__", "open"})
            if isinstance(node, ast.Attribute):
                self.assertNotIn(node.attr, {"environ", "environb", "getenv", "getenvb", "eval", "exec"})
            if isinstance(node, ast.keyword):
                self.assertNotEqual(node.arg, "shell")

        file_methods = {"open", "read", "readline", "readlines", "read_text", "read_bytes", "write", "writelines",
                        "write_text", "write_bytes", "mkdir", "chmod", "unlink", "rename", "touch", "rmdir",
                        "symlink_to", "hardlink_to"}
        actual = Counter()
        subprocess_calls = []
        for statement in tree.body:
            owner = statement.name if isinstance(statement, ast.FunctionDef) else "<module>"
            for node in ast.walk(statement):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                method = node.func.attr
                if method in file_methods or (method == "replace" and len(node.args) == 1):
                    actual[owner, ast.unparse(node.func)] += 1
                if ast.unparse(node.func.value) == "subprocess":
                    subprocess_calls.append((owner, ast.unparse(node)))

        self.assertEqual(actual, Counter([
            ("read", "p.read_text"), ("write", "p.parent.mkdir"), ("write", "p.open"), ("write", "f.write"),
            ("require_packet", "local_file(ROOT, 'tools/' + packet_destination(MANIFEST)).read_bytes"),
            ("require_packet", "local_file(ROOT, 'tools/' + packet_destination(name)).read_bytes"),
            ("cmd_install", "local_file(source.parent, MANIFEST).read_bytes"),
            ("cmd_install", "local_file(source.parent, name).read_bytes"),
            ("cmd_install", "base.mkdir"), ("cmd_install", "run.mkdir"), ("cmd_install", "incoming.mkdir"),
            ("cmd_install", "destination.parent.mkdir"), ("cmd_install", "destination.write_bytes"),
            ("cmd_install", "destination.chmod"), ("cmd_install", "pinned_manifest.write_bytes"),
            ("cmd_install", "pinned_manifest.chmod"), ("cmd_install", "(run / 'SKILL-SOURCE').write_text"),
            ("cmd_install", "(base / '.gitignore').open"), ("cmd_install", "ignore.write"),
            ("cmd_abandon", "path.rename"),
            ("cmd_connection", "path.open"),
            ("connection_admissions", "local_file(ROOT, CONNECTION_CALLS).read_text"),
            ("cmd_install", "incoming.rename"), ("cmd_resume", "consumed.parent.mkdir"),
            ("cmd_resume", "inside('RESUME-REQUIRED').rename"), ("sibling_targets", "validation.open"),
            ("source_snapshot", "file.read_bytes"),
            ("atomic_run_write", "inside(incoming).replace"), ("cmd_step", "inside(directory).mkdir"),
            ("cmd_fetch", "inside('research/pages/_incoming').unlink"),
            ("cmd_fetch", "inside('research/pages/_incoming').unlink"),
            ("cmd_fetch", "tmp.unlink"), ("cmd_fetch", "tmp.read_text"),
            ("cmd_fetch", "tmp.replace"), ("cmd_fetch", "tmp.replace"),
            ("validated_inherited_evidence", "local_file(path, 'VALIDATION.md').read_bytes"),
            ("validated_inherited_evidence", "local_file(path, rel).read_bytes"),
            ("cmd_validate", "inside('INHERITED-EVIDENCE.md').unlink"),
        ]))
        self.assertEqual(subprocess_calls, [
            ("request", "subprocess.run(cmd, capture_output=True, text=True, errors='replace')"),
        ])

        functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
        guarded_bindings = {
            "read": ["p = inside(rel)"],
            "write": ["p = inside(rel)"],
            "sibling_targets": ["validation = local_file(path, 'VALIDATION.md')", "path = sibling(candidate.name)"],
            "source_snapshot": ["file = local_file(path, name)"],
            "cmd_connection": ["path = local_file(ROOT, '.hook/decision-lock')"],
            "request": ["tmp = inside('research/pages/_incoming')"],
            "cmd_fetch": ["tmp, n = (inside('research/pages/_incoming'), len(rows('research/SOURCES.md', 'D')) + 1)"],
        }
        for owner, bindings in guarded_bindings.items():
            assignments = {ast.dump(node) for node in ast.walk(functions[owner]) if isinstance(node, ast.Assign)}
            for binding in bindings:
                self.assertIn(ast.dump(ast.parse(binding).body[0]), assignments, binding)
        curl = next(node.value for node in ast.walk(functions["request"])
                    if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "cmd")
        self.assertEqual([ast.literal_eval(arg) for arg in curl.elts[:8]],
                         ["curl", "-q", "-sS", "--proto", "=https", "--max-time", "30", "--max-filesize"])
        self.assertEqual([ast.unparse(arg) for arg in curl.elts[8:]],
                         ["str(MAX_BYTES)", "'-o'", "str(tmp)", "'-w'", "'%{http_code} %{redirect_url}'",
                          "allowed(url)"])
        cap = next(node.value for node in tree.body
                   if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "MAX_BYTES")
        self.assertEqual(ast.literal_eval(cap), 12_000_000)


class HelperCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=REPO / "tests")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.skill = self.work / "skill"
        self.project = self.work / "project"
        self.project.mkdir()
        for name, text in PACKET_FILES.items():
            file = self.skill / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8")
        self.source = self.skill / "scripts/diag.py"
        shutil.copyfile(HELPER, self.source)
        self.manifest = self.skill / "scripts/MANIFEST.sha256"
        self.manifest.write_text(
            "".join(
                f"{hashlib.sha256((self.skill / name).read_bytes()).hexdigest()}  {name}\n"
                for name in sorted([*PACKET_FILES, "scripts/diag.py"])
            ),
            encoding="utf-8",
        )
        self.runs = self.project / "mongodb-diagnostics"
        self.curl_bin = self.work / "curl-bin"
        self.curl_bin.mkdir()
        self.curl_fixture = self.work / "curl-responses.json"
        self.stub_curl({})

    def call(self, helper, *args):
        return subprocess.run(
            [sys.executable, "-I", str(helper), *args],
            cwd=self.project, capture_output=True, text=True, timeout=10,
            env={"PATH": str(self.curl_bin)},
        )

    def stub_curl(self, responses):
        self.curl_fixture.write_text(json.dumps(responses))
        executable = self.curl_bin / "curl"
        executable.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\nfrom pathlib import Path\n"
            f"responses = json.loads(Path({str(self.curl_fixture)!r}).read_text())\n"
            "url = sys.argv[-1]\n"
            "output = Path(sys.argv[sys.argv.index('-o') + 1])\n"
            "with (output.parent.parent / 'requests.log').open('a') as log:\n"
            "    log.write(url + '\\n')\n"
            "status, redirect, body = responses.get(url, ['404', '', ''])\n"
            "output.write_text(body)\n"
            "print(status + ' ' + redirect)\n"
        )
        executable.chmod(0o755)

    def ok(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def refused(self, result, phrase):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(phrase, result.stdout + result.stderr)

    def install(self):
        path = Path(self.ok(self.call(self.source, "install")).strip())
        return path if path.is_absolute() else self.project / path

    def test_install_publishes_only_complete_read_only_packet(self):
        run = self.install()
        self.assertEqual(run.parent, self.runs)
        self.assertRegex(run.name, r"^\d{8}T\d{6}Z$")
        self.assertFalse((run / ".tools-incoming").exists())
        self.assertFalse((run / "VALIDATION.md").exists())
        self.assertEqual((self.runs / ".gitignore").read_text(), "*\n")
        expected = {"diag.py": self.source, "skill/scripts/MANIFEST.sha256": self.manifest}
        expected.update({f"skill/{name}": self.skill / name for name in PACKET_FILES})
        actual = {str(p.relative_to(run / "tools")) for p in (run / "tools").rglob("*") if p.is_file()}
        self.assertEqual(actual, set(expected))
        for name, source in expected.items():
            installed = run / "tools" / name
            self.assertEqual(installed.read_bytes(), source.read_bytes())
            self.assertEqual(installed.stat().st_mode & 0o222, 0)

    def test_install_from_same_packet_leaves_existing_run_and_partial_copy_alone(self):
        first = self.install()
        (first / "notes.md").write_text("Keep this.\n")
        partial = self.runs / "20000101T000000Z"
        (partial / ".tools-incoming").mkdir(parents=True)
        (partial / ".tools-incoming/diag.py").write_text("partial copy\n")
        second = self.install()
        self.assertNotEqual(second, first)
        self.assertEqual((first / "notes.md").read_text(), "Keep this.\n")
        self.assertEqual((partial / ".tools-incoming/diag.py").read_text(), "partial copy\n")
        self.assertEqual(
            (second / "tools/skill/scripts/MANIFEST.sha256").read_bytes(), self.manifest.read_bytes()
        )

    def test_install_refuses_changed_bytes_and_partial_source(self):
        with self.subTest("changed bytes"):
            (self.skill / "scripts/forms.json").write_text('{"changed": true}\n')
            self.refused(self.call(self.source, "install"), "forms.json")
        with self.subTest("missing file"):
            (self.skill / "scripts/forms.json").unlink()
            self.refused(self.call(self.source, "install"), "forms.json")
        self.assertEqual(list(self.runs.glob("*/tools")), [])
        self.assertEqual(list(self.runs.glob("*/VALIDATION.md")), [])

    def test_install_refuses_manifest_escape(self):
        with self.manifest.open("a", encoding="utf-8") as handle:
            handle.write("0" * 64 + "  ../outside.md\n")
        self.refused(self.call(self.source, "install"), "outside.md")
        self.assertEqual(list(self.runs.glob("*/tools")), [])

    def test_install_keeps_existing_ignore_file_and_dangling_link(self):
        self.runs.mkdir()
        ignore = self.runs / ".gitignore"
        ignore.write_text("custom\n")
        self.install()
        self.assertEqual(ignore.read_text(), "custom\n")
        ignore.unlink()
        ignore.symlink_to(self.project / "absent")
        self.install()
        self.assertTrue(ignore.is_symlink())
        self.assertFalse((self.project / "absent").exists())

    def test_install_takes_no_path(self):
        self.refused(self.call(self.source, "install", "elsewhere"), "usage: install")
        self.assertEqual(list(self.project.iterdir()), [])

    def test_phase_requires_last_line_key_of_the_requested_phase(self):
        run = self.install()
        cli = run / "tools/diag.py"
        self.refused(self.call(cli, "phase", "0", "birch"), "Phase key")
        self.refused(self.call(cli, "phase", "7", "alder"), "usage: phase")
        self.assertIn("Phase 0 opened", self.ok(self.call(cli, "phase", "0", "alder")))
        self.assertFalse((run / "VALIDATION.md").exists())

    def test_phase_cannot_skip_preflight(self):
        run = self.install()
        cli = run / "tools/diag.py"
        self.ok(self.call(cli, "phase", "0", "alder"))
        self.refused(self.call(cli, "phase", "1", "birch"), "Phase 0 gate")

    def test_phase_one_requires_a_passing_preflight_after_failed_validation(self):
        run, cli = self.start()
        self.append(run, "evidence/E-1.md", "\nno calls\n")
        self.refused(self.call(cli, "validate", "--phase", "0"), "PHASE 0 not passed")
        self.refused(self.call(cli, "phase", "1", "birch"), "Phase 0 gate must pass")
        self.assertTrue((run / "PHASE.md").read_text().startswith("Phase: 0\n"))

    def test_phase_opens_after_the_previous_gate_ran_and_failed(self):
        run, cli = self.start()
        self.append(run, "VALIDATION.md", "PHASE 0 passed at 2026-11-19T20:55:00Z: 0 failed\n")
        self.ok(self.call(cli, "phase", "1", "birch"))
        self.refused(self.call(cli, "phase", "2", "cedar"), "Phase 1 gate")
        for _ in range(3):
            self.refused(self.call(cli, "validate", "--phase", "1"), "PHASE 1 not passed")
        self.assertIn("Phase 2 opened", self.ok(self.call(cli, "phase", "2", "cedar")))
        status = self.ok(self.call(cli, "status"))
        self.assertIn("Active phase: 2", status)
        self.assertIn("1 not passed", status)

    def start(self):
        run = self.install()
        cli = run / "tools/diag.py"
        self.ok(self.call(cli, "phase", "0", "alder"))
        self.ok(self.call(cli, "step", "Preflight of skills and tools"))
        return run, cli

    def test_step_requires_open_phase_and_binds_first_step_to_packet(self):
        run = self.install()
        cli = run / "tools/diag.py"
        self.refused(self.call(cli, "step", "Preflight"), "Open a phase")
        self.assertFalse((run / "STATE.md").exists())
        self.assertFalse((run / "VALIDATION.md").exists())
        self.ok(self.call(cli, "phase", "0", "alder"))
        ignore = self.runs / ".gitignore"
        ignore.unlink()
        out = self.ok(self.call(cli, "step", "Preflight"))
        self.assertIn("E-1 opened", out)
        self.assertFalse(ignore.exists())
        self.assertTrue(all((run / name).exists() for name in ("INDEX.md", "evidence/E-1.md", "VALIDATION.md")))
        packet = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        self.assertIn(f"Packet: {packet}\n", (run / "STATE.md").read_text())
        self.assertIn(f"Skill: {self.skill / 'SKILL.md'}\n", (run / "STATE.md").read_text())

    def test_step_holds_until_interrupted_count_is_recorded(self):
        run = self.install()
        cli = run / "tools/diag.py"
        self.ok(self.call(cli, "phase", "0", "alder"))
        self.ok(self.call(cli, "step", "count shop.orders", "--plan", "count", "shop.orders", "count"))
        step = run / "evidence/E-1.md"
        self.assertIn("result not kept", self.ok(self.call(cli, "status")))
        with step.open("a") as stream:
            stream.write("\ninterrupted: not known\n")
        self.refused(self.call(cli, "step", "Read the catalogue"), "result not kept")
        with step.open("a") as stream:
            stream.write("CALL: count | shop.orders | total | result not kept\n")
        self.assertIn("E-2 opened", self.ok(self.call(cli, "step", "Read the catalogue")))

    def test_step_refuses_while_newest_recovery_checklist_is_pending(self):
        run, cli = self.start()
        step = run / "evidence/E-1.md"
        with step.open("a") as stream:
            stream.write("\nno calls\n")
        (run / "RESUME-REQUIRED").write_text("native-2\n2026-11-19T20:55:00Z\n")
        self.refused(self.call(cli, "step", "Read the catalogue"), "checklist")
        self.assertFalse((run / "evidence/E-2.md").exists())

    def test_rules_print_from_pinned_heading_and_once_on_step_after_recovery(self):
        run, cli = self.start()
        status = self.ok(self.call(cli, "status"))
        self.assertIn("Keep fixture evidence.", status)
        self.assertNotIn("Skill key:", status)
        self.assertNotIn("## Start", status)
        with (run / "evidence/E-1.md").open("a") as stream:
            stream.write("\nno calls\n")
        with (run / "VALIDATION.md").open("a") as stream:
            stream.write("RECOVERY identity-pending native-2\nIDENTITY ok native-2 fixture:27017\n")
        first = self.ok(self.call(cli, "step", "Read the catalogue"))
        self.assertIn("Keep fixture evidence.", first)
        with (run / "evidence/E-2.md").open("a") as stream:
            stream.write("\nno calls\n")
        following = self.ok(self.call(cli, "step", "Read the index list"))
        self.assertNotIn("Keep fixture evidence.", following)
        self.assertIn("tools/skill/SKILL.md", following)
        self.assertIn("phase-0a-folder-and-barrier.md", following)
        self.assertIn("run status before any call: R8", following)

    def test_abandon_closes_failed_final_even_with_broken_packet(self):
        run, cli = self.start()
        validation = run / "VALIDATION.md"
        with validation.open("a") as stream:
            stream.write("FINAL at 2026-11-19T20:55:00Z: 1 failed\nValidation: 1 failed\n\n")
        (run / "tools/skill/scripts/forms.json").unlink()
        out = self.ok(self.call(cli, "abandon"))
        self.assertIn("FINAL abandoned", out)
        self.assertTrue(validation.read_text().endswith("FINAL abandoned\n"))
        before = validation.read_bytes()
        self.ok(self.call(cli, "abandon"))
        self.assertEqual(validation.read_bytes(), before)

    def test_abandon_keeps_an_operator_closed_run_unchanged(self):
        run, cli = self.start()
        validation = run / "VALIDATION.md"
        with validation.open("a") as stream:
            stream.write("FINAL abandoned by the operator\n")
        before = validation.read_bytes()
        self.ok(self.call(cli, "abandon"))
        self.assertEqual(validation.read_bytes(), before)

    def test_packet_recheck_refuses_changed_member_without_changes(self):
        run, cli = self.start()
        forms = run / "tools/skill/scripts/forms.json"
        forms.chmod(0o644)
        forms.write_text('{"changed": true}\n')
        before = {p: p.read_bytes() for p in run.rglob("*") if p.is_file()}
        for args in (("status",), ("step", "New evidence")):
            with self.subTest(args=args):
                self.refused(self.call(cli, *args), "start a new run")
        self.assertEqual({p: p.read_bytes() for p in run.rglob("*") if p.is_file()}, before)

    def test_packet_recheck_refuses_replaced_manifest_matched_to_edited_file(self):
        run, cli = self.start()
        forms = run / "tools/skill/scripts/forms.json"
        forms.chmod(0o644)
        before = hashlib.sha256(forms.read_bytes()).hexdigest()
        forms.write_text('{"changed": true}\n')
        after = hashlib.sha256(forms.read_bytes()).hexdigest()
        manifest = run / "tools/skill/scripts/MANIFEST.sha256"
        manifest.chmod(0o644)
        manifest.write_text(manifest.read_text().replace(before, after))
        self.refused(self.call(cli, "status"), "start a new run")

    def checklist(self, run, event, **changes):
        values = {
            "Recovery": event,
            "Run": str(run),
            "Packet": hashlib.sha256(self.manifest.read_bytes()).hexdigest(),
            "Phase": "0",
            "Step": "E-1",
            "Calls recorded": "no",
            "Target": "not recorded",
            "Uncertain requests": "none",
            "Approvals": "none",
            "Next action": "Finish preflight",
            "Skill key": "fern",
            "Phase key": "alder",
        }
        values.update(changes)
        (run / "RESUME.md").write_text(
            "# Resume\n\n" + "".join(f"{name}: {value}\n" for name, value in values.items())
        )

    def test_resume_rejects_old_checklist_and_requires_packet_and_keys(self):
        run, cli = self.start()
        marker = run / "RESUME-REQUIRED"
        marker.write_text("native-3\n2026-11-19T20:55:00Z\n")
        self.assertIn("native-3", self.ok(self.call(cli, "status")))
        self.assertIn("RECOVERY checklist-pending native-3", (run / "VALIDATION.md").read_text())
        for value, wrong in (("Recovery", "native-2"), ("Phase key", "birch"), ("Step", "E-2"),
                             ("Packet", "0" * 64), ("Run", "/wrong"), ("Calls recorded", "yes")):
            with self.subTest(value=value):
                self.checklist(run, "native-3", **{value: wrong})
                self.refused(self.call(cli, "resume"), value)
                self.assertTrue(marker.is_file())
        self.checklist(run, "native-3")
        self.ok(self.call(cli, "resume"))
        self.assertFalse(marker.exists())
        self.assertTrue((run / ".hook/consumed-native-3").is_file())
        self.assertIn("RECOVERY identity-pending native-3", (run / "VALIDATION.md").read_text())
        self.refused(self.call(cli, "step", "Next"), "identity")

    def test_resume_retries_only_current_partial_marker_consumption(self):
        run, cli = self.start()
        validation = run / "VALIDATION.md"
        self.checklist(run, "native-2")
        marker = run / "RESUME-REQUIRED"
        marker.write_text("native-2\n2026-11-19T20:55:00Z\n")
        with validation.open("a") as handle:
            handle.write("RECOVERY identity-pending native-2\n")
        self.refused(self.call(cli, "step", "Next"), "identity")
        self.ok(self.call(cli, "resume"))
        self.assertEqual(validation.read_text().count("RECOVERY identity-pending native-2"), 1)
        marker.write_text("native-3\n2026-11-19T20:56:00Z\n")
        self.refused(self.call(cli, "resume"), "Recovery")
        self.assertTrue(marker.read_text().startswith("native-3"))

    def test_resume_refuses_a_reused_native_id_after_restoration(self):
        run, cli = self.start()
        self.target(run, "central:27017")
        self.append(run, "evidence/E-1.md", "\nno calls\n")
        marker = run / "RESUME-REQUIRED"
        marker.write_text("native-1\n2026-11-19T21:00:00Z\n")
        self.assertIn("native-1 hold", self.ok(self.call(cli, "status")))
        self.checklist(run, "native-1", Target="central:27017")
        self.ok(self.call(cli, "resume"))
        self.ok(self.call(cli, "identity", "central:27017"))
        self.ok(self.call(cli, "step", "Next"))
        self.append(run, "evidence/E-2.md", "\nno calls\n")
        marker.write_text("native-1\n2026-11-19T21:05:00Z\n")
        before = (run / "VALIDATION.md").read_bytes()
        for args in (("status",), ("resume",), ("identity", "central:27017"), ("step", "Next")):
            with self.subTest(command=args[0]):
                self.refused(self.call(cli, *args), "tell the human")
        self.assertEqual((run / "VALIDATION.md").read_bytes(), before)
        self.assertTrue(marker.is_file())
        self.assertFalse((run / "evidence/E-3.md").exists())

    def test_resume_refuses_a_native_id_below_a_recorded_or_consumed_id(self):
        run, cli = self.start()
        marker = run / "RESUME-REQUIRED"
        marker.write_text("native-1\n2026-11-19T21:05:00Z\n")
        (run / ".hook").mkdir()
        (run / ".hook/consumed-native-2").write_text("native-2\n")
        self.refused(self.call(cli, "status"), "tell the human")
        (run / ".hook/consumed-native-2").unlink()
        self.append(run, "VALIDATION.md", "RECOVERY checklist-pending manual-2\n")
        self.refused(self.call(cli, "status"), "tell the human")
        self.assertTrue(marker.is_file())

    def test_resume_manual_uses_counter_and_refuses_bad_run_packet(self):
        run, cli = self.start()
        (run / ".hook").mkdir()
        (run / ".hook/consumed-native-4").write_text("native-4\n")
        self.assertIn("manual-5", self.ok(self.call(cli, "resume", "--begin")))
        self.assertIn("RECOVERY checklist-pending manual-5", (run / "VALIDATION.md").read_text())
        self.refused(self.call(cli, "resume", "--begin"), "manual-5")
        self.checklist(run, "manual-5")
        forms = run / "tools/skill/scripts/forms.json"
        forms.unlink()
        self.refused(self.call(cli, "resume"), "start a new run")
        forms.write_text(PACKET_FILES["scripts/forms.json"])
        self.ok(self.call(cli, "resume"))
        self.assertFalse((run / "RESUME-REQUIRED").exists())
        self.refused(self.call(cli, "step", "Next"), "identity")

    def append(self, run, name, text):
        with (run / name).open("a", encoding="utf-8") as handle:
            handle.write(text)

    def target(self, run, target):
        state = run / "STATE.md"
        state.write_text(re.sub(r"^Target:.*$", f"Target: {target}", state.read_text(), flags=re.M))

    def pending_identity(self, run, event):
        self.append(run, "VALIDATION.md", f"RECOVERY identity-pending {event}\n")
        self.append(run, "evidence/E-1.md", "\nno calls\n")

    def test_identity_restores_current_host_and_superseding_event_holds(self):
        run, cli = self.start()
        self.target(run, "mcp server mongodb, host central:27017, databases shop")
        self.pending_identity(run, "manual-1")
        self.ok(self.call(cli, "identity", "central:27017"))
        self.assertIn("IDENTITY ok manual-1 central:27017", (run / "VALIDATION.md").read_text())
        (run / "RESUME-REQUIRED").write_text("native-2\n2026-11-19T20:58:00Z\n")
        self.refused(self.call(cli, "identity", "central:27017"), "checklist")
        self.refused(self.call(cli, "step", "Next"), "checklist")
        self.assertNotIn("IDENTITY ok native-2", (run / "VALIDATION.md").read_text())

    def test_identity_refuses_mismatch_and_missing_result(self):
        run, cli = self.start()
        self.target(run, "central:27017")
        self.pending_identity(run, "manual-1")
        self.refused(self.call(cli, "identity"), "usage: identity")
        self.refused(self.call(cli, "identity", "elsewhere:27017"), "target")
        self.refused(self.call(cli, "step", "Next"), "identity")
        validation = (run / "VALIDATION.md").read_text()
        self.assertIn("IDENTITY mismatch elsewhere:27017", validation)
        self.assertNotIn("IDENTITY ok", validation)
        self.assertNotIn("FINAL", validation)

    def test_identity_b9_hostname_case_passes(self):
        run, cli = self.start()
        self.target(run, "central:27017")
        self.ok(self.call(cli, "identity", "CENTRAL:27017"))

    def test_identity_b9_default_port_passes(self):
        run, cli = self.start()
        self.target(run, "central:27017")
        self.ok(self.call(cli, "identity", "central"))

    def test_identity_b9_free_text_target_is_refused_without_closing(self):
        run, cli = self.start()
        self.target(run, "the production cluster (central:27017)")
        self.refused(self.call(cli, "identity", "central:27017"), "Target: host {host}, databases {names}")
        self.assertNotIn("FINAL", (run / "VALIDATION.md").read_text())

    def test_identity_b9_host_form_cannot_compare_a_hostless_target(self):
        run, cli = self.start()
        self.target(run, "host not shown, databases shop")
        self.refused(self.call(cli, "identity", "central:27017"), "Target: host {host}, databases {names}")
        self.assertNotIn("FINAL", (run / "VALIDATION.md").read_text())

    def test_identity_requests_configured_target_before_comparing_blank_target(self):
        run, cli = self.start()
        self.pending_identity(run, "manual-1")
        validation = run / "VALIDATION.md"
        before = validation.read_bytes()
        self.refused(self.call(cli, "identity", "central:27017"), "Target: host {host}, databases {names}")
        self.assertEqual(validation.read_bytes(), before)
        self.target(run, "central:27017")
        self.ok(self.call(cli, "identity", "central:27017"))
        self.assertIn("E-2 opened", self.ok(self.call(cli, "step", "Next")))

    def test_identity_b9_member_mismatch_requires_the_humans_words_naming_observed_host(self):
        run, cli = self.start()
        self.target(run, "host node1.example:27017, databases shop")
        self.append(run, "evidence/E-1.md", "\nno calls\n")
        (run / "RESUME-REQUIRED").write_text("native-1\n2026-11-19T21:00:00Z\n")
        self.assertIn("native-1 hold", self.ok(self.call(cli, "status")))
        self.checklist(run, "native-1", **{"Calls recorded": "no", "Target": "host node1.example:27017, databases shop"})
        self.ok(self.call(cli, "resume"))
        self.refused(self.call(cli, "identity", "node2.example:27017"), "target")
        self.refused(self.call(cli, "identity", "node1.example:27017"), "--confirmed")
        self.target(run, "host node2.example:27017, databases shop")
        self.refused(self.call(cli, "identity", "node2.example:27017"), "--confirmed")
        self.refused(self.call(cli, "identity", "node2.example:27017", "--confirmed", "Continue."), "confirm node2.example:27017")
        self.refused(self.call(cli, "identity", "node2.example", "--confirmed", "Use node2.example.backup."), "confirm node2.example:27017")
        self.refused(self.call(cli, "step", "Next"), "identity")
        self.refused(self.call(cli, "validate"), "identity mismatch")
        validation = (run / "VALIDATION.md").read_text()
        self.assertIn("IDENTITY mismatch node2.example:27017", validation)
        self.assertNotIn("FINAL", validation)
        self.assertNotIn("IDENTITY ok", validation)
        self.assertFalse((run / "evidence/E-2.md").exists())
        words = "confirm node2.example:27017"
        self.ok(self.call(cli, "identity", "NODE2.example", "--confirmed", words))
        self.assertIn(words, self.ok(self.call(cli, "status")))
        self.assertIn("IDENTITY ok native-1 node2.example:27017", (run / "VALIDATION.md").read_text())
        self.assertIn("E-2 opened", self.ok(self.call(cli, "step", "Next")))

    def test_task51_b9_1_requires_affirmative_confirmation(self):
        for words in ("No, alternate.example is a different deployment.",
                      "What is alternate.example?", "alternate.example"):
            with self.subTest(words=words):
                run, cli = self.start()
                self.target(run, "original.example")
                self.refused(self.call(cli, "identity", "alternate.example"), "target")
                validation = run / "VALIDATION.md"
                before = validation.read_bytes()
                self.refused(self.call(cli, "identity", "alternate.example", "--confirmed", words),
                             "identity mismatch")
                self.assertEqual(validation.read_bytes(), before)

    def test_task51_b9_2_can_restore_the_recorded_target(self):
        for compact in (False, True):
            with self.subTest(compact=compact):
                run, cli = self.start()
                original = "after-recovery.example" if compact else "original.example"
                self.target(run, original)
                self.refused(self.call(cli, "identity", "alternate.example"), "target")
                if compact:
                    (run / "RESUME-REQUIRED").write_text("native-1\n2026-11-19T21:00:00Z\n")
                    self.checklist(run, "native-1", Target=original)
                    self.ok(self.call(cli, "resume"))
                self.refused(self.call(cli, "identity", original), "--confirmed")
                self.ok(self.call(cli, "identity", original, "--confirmed", f"restore {original}:27017"))
                self.assertIn(f"IDENTITY observed host {original}:27017",
                              (run / "VALIDATION.md").read_text())

    def test_task56_identity_rejects_prose_and_accepts_the_printed_phrase(self):
        run, cli = self.start()
        self.target(run, "original.example")
        self.append(run, "evidence/E-1.md", "\nno calls\n")
        self.refused(self.call(cli, "identity", "alternate.example"), "differs")
        for refusal in ("Confirmed that alternate.example:27017 is NOT the deployment.",
                        "Do not confirm alternate.example:27017.",
                        "reject alternate.example:27017"):
            with self.subTest(refusal=refusal):
                self.refused(self.call(cli, "identity", "alternate.example", "--confirmed", refusal),
                             "confirm alternate.example:27017")
        self.refused(self.call(cli, "step", "Next"), "identity mismatch")
        words = "'  CoNfIrM    ALTERNATE.example:27017.  '"
        self.ok(self.call(cli, "identity", "alternate.example", "--confirmed", words))
        self.assertIn(words, self.ok(self.call(cli, "status")))
        self.assertIn("E-2 opened", self.ok(self.call(cli, "step", "Next")))

    def test_task56_host_restore_cannot_release_a_database_set_mismatch(self):
        run, cli = self.start()
        self.target(run, "host original.example:27017, databases shop")
        self.refused(self.call(cli, "identity", "--databases", "warehouse"), "confirm databases warehouse")
        self.refused(self.call(cli, "identity", "original.example", "--confirmed", "restore original.example:27017"),
                     "confirm databases warehouse")
        self.refused(self.call(cli, "step", "Next"), "identity mismatch")

    def test_task56_restore_uses_the_latest_mismatch_anchor(self):
        run, cli = self.start()
        current = "host current.example:27017, databases shop"
        self.target(run, current)
        # A run can resume with an earlier mismatch and confirmation already on record.
        self.append(run, "VALIDATION.md",
                    'TARGET pinned "host original.example:27017, databases shop"\n'
                    "IDENTITY expected host original.example:27017\n"
                    "IDENTITY mismatch current.example:27017\n"
                    'AUTHORIZATION: identity-change preflight "confirm current.example:27017"\n'
                    "IDENTITY confirmed host current.example:27017\n"
                    f'TARGET pinned "{current}"\n'
                    "IDENTITY observed host current.example:27017\n")
        self.refused(self.call(cli, "identity", "alternate.example"), "differs")
        self.target(run, "host draft.example:27017, databases shop")
        for host in ("draft.example:27017", "original.example:27017"):
            with self.subTest(host=host):
                self.refused(self.call(cli, "identity", host, "--confirmed", "restore " + host),
                             "restore current.example:27017")
        self.ok(self.call(cli, "identity", "current.example", "--confirmed", "restore current.example:27017"))

    def test_task51_b9_3_remembers_every_confirmed_host(self):
        run, cli = self.start()
        self.target(run, "node1.example")
        for host in ("node2.example", "node3.example"):
            self.refused(self.call(cli, "identity", host), "target")
            self.ok(self.call(cli, "identity", host, "--confirmed", f"confirm {host}:27017"))
        for host in ("node2.example", "node1.example", "node3.example", "node1.example"):
            with self.subTest(host=host):
                self.ok(self.call(cli, "identity", host))

    def test_task51_b9_4_can_activate_inheritance_on_a_confirmed_member(self):
        source, _ = self.source_run(target="node1.example")
        run, cli = self.successor("node1.example")
        self.ok(self.prepare(cli, source))
        self.refused(self.observe(run, cli, "node2.example"), "target")
        self.ok(self.call(cli, "identity", "node2.example", "--confirmed", "confirm node2.example:27017"))
        self.ok(self.call(cli, "inherit", "--activate"))
        self.assertIn("Inheritance: active", self.ok(self.call(cli, "status")))
        self.assertNotIn("FINAL abandoned", (run / "VALIDATION.md").read_text())

    def test_task51_b9_4_cannot_finalize_a_prepared_inheritance_with_a_different_target(self):
        source, _ = self.source_run(target="source.example")
        run, cli = self.successor("successor.example")
        self.ok(self.prepare(cli, source))
        self.ok(self.observe(run, cli, "successor.example"))
        self.report_fixture(run)
        self.refused(self.call(cli, "inherit", "--activate"), "Inheritance stays prepared")
        self.refused(self.call(cli, "validate"), "Inheritance stays prepared")
        self.assertNotIn("FINAL", (run / "VALIDATION.md").read_text())

    def test_task51_b9_5_pins_the_confirmation_question(self):
        run, cli = self.start()
        self.target(run, "original.example")
        question = ('The server answered as alternate.example:27017, not original.example:27017. '
                    'Ask for "confirm alternate.example:27017" to use that host or '
                    '"restore original.example:27017" to use the recorded host.')
        self.refused(self.call(cli, "identity", "alternate.example"), question)
        self.assertIn(question, self.ok(self.call(cli, "status")))
        self.refused(self.call(cli, "identity", "alternate.example", "--confirmed", "Yes, that one."), question)

    def test_task51_b9_6_prints_the_confirmed_host(self):
        run, cli = self.start()
        self.target(run, "node1.example")
        self.refused(self.call(cli, "identity", "node2.example"), "target")
        out = self.ok(self.call(cli, "identity", "node2.example", "--confirmed", "confirm node2.example:27017"))
        self.assertIn("Identity confirmed by the human: node2.example:27017.", out)

    def test_task51_b9_6_final_report_requires_every_identity_change(self):
        run, cli = self.start()
        self.target(run, "node1.example")
        self.report_fixture(run)
        authorizations = []
        for host, words in (("node2.example", "confirm node2.example:27017"),
                            ("f-99.example", "confirm F-99.example:27017")):
            self.refused(self.call(cli, "identity", host), "target")
            self.ok(self.call(cli, "identity", host, "--confirmed", words))
            authorizations.append(f'AUTHORIZATION: identity-change preflight "{words}"')
        self.append(run, "REPORT.md", "\n" + authorizations[0] + "\n")
        self.refused(self.call(cli, "validate"), "REPORT.md is missing " + authorizations[1])
        self.append(run, "REPORT.md", authorizations[1] + "\n")
        self.assertIn("Validation: passed", self.ok(self.call(cli, "validate")))

    def test_task51_f4_a_intake_refusal_only_names_the_intake_change(self):
        run, cli = self.start()
        self.append(run, "evidence/E-1.md", "\nno calls\n")
        state = run / "STATE.md"
        original = state.read_text()
        command = ("step", "Count users", "--plan", "count", "shop.users", "count")
        for restriction in ("no counts", "no probes"):
            with self.subTest(restriction=restriction):
                state.write_text(original.replace("Intake:", "Intake: " + restriction)
                                 + '\nAUTHORIZATION: budget counts 1 "raise counts to 1"\n')
                result = self.call(cli, *command)
                self.refused(result, "Ask the human to change the intake.")
                self.assertNotIn("AUTHORIZATION:", result.stdout)

    def test_task51_f4_a_ignored_budget_gives_exact_authorization_form(self):
        run, cli = self.start()
        self.append(run, "STATE.md", "\nBudget counts: 25\n")
        status = self.ok(self.call(cli, "status"))
        self.assertIn('AUTHORIZATION: budget counts {new total} "{words}"', status)
        self.assertIn('raise counts to {new total}', status)
        self.assertIn("human", status)

    def test_identity_form_three_requires_fresh_words_as_well_as_database_set(self):
        run, cli = self.start()
        self.target(run, "deployment east, host not shown, databases shop, warehouse")
        self.pending_identity(run, "manual-4")
        self.append(run, "VALIDATION.md", 'AUTHORIZATION: identity manual-3 "Yes, diagnose east"\n')
        self.refused(self.call(cli, "identity", "--databases", "shop,warehouse"), "confirmation")
        self.ok(self.call(cli, "identity", "--databases", "warehouse,shop", "--confirmed", "confirm databases shop,warehouse"))
        self.assertIn('AUTHORIZATION: identity manual-4 "confirm databases shop,warehouse"', (run / "VALIDATION.md").read_text())
        self.assertIn("E-2 opened", self.ok(self.call(cli, "step", "Next")))

    def test_identity_b9_form_three_holds_the_reported_set_until_confirmed_by_name(self):
        run, cli = self.start()
        self.target(run, "host not shown, databases shop")
        self.pending_identity(run, "manual-1")
        self.refused(self.call(cli, "identity", "--databases", "billing,admin", "--confirmed", "Use shop."),
                     "differs")
        self.assertIn("IDENTITY mismatch databases admin,billing", (run / "VALIDATION.md").read_text())
        self.refused(self.call(cli, "identity", "--databases", "shop", "--confirmed", "Use shop."), "observed")
        self.refused(self.call(cli, "identity", "--databases", "admin,billing", "--confirmed", "Use billing."),
                     "confirm databases admin,billing")
        self.refused(self.call(cli, "step", "Next"), "identity")
        words = "confirm databases admin,billing"
        self.ok(self.call(cli, "identity", "--databases", "billing", "admin", "--confirmed", words))
        self.assertIn(words, self.ok(self.call(cli, "status")))
        self.assertIn("E-2 opened", self.ok(self.call(cli, "step", "Next")))

    def source_run(self, *, target="central:27017", title="Read the catalogue", calls="", closed=True):
        run = self.install()
        cli = run / "tools/diag.py"
        self.ok(self.call(cli, "phase", "0", "alder"))
        self.ok(self.call(cli, "step", "Read the catalogue"))
        evidence = run / "evidence/E-1.md"
        evidence.write_text(evidence.read_text().replace("# E-1 Read the catalogue", "# E-1 " + title, 1))
        self.target(run, target)
        host = re.search(r"(?:^|,\s*)host ([^,]+)", target)
        configured = host[1].strip() if host else target
        identity = ("identity", configured) if configured != "not shown" else (
            "identity", "--databases", target.rsplit("databases ", 1)[1],
            "--confirmed", "confirm databases " + ",".join(sorted(
                re.findall(r"[^,\s]+", target.rsplit("databases ", 1)[1]))),
        )
        observation = self.call(cli, *identity)
        if observation.returncode:
            self.refused(observation, "Same-target hold")
        self.append(run, "evidence/E-1.md", "\n" + calls)
        if closed:
            self.ok(self.call(cli, "abandon"))
        return run, cli

    def successor(self, target="central:27017"):
        run, cli = self.start()
        self.target(run, target)
        return run, cli

    def prepare(self, cli, source):
        return self.call(cli, "inherit", "--prepare", source.name, f"inherit {source.name}")

    def observe(self, run, cli, host="central:27017"):
        self.append(run, "evidence/E-1.md", "\nCALL: aggregate-db | admin | identity (0.4) | ok\n")
        return self.call(cli, "identity", host)

    def test_inherit_requires_exact_operator_phrases(self):
        source, _ = self.source_run(title="explain group 1")
        fresh, _ = self.source_run(closed=False)
        run, cli = self.successor()
        self.refused(self.observe(run, cli), fresh.name)

        def approve(command, prefix, object_name, other):
            before = {path: path.read_bytes() for path in run.rglob("*") if path.is_file()}
            invalid = (
                "No, do not start fresh.", f"Do not {prefix} {object_name}.",
                f"{prefix} {other}", f"{prefix} {object_name.lower()}",
                f"{prefix}\t{object_name}", f"{prefix}\u2003{object_name}",
                f"{prefix} {object_name}\x1f",
            )
            for reply in invalid:
                with self.subTest(command=prefix, reply=reply):
                    self.refused(self.call(cli, *command, reply), f"{prefix} {object_name}")
            self.assertEqual({p: p.read_bytes() for p in run.rglob("*") if p.is_file()}, before)
            self.ok(self.call(cli, *command, f"“{prefix.upper()}\u00a0 {object_name}”."))

        approve(("inherit", "--fresh-run", fresh.name), "fresh run", fresh.name, source.name)
        approve(("inherit", "--prepare", source.name), "inherit", source.name, fresh.name)
        self.ok(self.observe(run, cli))
        self.ok(self.call(cli, "inherit", "--activate"))
        step = f"{source.name}:E-1"
        approve(("inherit", "--resolve", step, "explain shape A", "shop.orders"),
                "resolve", step, f"{source.name}:E-2")

    def test_identity_closed_reply_preserves_database_name_case(self):
        run, cli = self.successor("host not shown, databases shop")
        self.refused(self.call(cli, "identity", "--databases", "shop", "--confirmed",
                               "confirm databases SHOP"), "confirm databases shop")
        self.ok(self.call(cli, "identity", "--databases", "shop", "--confirmed",
                          "CONFIRM DATABASES shop"))

    def test_identity_refuses_control_whitespace_and_a_different_host(self):
        run, cli = self.successor()
        self.refused(self.call(cli, "identity", "other:27017"), "confirm other:27017")
        before = (run / "VALIDATION.md").read_bytes()
        for reply in ("confirm\tother:27017", "confirm\u2003other:27017", "confirm other:27017\x1f",
                      "confirm third:27017"):
            with self.subTest(reply=reply):
                self.refused(self.call(cli, "identity", "other:27017", "--confirmed", reply),
                             "confirm other:27017")
        self.refused(self.call(cli, "identity", "third:27017", "--confirmed", "confirm third:27017"),
                     "confirm other:27017")
        self.assertEqual((run / "VALIDATION.md").read_bytes(), before)
        self.ok(self.call(cli, "identity", "other:27017", "--confirmed", "CONFIRM\u00a0OTHER:27017"))

    def test_identity_confirmation_does_not_pin_an_unrelated_draft_target(self):
        run, cli = self.successor()
        self.ok(self.observe(run, cli))
        self.refused(self.call(cli, "identity", "other:27017"), "confirm other:27017")
        self.target(run, "unrelated:27017")
        self.ok(self.call(cli, "identity", "other:27017", "--confirmed", "confirm other:27017"))
        self.refused(self.call(cli, "identity", "unrelated:27017"), "differs from the recorded target")

    def test_connection_refuses_invalid_approval_before_creating_authorization(self):
        run, cli = self.successor()
        before = (run / "VALIDATION.md").read_bytes()
        for reply in ("No, do not switch.", "switch connection other", "switch connection FIXTURE",
                      "switch\tconnection fixture", "switch connection\u2003fixture",
                      "switch connection fixture\x1f"):
            with self.subTest(reply=reply):
                self.refused(self.call(cli, "connection", "--instructed", "fixture", reply),
                             "switch connection fixture")
        for label in ("name with blanks", "mongodb://example.invalid", "example@example.invalid"):
            with self.subTest(label=label):
                self.refused(self.call(cli, "connection", "--instructed", label, f"switch connection {label}"),
                             "safe connection label")
        self.assertEqual((run / "VALIDATION.md").read_bytes(), before)

    def test_fresh_run_uses_recorded_keys_after_the_sibling_changes(self):
        source, source_cli = self.source_run(closed=False)
        run, cli = self.successor()
        self.refused(self.observe(run, cli), source.name)
        self.target(source, "elsewhere:27017")
        self.refused(self.call(source_cli, "identity", "elsewhere:27017"), "confirm elsewhere:27017")
        self.refused(self.call(source_cli, "identity", "elsewhere:27017", "--confirmed",
                               "confirm elsewhere:27017"), "Same-target hold")
        self.target(run, "elsewhere:27017")
        self.refused(self.call(cli, "inherit", "--fresh-run", source.name, f"fresh run {source.name}"),
                     "sibling's target changed")
        self.assertFalse((run / "FRESH-RUN.md").exists())

    def test_inherit_prepare_activate_and_full_preflight_before_phase_one(self):
        source, _ = self.source_run(title="count shop.orders")
        original = {p: p.read_bytes() for p in source.rglob("*") if p.is_file()}
        run, cli = self.successor()
        self.ok(self.prepare(cli, source))
        inherited = run / "INHERITED.md"
        self.assertIn("Status: prepared", inherited.read_text())
        self.assertIn("shop.orders", inherited.read_text())
        self.assertIn("INHERITED.md", (run / "evidence/E-1.md").read_text())
        self.refused(self.call(cli, "step", "Next"), "identity")
        self.refused(self.call(cli, "inherit", "--activate"), "identity")
        self.ok(self.observe(run, cli))
        self.ok(self.call(cli, "inherit", "--activate"))
        self.assertIn("Status: active", inherited.read_text())
        self.refused(self.call(cli, "phase", "1", "birch"), "Phase 0 gate")
        self.refused(self.call(cli, "validate", "--phase", "0"), "Barrier")
        self.append(
            run, "STATE.md",
            '\nConfirmed: "Yes"\nIntake: baseline review\nBarrier: rung 2\n'
            "Versions: MCP server in use 3.3.0; latest MCP server 3.3.0; "
            "installed plugin 1.2.1; latest plugin 1.2.1\n"
            "Phase 0 established: Barrier and freshness\nPhase 0 open: none\nPhase 0 next: Phase 1\n",
        )
        (run / "deployment/TOOLS.md").write_text("| aggregate-db | observe | identity read recorded |\n")
        self.ok(self.call(cli, "validate", "--phase", "0"))
        self.ok(self.call(cli, "phase", "1", "birch"))
        self.assertIn("E-2 opened", self.ok(self.call(cli, "step", "Read the catalogue")))
        self.assertEqual({p: p.read_bytes() for p in source.rglob("*") if p.is_file()}, original)

    def test_inherit_refuses_unclosed_self_escaped_and_linked_sources(self):
        source, _ = self.source_run(closed=False)
        run, cli = self.successor()
        self.refused(self.prepare(cli, source), "closed")
        self.refused(self.prepare(cli, run), "sibling")
        self.refused(self.call(cli, "inherit", "--prepare", "../outside", "inherit ../outside"), "sibling")
        linked = self.runs / "20000101T000000Z"
        linked.symlink_to(source, target_is_directory=True)
        self.refused(self.prepare(cli, linked), "symlink")
        linked.unlink()
        state = source / "STATE.md"
        linked.hardlink_to(state)
        self.refused(self.prepare(cli, source), "hard link")
        self.assertFalse((run / "INHERITED.md").exists())

    def test_inherit_decline_leaves_both_runs_and_late_prepare_charges_identity(self):
        source, source_cli = self.source_run(closed=False)
        run, cli = self.successor()
        before = {p: p.read_bytes() for base in (source, run) for p in base.rglob("*") if p.is_file()}
        self.refused(self.call(cli, "inherit", "--prepare", source.name, ""), "approval")
        self.assertEqual({p: p.read_bytes() for base in (source, run) for p in base.rglob("*") if p.is_file()}, before)
        self.refused(self.observe(run, cli), source.name)
        self.refused(self.call(cli, "step", "Normal work"), "same target")
        self.ok(self.call(source_cli, "abandon"))
        self.ok(self.prepare(cli, source))
        self.refused(self.call(cli, "inherit", "--activate"), "identity")
        self.ok(self.observe(run, cli))
        self.ok(self.call(cli, "inherit", "--activate"))
        self.assertIn("local identity calls: 2", self.ok(self.call(cli, "status")))

    def test_inherit_hold_refuses_nonidentity_late_prepare(self):
        source, _ = self.source_run()
        run, cli = self.successor()
        self.refused(self.observe(run, cli), source.name)
        self.append(run, "evidence/E-1.md", "CALL: find | shop.orders | sample | ok\n")
        self.refused(self.prepare(cli, source), "identity reads only")
        self.assertFalse((run / "INHERITED.md").exists())

    def test_inherit_fresh_run_uses_words_and_list_without_importing_budget(self):
        source, _ = self.source_run(title="count shop.orders", closed=False,
                                    calls="CALL: count | shop.orders | count | ok\n")
        run, cli = self.successor()
        words = f"fresh run {source.name}"
        self.refused(self.call(cli, "inherit", "--fresh-run", source.name, words), "same-target hold")
        self.refused(self.observe(run, cli), source.name)
        source_before = (source / "VALIDATION.md").read_bytes()
        self.ok(self.call(cli, "inherit", "--fresh-run", source.name, words))
        self.assertEqual((source / "VALIDATION.md").read_bytes(), source_before)
        self.assertFalse((run / "INHERITED.md").exists())
        out = self.ok(self.call(cli, "status"))
        self.assertIn('AUTHORIZATION: fresh run "' + words + '"', out)
        self.assertIn("shop.orders", out)
        self.assertIn("E-2 opened", self.ok(self.call(
            cli, "step", "Count shop.orders", "--plan", "count", "shop.orders", "count"
        )))

    def test_inherit_fresh_run_authorizes_each_holding_sibling_separately(self):
        first, _ = self.source_run(closed=False, calls="CALL: count | shop.orders | count | ok\n")
        second, _ = self.source_run(closed=False, calls="CALL: count | shop.users | count | ok\n")
        run, cli = self.successor()
        observed = self.observe(run, cli)
        self.refused(observed, first.name)
        self.assertIn(second.name, observed.stdout + observed.stderr)
        self.ok(self.call(cli, "inherit", "--fresh-run", first.name, f"fresh run {first.name}"))
        self.refused(self.call(cli, "step", "Read the catalogue"), "same target")
        self.refused(self.call(cli, "step", "Count users", "--plan", "count", "shop.users", "count"),
                     "same target")
        self.assertFalse((run / "evidence/E-2.md").exists())
        self.assertIn(second.name, self.ok(self.call(cli, "status")))
        self.ok(self.call(cli, "inherit", "--fresh-run", second.name, f"fresh run {second.name}"))
        fresh = (run / "FRESH-RUN.md").read_text()
        for sibling, words, count in (
            (first, f"fresh run {first.name}", "shop.orders"),
            (second, f"fresh run {second.name}", "shop.users"),
        ):
            self.assertIn(f'AUTHORIZATION: fresh run "{words}"\nSibling: {sibling.name}\n', fresh)
            self.assertIn(count, fresh)
        self.assertFalse((run / "INHERITED.md").exists())
        self.assertIn("E-2 opened", self.ok(self.call(cli, "step", "Read the catalogue")))
        self.append(run, "evidence/E-2.md", "\nno calls\n")

        later, _ = self.source_run(closed=False)
        self.refused(self.call(cli, "identity", "central:27017"), later.name)
        self.refused(self.call(cli, "step", "Read the catalogue"), "same target")
        self.assertFalse((run / "evidence/E-3.md").exists())

    def test_inherit_activating_one_held_sibling_leaves_the_other_held(self):
        source, _ = self.source_run(closed=True, calls="CALL: count | shop.orders | count | ok\n")
        other, _ = self.source_run(closed=False, calls="CALL: count | shop.users | count | ok\n")
        run, cli = self.successor()
        self.refused(self.observe(run, cli), source.name)
        self.ok(self.prepare(cli, source))
        self.ok(self.observe(run, cli))
        self.ok(self.call(cli, "inherit", "--activate"))
        self.refused(self.call(cli, "step", "Read the catalogue"), "same target")
        self.ok(self.call(cli, "inherit", "--fresh-run", other.name, f"fresh run {other.name}"))
        status = self.ok(self.call(cli, "status"))
        self.assertIn("inherited counts: 1", status)
        self.assertIn("shop.users", status)
        self.refused(self.call(cli, "step", "Count orders", "--plan", "count", "shop.orders", "count"),
                     "Never repeat")
        self.assertIn("E-2 opened", self.ok(self.call(cli, "step", "Read the catalogue")))

    def test_inherit_sibling_identity_refuses_linked_run_metadata(self):
        source, _ = self.source_run()
        run, cli = self.successor()
        text = (source / "VALIDATION.md").read_text()
        (source / "VALIDATION.md").unlink()
        outside = self.work / "outside.md"
        outside.write_text(text)
        (source / "VALIDATION.md").symlink_to(outside)
        self.refused(self.observe(run, cli), "symlink")
        self.assertEqual(outside.read_text(), text)

    def test_inherit_retries_from_partial_import_and_refuses_a_second_import(self):
        source, _ = self.source_run()
        run, cli = self.successor()
        (run / ".inherit-incoming").write_text("interrupted write\n")
        self.ok(self.prepare(cli, source))
        self.assertFalse((run / ".inherit-incoming").exists())
        fingerprint = (run / "INHERITED.md").read_bytes()
        self.refused(self.prepare(cli, source), "already prepared")
        self.assertEqual((run / "INHERITED.md").read_bytes(), fingerprint)

    def test_inherit_rechecks_evidence_hash_between_prepare_and_activate(self):
        source, _ = self.source_run()
        run, cli = self.successor()
        self.ok(self.prepare(cli, source))
        self.ok(self.observe(run, cli))
        self.append(source, "evidence/E-1.md", "changed excerpt\n")
        self.refused(self.call(cli, "inherit", "--activate"), "changed")
        self.assertIn("FINAL abandoned", (run / "VALIDATION.md").read_text())
        self.refused(self.call(cli, "step", "Next"), "closed")

    def test_inherit_refuses_different_host_and_different_confirmed_hostless_target(self):
        for case in ("different host", "same names only"):
            with self.subTest(case=case):
                if case == "different host":
                    source, _ = self.source_run(target="west:27017")
                    run, cli = self.successor()
                    observed = ["central:27017"]
                else:
                    source, _ = self.source_run(target="deployment west, host not shown, databases shop")
                    run, cli = self.successor("deployment east, host not shown, databases shop")
                    observed = ["--databases", "shop", "--confirmed", "confirm databases shop"]
                self.ok(self.prepare(cli, source))
                self.ok(self.call(cli, "identity", *observed))
                self.refused(self.call(cli, "inherit", "--activate"), "target")
                self.assertNotIn("FINAL abandoned", (run / "VALIDATION.md").read_text())
                self.assertIn("Inheritance: prepared", self.ok(self.call(cli, "status")))

    def test_inherit_overlap_keeps_either_gate_after_the_other_is_completed(self):
        source, _ = self.source_run()
        for first in ("identity", "activation"):
            with self.subTest(first=first):
                run, cli = self.successor()
                self.ok(self.prepare(cli, source))
                if first == "activation":
                    self.ok(self.observe(run, cli))
                marker = run / "RESUME-REQUIRED"
                marker.write_text("native-2\n2026-11-19T20:58:00Z\n")
                self.refused(self.call(cli, "inherit", "--activate"), "checklist")
                self.checklist(
                    run, "native-2", Target="central:27017",
                    **{"Calls recorded": "yes" if first == "activation" else "no"},
                )
                self.ok(self.call(cli, "resume"))
                if first == "identity":
                    self.ok(self.observe(run, cli))
                    self.refused(self.call(cli, "step", "Next"), "identity")
                    self.ok(self.call(cli, "inherit", "--activate"))
                else:
                    self.ok(self.call(cli, "inherit", "--activate"))
                    self.refused(self.call(cli, "step", "Next"), "identity")
                    self.ok(self.observe(run, cli))
                self.assertIn("E-2 opened", self.ok(self.call(cli, "step", "Next")))

    def test_inherit_used_minutes_allows_identity_and_denies_other_steps(self):
        source, _ = self.source_run(calls="CALL: aggregate | shop.orders | catalogue | ok\n")
        validation = source / "VALIDATION.md"
        past = "2000-01-01T00:00:00Z"
        validation.write_text(re.sub(r"(STEP E-1 opened )\S+", rf"\g<1>{past}", validation.read_text()))
        run, cli = self.successor()
        self.ok(self.prepare(cli, source))
        self.ok(self.observe(run, cli))
        self.ok(self.call(cli, "inherit", "--activate"))
        self.refused(self.call(cli, "step", "Other read"), "minutes")

    def test_budget_minutes_requires_the_operators_original_words(self):
        run, cli = self.start()
        self.append(run, "evidence/E-1.md", "\nCALL: aggregate | shop.orders | catalogue | ok\n")
        validation = run / "VALIDATION.md"
        opened = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=60)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        validation.write_text(re.sub(r"(STEP E-1 opened )\S+", rf"\g<1>{opened}", validation.read_text()))
        self.append(run, "STATE.md", "\nBudget minutes: 90\n")
        self.refused(self.call(cli, "step", "Read the catalogue"), "minutes")
        self.assertIn("Ignored Budget minutes", self.ok(self.call(cli, "status")))
        state = run / "STATE.md"
        original = state.read_text()
        for words in ("   ", "No", "Yes, allow ninety database minutes.", "raise counts to 90", "raise minutes to 91"):
            with self.subTest(words=words):
                authorization = f'AUTHORIZATION: budget minutes 90 "{words}"'
                state.write_text(original + authorization + "\n")
                self.assertNotIn(authorization, self.ok(self.call(cli, "status")))
                self.refused(self.call(cli, "step", "Read the catalogue"), "minutes")
        state.write_text(original)
        authorization = 'AUTHORIZATION: budget minutes 90 "raise minutes to 90"'
        self.append(run, "STATE.md", authorization + "\n")
        self.assertIn(authorization, self.ok(self.call(cli, "status")))
        self.assertIn("E-2 opened", self.ok(self.call(cli, "step", "Read the catalogue")))

    def test_budget_counts_requires_quoted_approval_and_respects_intake(self):
        run, cli = self.start()
        for index in range(10):
            self.append(run, "evidence/E-1.md", f"CALL: count | shop.c{index} | count | ok\n")
        self.append(run, "STATE.md", "\nBudget counts: 25\n")
        command = ("step", "Count users", "--plan", "count", "shop.users", "count")
        self.refused(self.call(cli, *command), 'AUTHORIZATION: budget counts {new total} "{words}"')
        self.assertIn("Ignored Budget counts", self.ok(self.call(cli, "status")))
        authorization = 'AUTHORIZATION: budget counts 11 "raise counts to 11"'
        self.append(run, "STATE.md", authorization + "\n")
        self.assertIn(authorization, self.ok(self.call(cli, "status")))
        state = run / "STATE.md"
        original = state.read_text()
        state.write_text(original.replace("Intake:", "Intake: no probes"))
        self.refused(self.call(cli, *command), "count budget")
        state.write_text(original)
        self.assertIn("E-2 opened", self.ok(self.call(cli, *command)))

    def test_inherit_deduplicates_completed_count_and_holds_ambiguous_partly_recorded_classes(self):
        source, _ = self.source_run(
            title="count shop.orders and explain",
            calls="CALL: count | shop.orders | count | ok\nCALL: count | shop.orders | count | ok\n",
        )
        run, cli = self.successor()
        self.ok(self.prepare(cli, source))
        self.ok(self.observe(run, cli))
        self.ok(self.call(cli, "inherit", "--activate"))
        out = self.ok(self.call(cli, "status"))
        self.assertIn("inherited counts: 1", out)
        self.refused(self.call(cli, "step", "Count", "--plan", "count", "shop.orders", "count"), "Never repeat")
        self.refused(self.call(cli, "step", "Explain", "--plan", "explain", "shop.new", "shape A"), "class held")
        self.assertIn("E-2 opened", self.ok(self.call(
            cli, "step", "Count", "--plan", "count", "shop.other", "count"
        )))

    def test_inherit_two_hops_carry_totals_without_repeating_source_reads(self):
        source, _ = self.source_run(title="count shop.orders", calls="CALL: count | shop.orders | count | ok\n")
        middle, middle_cli = self.successor()
        self.ok(self.prepare(middle_cli, source))
        self.ok(self.observe(middle, middle_cli))
        self.ok(self.call(middle_cli, "inherit", "--activate"))
        self.ok(self.call(middle_cli, "step", "Count other", "--plan", "count", "shop.other", "count"))
        self.ok(self.call(middle_cli, "abandon"))
        last, last_cli = self.successor()
        self.ok(self.prepare(last_cli, middle))
        self.ok(self.observe(last, last_cli))
        self.ok(self.call(last_cli, "inherit", "--activate"))
        self.assertIn("inherited counts: 2", self.ok(self.call(last_cli, "status")))
        for target in ("shop.other", "shop.orders"):
            self.refused(self.call(last_cli, "step", "Count", "--plan", "count", target, "count"), "Never repeat")
        self.assertIn(middle.name, (last / "INHERITED.md").read_text())

    def test_inherit_two_hops_keep_an_unknown_request_until_resolved(self):
        oldest, _ = self.source_run(title="count shop.orders and explain",
                                    calls="CALL: count | shop.orders | count | ok\n")
        middle, middle_cli = self.successor()
        self.ok(self.prepare(middle_cli, oldest))
        self.ok(self.observe(middle, middle_cli))
        self.ok(self.call(middle_cli, "inherit", "--activate"))
        self.ok(self.call(middle_cli, "abandon"))

        last, last_cli = self.successor()
        self.ok(self.prepare(last_cli, middle))
        self.ok(self.observe(last, last_cli))
        self.ok(self.call(last_cli, "inherit", "--activate"))
        source_step = f"{oldest.name}:E-1"
        explain = ("step", "Explain", "--plan", "explain")
        self.refused(self.call(last_cli, *explain, "shop.other", "shape B"), "class held")
        status = self.ok(self.call(last_cli, "status"))
        self.assertIn(source_step, status)
        self.assertIn("inherited counts: 1", status)
        self.assertIn("inherited explains: 1", status)
        self.refused(self.call(last_cli, "step", "Count", "--plan", "count", "shop.orders", "count"),
                     "Never repeat")
        self.ok(self.call(last_cli, "inherit", "--resolve", source_step, "explain shape A", "shop.orders",
                          f"resolve {source_step}"))
        self.refused(self.call(last_cli, *explain, "shop.orders", "shape A"), "Never repeat")
        self.assertIn("E-2 opened", self.ok(self.call(last_cli, *explain, "shop.other", "shape B")))

    def test_inherit_resolution_narrows_class_only_after_both_source_steps_resolve(self):
        source, _ = self.source_run(title="explain group 1")
        (source / "evidence/E-2.md").write_text("# E-2 explain group 2\n\n## Excerpt\n")
        run, cli = self.successor()
        self.ok(self.prepare(cli, source))
        self.ok(self.observe(run, cli))
        self.ok(self.call(cli, "inherit", "--activate"))
        first, second = f"{source.name}:E-1", f"{source.name}:E-2"
        inherited = run / "INHERITED.md"
        initial = inherited.read_bytes()
        self.refused(self.call(cli, "inherit", "--resolve", first, "nothing ran", "-", "I think not."), "operation")
        self.assertEqual(inherited.read_bytes(), initial)
        self.assertIn(first, self.ok(self.call(cli, "status")))
        self.assertIn(second, self.ok(self.call(cli, "status")))
        self.ok(self.call(cli, "inherit", "--resolve", first, "explain shape A", "shop.orders",
                          f"resolve {first}"))
        self.refused(self.call(cli, "step", "Explain", "--plan", "explain", "shop.other", "shape C"), "class held")
        self.refused(self.call(cli, "inherit", "--resolve", first, "explain shape A", "shop.orders",
                               f"resolve {first}"), "unresolved")
        self.ok(self.call(cli, "inherit", "--resolve", second, "explain shape B", "shop.customers",
                          f"resolve {second}"))
        out = self.ok(self.call(cli, "status"))
        self.assertIn("inherited explains: 2", out)
        self.assertNotIn("explain class held", out)
        self.assertIn(f'"resolve {first}"', inherited.read_text())
        self.assertIn(f'"resolve {second}"', inherited.read_text())
        for target, shape in (("shop.orders", "shape A"), ("shop.customers", "shape B")):
            self.refused(self.call(cli, "step", "Explain", "--plan", "explain", target, shape), "Never repeat")
        self.assertIn("E-2 opened", self.ok(self.call(
            cli, "step", "Explain", "--plan", "explain", "shop.other", "shape C"
        )))

    def test_inherit_records_one_completed_global_log_read_without_class_hold(self):
        source, _ = self.source_run(title="global log read", calls="CALL: mongodb-logs | - | global log | ok\n")
        run, cli = self.successor()
        self.ok(self.prepare(cli, source))
        self.ok(self.observe(run, cli))
        self.ok(self.call(cli, "inherit", "--activate"))
        out = self.ok(self.call(cli, "status"))
        self.assertIn("inherited global log reads: 1", out)
        self.assertNotIn("global-log class held", out)
        self.refused(self.call(cli, "step", "Global log", "--plan", "global-log", "-", "global-log"), "Never repeat")

    def report_fixture(self, run, measured="MEASURED: count at recorded time on central [E-1]"):
        self.append(
            run, "STATE.md",
            '\nConfirmed: "Yes"\nIntake: baseline review\nBarrier: rung 2\nSeries: 8.0\nCurrent: 9.0\n'
            "Versions: MCP server in use 3.3.0; latest MCP server 3.3.0; "
            "installed plugin 1.2.1; latest plugin 1.2.1\n",
        )
        self.append(run, "evidence/E-1.md", "\nno calls\n")
        for phase in range(6):
            self.append(run, "VALIDATION.md", f"PHASE {phase} passed at 2026-11-19T20:55:00Z: 0 failed\n")
        address = "https://www.mongodb.com/docs/v8.0/indexes.md"
        data = {
            "app/APP.md": "service api\n",
            "app/MODELS.md": "orders: total\n",
            "app/CALLSITES.txt": "scope: src/db.js\n",
            "app/QUERIES.md": "NO ROWS: no code read\n",
            "deployment/TOOLS.md": "| aggregate-db | observe | available for identity |\n",
            "deployment/DEPLOYMENT.md": "Replica set\n",
            "deployment/COLLECTIONS.md": "shop.orders\n",
            "deployment/INDEXES.md": "No index in scope\n",
            "findings/CHECKLISTS.md": "| D-1 | indexes | used for catalogue | no issue |\n",
            "findings/CAPABILITIES.md": "Current version\n",
            "findings/BLOG.md": "No blog used\n",
            "findings/LEDGER.md": "F-1\n",
            "research/KB.md": "| K-1 | lookup | docs | source |\n",
            "research/SOURCES.md": f"| D-1 | {address} | {address} | pages/D-1.md | series 8.0 | 10 | t |\n",
            "research/pages/D-1.md": "Indexes support efficient execution.\n",
            "REPORT.md": "# Report\n\n### F-1 Index evidence\nSeverity: Low\nSkill rule: record evidence\n"
                         f"{measured}\nKNOWLEDGE BASE: [K-1]\n"
                         f'DOCUMENTED: "Indexes support efficient execution." {address} [D-1:1]\n'
                         "Fix: none proposed, proof missing\n",
            "FIX-PLAN.md": "# Fix plan\n\nNo tickets.\n",
        }
        for name, body in data.items():
            (run / name).write_text(body)

    def test_validate_requires_verification_note_for_different_version(self):
        run, cli = self.successor()
        self.report_fixture(run)
        book = run / "research/SOURCES.md"
        book.write_text(book.read_text().replace("series 8.0", "different version: 8.0, running 7.0"))
        self.refused(self.call(cli, "validate"), "Needs verification")
        self.append(run, "REPORT.md", "Needs verification: Check the same rule in the running 7.0 manual.\n")
        self.assertIn("Validation: passed", self.ok(self.call(cli, "validate")))

    def test_validate_checks_the_inference_even_beside_current_measured_evidence(self):
        run, cli = self.successor()
        self.report_fixture(run)
        self.append(run, "REPORT.md", "INFERRED: a different query probably uses the same plan.\n")
        rejected = self.call(cli, "validate")
        self.refused(rejected, "F-1: write 'Needs verification:'")
        self.append(run, "REPORT.md", "Needs verification: Compare the other query's planner output.\n")
        self.assertIn("Validation: passed", self.ok(self.call(cli, "validate")))

    def test_validate_inherited_reference_uses_exact_bytes_and_current_claim_requires_evidence(self):
        source, _ = self.source_run(calls="CALL: count | shop.orders | count | ok\n")
        run, cli = self.successor()
        self.ok(self.prepare(cli, source))
        self.ok(self.observe(run, cli))
        self.ok(self.call(cli, "inherit", "--activate"))
        measured = f"MEASURED: count at 2026-11-19T20:55:00Z on central:27017 [{source.name}:E-1]"
        self.report_fixture(run, measured)
        self.assertIn("Validation: passed", self.ok(self.call(cli, "validate")))
        self.assertIn("CALL: count | shop.orders | count | ok", (run / "INHERITED-EVIDENCE.md").read_text())
        report = run / "REPORT.md"
        original = report.read_text()
        report.write_text(original.replace("count at", "count currently matches the result at"))
        self.refused(self.call(cli, "validate"), "Needs verification")
        self.append(run, "REPORT.md", "Needs verification: Read current evidence when the operator supplies it.\n")
        self.ok(self.call(cli, "validate"))
        report.write_text(original)
        self.append(source, "evidence/E-1.md", "late mutation\n")
        self.refused(self.call(cli, "validate"), "hash")

    def test_validate_refuses_unrelated_linked_and_two_hop_inherited_references(self):
        oldest, _ = self.source_run()
        middle, middle_cli = self.successor()
        self.ok(self.prepare(middle_cli, oldest))
        self.ok(self.observe(middle, middle_cli))
        self.ok(self.call(middle_cli, "inherit", "--activate"))
        self.ok(self.call(middle_cli, "abandon"))
        unrelated, _ = self.source_run()
        run, cli = self.successor()
        self.ok(self.prepare(cli, middle))
        self.ok(self.observe(run, cli))
        self.ok(self.call(cli, "inherit", "--activate"))
        for wrong in (oldest, unrelated):
            self.report_fixture(run, f"MEASURED: at 2026-11-19T20:55:00Z on central:27017 [{wrong.name}:E-1]")
            self.refused(self.call(cli, "validate"), "direct predecessor")
        source = middle / "evidence/E-1.md"
        copy = self.work / "linked-evidence.md"
        copy.write_bytes(source.read_bytes())
        source.unlink()
        source.symlink_to(copy)
        self.report_fixture(run, f"MEASURED: at 2026-11-19T20:55:00Z on central:27017 [{middle.name}:E-1]")
        self.refused(self.call(cli, "validate"), "symlink")

    def test_fetch_strips_utm_source_before_each_request_and_from_source_record(self):
        run, cli = self.start()
        base = "https://www.mongodb.com/docs/manual/core/query-shapes"
        first = base + ".md?allTabs=true"
        final = "https://www.mongodb.com/docs/manual/core/indexes.md?allTabs=true"
        self.stub_curl({
            first: ["302", final + "&utm_source=redirect", ""],
            final: ["200", "", "Indexes support efficient execution.\n"],
        })
        out = self.ok(self.call(
            cli, "fetch", base + "/?utm_source=agent-skills&allTabs=true&utm_source=another"
        ))
        self.assertIn("utm_source parameters removed: 3", out)
        self.assertEqual((run / "research/requests.log").read_text().splitlines(), [first, final])
        sources = (run / "research/SOURCES.md").read_text()
        self.assertNotIn("utm_source", sources)
        self.assertIn(final, sources)
        self.assertIn("utm_source parameters removed: 3", self.ok(self.call(cli, "status")))

    def test_refinement_interrupted_import_refuses_staging_symlink(self):
        source, _ = self.source_run()
        run, cli = self.successor()
        state = run / "STATE.md"
        before = state.read_bytes()
        (run / ".inherit-incoming").symlink_to(state)
        self.refused(self.prepare(cli, source), "symlink")
        self.assertEqual(state.read_bytes(), before)
        self.assertFalse((run / "INHERITED.md").exists())

    def test_refinement_step_holds_when_planned_count_has_no_matching_record(self):
        run, cli = self.start()
        self.append(run, "evidence/E-1.md", "\nno calls\n")
        self.ok(self.call(cli, "step", "Collection observations", "--plan", "count", "shop.orders", "count"))
        self.append(run, "evidence/E-2.md", "\nCALL: count | shop.other | count | ok\n")
        self.refused(self.call(cli, "step", "Write findings"), "shop.orders")
        self.append(run, "evidence/E-2.md", "CALL: count | shop.orders | count | result not kept\n")
        self.assertIn("E-3 opened", self.ok(self.call(cli, "step", "Write findings")))

    def test_identity_b9_pending_mismatch_keeps_prepared_restart_held(self):
        source, _ = self.source_run()
        run, cli = self.successor()
        self.ok(self.prepare(cli, source))
        self.refused(self.observe(run, cli, "other:27017"), "target")
        self.assertNotIn("FINAL", (run / "VALIDATION.md").read_text())
        self.refused(self.call(cli, "step", "Collect app evidence"), "identity")
        self.refused(self.call(cli, "inherit", "--activate"), "identity mismatch")

    def test_refinement_status_names_the_pinned_active_phase_in_recovery(self):
        run, cli = self.start()
        (run / "RESUME-REQUIRED").write_text("native-2\n2026-11-19T20:58:00Z\n")
        out = self.ok(self.call(cli, "status"))
        self.assertIn("Active phase: 0", out)
        self.assertIn("tools/skill/references/phase-0a-folder-and-barrier.md", out)

    def test_refinement_step_prints_the_checklist_without_the_pinned_keys(self):
        run, cli = self.start()
        self.append(run, "evidence/E-1.md", "\nno calls\n")
        (run / "RESUME-REQUIRED").write_text("native-2\n2026-11-19T20:58:00Z\n")
        result = self.call(cli, "step", "Read the catalogue")
        self.refused(result, "checklist")
        out = result.stdout + result.stderr
        for label in ("Recovery:", "Run:", "Packet:", "Phase:", "Step:", "Calls recorded:",
                      "Target:", "Uncertain requests:", "Approvals:", "Next action:", "Skill key:", "Phase key:"):
            self.assertIn(label, out)
        self.assertNotIn("fern", out)
        self.assertNotIn("alder", out)
        self.assertFalse((run / "evidence/E-2.md").exists())

    def test_refinement_install_refuses_an_unmanifested_phase_reference(self):
        kept = [line for line in self.manifest.read_text().splitlines() if "phase-0a-" not in line]
        self.manifest.write_text("\n".join(kept) + "\n")
        self.refused(self.call(self.source, "install"), "phase-0a-folder-and-barrier.md")
        self.assertEqual(list(self.runs.glob("*/tools")), [])


    def legacy_check(self, name, passed, details=None):
        with self.subTest(case=name):
            self.assertTrue(passed, details)

    def legacy_run(self, _name):
        run = self.install()
        self.ok(self.call(run / "tools/diag.py", "phase", "0", "alder"))
        return run

    def legacy_call(self, run, *args):
        if args[:2] in (("step", "explain group 1"), ("step", "explain group 2")):
            args += ("--plan", "explain", "shop.orders", "plan of Q-1")
        result = self.call(run / "tools/diag.py", *args)
        return result.returncode, result.stdout + result.stderr

    def legacy_state(self, run, series="8.0", current="9.0", phases=()):
        path = run / "STATE.md"
        binding = "\n".join(line for line in path.read_text().splitlines()
                            if line.startswith(("Packet: ", "Skill: ")))
        text = ("# STATE\n\n" + binding
                + "\nTarget: mcp server mongodb, host fixture:27017, databases shop\n"
                'Confirmed: "yes" at 2026-11-19T07:00:00Z\nIntake: baseline review; you decide\n'
                "Barrier: rung 2\nVersions: MCP server in use 2.1.2; latest MCP server 3.3.0; "
                "installed plugin 1.2.1; latest plugin unknown: HTTP 403\nSeries: %s\nCurrent: %s\n\n"
                "## Skills\n\n## Hand-off\n\n" % (series, current))
        for n in phases:
            text += "Phase %d established: a\nPhase %d open: b\nPhase %d next: c\n" % (n, n, n)
        path.write_text(text + "\n## Next action\n\nexplain group 2\n")

    def legacy_put(self, run, name, text, mode="w"):
        path = run / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open(mode, encoding="utf-8") as handle:
            handle.write(text)

    def legacy_fill_step(self, run, n, line="CALL: aggregate | shop.orders | collection statistics | ok"):
        self.legacy_put(run, "evidence/E-%d.md" % n, line + "\n", "a")

    def test_frozen_step_contract(self):
        new_run, d, check, put = self.legacy_run, self.legacy_call, self.legacy_check, self.legacy_put
        run = new_run("a")
        code, out = d(run, "step", "preflight skills and tools")
        check("step: the first step makes the layout, STATE.md, INDEX.md and E-1", code == 0 and "E-1 opened" in out and all(
            (run / x).exists() for x in ("app", "deployment", "evidence/E-1.md", "research/pages", "findings", "STATE.md",
                                         "INDEX.md")), out)
        code, out = d(run, "step", "preflight barrier")
        check("step: refuses while the open step is not filled in, naming the file",
              code == 1 and "evidence/E-1.md" in out and not (run / "evidence/E-2.md").exists(), out)
        put(run, "evidence/E-1.md", "no calls\n", "a")
        code, out = d(run, "step", "preflight barrier")
        check("step: opens the next step after 'no calls' and says how long the last took",
              code == 0 and "E-1 took" in out and "E-2 opened" in out, out)
        check("step: the template's own CALL: line is not counted as a call",
              d(run, "step", "x")[0] == 1)
        code, out = d(run, "step")
        check("step: no title is exit 1 with the usage", code == 1 and "usage" in out, out)
        code, out = d(run, "bogus")
        check("unknown command is exit 1 with the usage", code == 1 and "usage" in out, out)

    def test_frozen_fetch_and_quote_contract(self):
        new_run, d, check = self.legacy_run, self.legacy_call, self.legacy_check
        put, state, SCRATCH = self.legacy_put, self.legacy_state, self.work
        run = new_run("docs")
        d(run, "step", "preflight")
        shape = ("# Query shape\nA query shape is a set of specifications that group similar queries together.\n"
                 "The plan cache query shape captures a filter.\n")
        self.stub_curl({
            "https://www.mongodb.com/docs/v8.0/core/query-shapes.md": ["200", "", shape],
            "https://www.mongodb.com/docs/manual/core/query-shapes.md": ["200", "", shape],
            "https://www.mongodb.com/docs/manual/release-notes/9.0.md": ["200", "", "# Release notes\n"],
            "https://www.mongodb.com/legal/support-policy/lifecycles": ["200", "", "<html><div>Lifecycle</div></html>"],
            "https://api.github.com/repos/mongodb/agent-skills/releases/latest": ["200", "", '{"tag_name": "v1.2.1"}'],
            "https://www.mongodb.com/docs/v8.0/tutorial/analyze-query-plan.md": [
                "200", "", "Tab options on this page\n"],
            "https://www.mongodb.com/docs/v8.0/tutorial/analyze-query-plan.md?allTabs=true": [
                "200", "", "Tab options on this page\n"],
        })
        state(run)
        code, out = d(run, "fetch", "https://www.mongodb.com/docs/manual/core/query-shapes/")
        src = (run / "research/SOURCES.md").read_text() if (run / "research/SOURCES.md").exists() else ""
        check("fetch: a manual page is saved from the running series' path and recorded as D-1 with its note",
              code == 0 and "D-1 saved" in out and "/docs/v8.0/core/query-shapes.md" in src and "| series 8.0 |" in src
              and (run / "research/pages/D-1.md").exists(), out + src)
        sentence = "A query shape is a set of specifications that group similar queries together."
        code, out = d(run, "quote", "D-1", sentence)
        check("quote: prints the whole citation line, with the page address and the line",
              code == 0 and re.fullmatch(r'DOCUMENTED: "%s" https://www\.mongodb\.com/docs/v8\.0/core/query-shapes/ '
                                         r'\[D-1:\d+\]\n' % re.escape(sentence), out), out)
        line = re.search(r"\[D-1:(\d+)\]", out).group(1) if code == 0 else "1"
        code, out = d(run, "quote", "D-1", "Queries always use the best index.")
        check("quote: words that are not in the copy are exit 1, no citation line", code == 1 and "DOCUMENTED" not in out, out)
        code, out = d(run, "quote", "D-1", "query shape")
        check("quote: words found more than once are exit 1 and the lines are shown",
              code == 1 and "DOCUMENTED" not in out and "found" in out and "D-1:" in out, out[:300])
        code, out = d(run, "quote", "D-1:%s" % line, "query shape")
        check("quote: D-n:line cites the occurrence on that line", code == 0 and "[D-1:%s]" % line in out, out)
        code, out = d(run, "quote", "plan cache query shape")
        check("quote: with no id it searches every page and never prints a citation line",
              code == 0 and "D-1:" in out and "DOCUMENTED" not in out, out[:300])
        code, out = d(run, "quote", "D-9", "x")
        check("quote: an id that is not in SOURCES.md is exit 1", code == 1, out)
        code, out = d(run, "fetch", "https://www.mongodb.com/docs/manual/release-notes/9.0/")
        check("fetch: a release-notes page is taken as asked, with no series note and no tab hint",
              code == 0 and "/docs/manual/release-notes/9.0.md" in out and "different version" not in out
              and "allTabs" not in out, out)
        code, out = d(run, "fetch", "https://www.mongodb.com/legal/support-policy/lifecycles")
        check("fetch: a page served as HTML is kept as served and searched as text",
              code == 0 and (run / "research/pages/D-3.html").exists() and (run / "research/pages/D-3.txt").exists()
              and "<div" not in (run / "research/pages/D-3.txt").read_text(), out)
        code, out = d(run, "fetch", "https://api.github.com/repos/mongodb/agent-skills/releases/latest")
        check("fetch: a GitHub API address of MongoDB is saved as text", code == 0 and "D-4 saved" in out, out)
        code, out = d(run, "fetch", "https://www.mongodb.com/docs/manual/no-such-page-xyz/")
        check("fetch: a page that does not exist is exit 1 and leaves no file and no row",
              code == 1 and "not saved" in out and not (run / "research/pages/_incoming").exists()
              and "D-5" not in (run / "research/SOURCES.md").read_text(), out)
        code, out = d(run, "fetch", "https://www.mongodb.com/docs/manual/tutorial/analyze-query-plan/")
        check("fetch: a rendering that opens with the tab note gets the hint to fetch every tab",
              code == 0 and "?allTabs=true" in out, out)
        code, out = d(run, "fetch", "https://www.mongodb.com/docs/manual/tutorial/analyze-query-plan/?allTabs=true")
        check("fetch: the address with ?allTabs=true is fetched at the series' path, with no second hint",
              code == 0 and "/docs/v8.0/tutorial/analyze-query-plan.md?allTabs=true" in out and "fetch it again" not in out, out)
        old = new_run("c")
        d(old, "step", "x")
        state(old, series="7.3")
        code, out = d(old, "fetch", "https://www.mongodb.com/docs/manual/core/query-shapes/")
        check("fetch: with no page at the running series' path the row says different version",
              code == 0 and "different version: the current manual, running 7.3" in out, out)
        code, out = d(old, "quote", "D-1", sentence)
        check("quote: a different-version page's citation line says so", code == 0 and "(different version" in out, out)
        cur = new_run("d")
        d(cur, "step", "x")
        state(cur, series="9.0", current="9.0")
        code, out = d(cur, "fetch", "https://www.mongodb.com/docs/manual/core/query-shapes/")
        check("fetch: on the current series the manual page counts as that series",
              code == 0 and "series 9.0" in out and "different version" not in out, out)

        # the path rule, attacked with what the agent could write
        secret = SCRATCH / "secret.txt"
        secret.write_text("TOP SECRET LINE\n")
        (run / "research/pages/D-1.md").unlink()
        os.symlink(secret, run / "research/pages/D-1.md")
        code, out = d(run, "quote", "D-1", "TOP SECRET LINE")
        check("path rule: a saved page replaced by a link to a file outside is refused, nothing printed from it",
              code == 1 and "outside the run folder" in out and "DOCUMENTED" not in out, out)
        put(run, "research/SOURCES.md", "| D-7 | https://www.mongodb.com/x | https://www.mongodb.com/x | "
            "../../../../secret.txt | | 1 | t |\n", "a")
        code, out = d(run, "quote", "D-7", "TOP SECRET LINE")
        check("path rule: a SOURCES.md row pointing outside is refused", code == 1 and "outside the run folder" in out, out)

    def test_frozen_validation_and_status_contract(self):
        new_run, d, check = self.legacy_run, self.legacy_call, self.legacy_check
        put, state, fill_step = self.legacy_put, self.legacy_state, self.legacy_fill_step
        SCRATCH = self.work
        v = new_run("e")
        d(v, "step", "preflight tools")
        fill_step(v, 1, "CALL: list-databases | - | names for the target question | ok")
        code, out = d(v, "validate", "--phase", "0")
        check("gate 0: fails with each missing thing named", code == 1 and "PHASE 0 not passed" in out
              and "Target" in out and "TOOLS.md is not written" in out and "Phase 0 established" in out, out)
        state(v, phases=(0,))
        put(v, "deployment/TOOLS.md", "| Tool | Mark | Reason |\n|---|---|---|\n| aggregate | observe | |\n| explain | observe |"
            " |\n| list-databases | observe | |\n| search-knowledge | observe | |\n| atlas-list-alerts | observe | Atlas plane"
            " not proven |\n| insert-many | never | |\n| atlas-connect-cluster | never | |\n| switch-connection | on "
            "instruction | |\n")
        code, out = d(v, "validate", "--phase", "0")
        check("gate 0: passes once STATE.md, TOOLS.md and the hand-off lines are there", code == 0 and "PHASE 0 passed" in out, out)
        code, out = d(v, "status")
        check("status: shows the target, the phases passed, the next action, the calls and both tool lists",
              code == 0 and "Target: mcp server" in out and "0 passed" in out and "1 open" in out
              and "next action: explain group 2" in out and "list-databases 1" in out
              and "may call: aggregate, explain, list-databases, search-knowledge, atlas-list-alerts" in out
              and "never call: insert-many, atlas-connect-cluster" in out
              and "only on the operator's instruction: switch-connection" in out, out)
        check("STATE.md is never written by a gate", "PHASE" not in (v / "STATE.md").read_text())

        # a small complete run
        state(v, phases=(0, 1, 2, 3, 4, 5))
        d(v, "step", "explain group 1")
        fill_step(v, 2, "CALL: explain | shop.orders | plan of Q-1 | ok\nCALL: aggregate | shop.orders | index statistics | ok, "
                  "recorded late")
        put(v, "research/SOURCES.md", "# SOURCES\n\n| Id | Address asked | Address served | File | Note | Bytes | Fetched |\n"
            "|---|---|---|---|---|---|---|\n| D-1 | https://www.mongodb.com/docs/manual/indexes/ | "
            "https://www.mongodb.com/docs/v8.0/indexes.md | pages/D-1.md | series 8.0 | 90 | t |\n")
        put(v, "research/pages/D-1.md", "# Indexes\n\nIndexes support efficient execution of queries in MongoDB.\n\n"
            "| Option | Default |\n| --- | --- |\n| hidden | false |\n")
        put(v, "research/KB.md", "| K-1 | how do indexes support queries | MongoDB Manual, v8.0 | "
            "https://www.mongodb.com/docs/v8.0/indexes/ |\n")
        put(v, "app/APP.md", "service api: node, mongodb 5.9.2; client built in src/db.js:4\n")
        put(v, "app/MODELS.md", "`orders`: fields customerId, total\n")
        put(v, "app/CALLSITES.txt", "terms: find( aggregate( ; left out: node_modules\nsrc/orders.js:5\nsrc/db.js:4\n")
        QROW = "| Q-1 | src/orders.js:5 | GET /orders | once | orders | find {customerId} sort {createdAt:-1} | literal | both | COLLSCAN | %s |\n"
        put(v, "app/QUERIES.md", "| Id | Where | Caller | Multiplicity | Collection | Shape | Certainty | Seen | Plan | Verdict |\n"
            "|---|---|---|---|---|---|---|---|---|---|\n" + QROW % "F-1")
        for rel in ("deployment/DEPLOYMENT.md", "deployment/COLLECTIONS.md", "findings/CAPABILITIES.md", "findings/BLOG.md",
                    "findings/LEDGER.md"):
            put(v, rel, "written\n")
        put(v, "deployment/INDEXES.md", "| I-1 | orders | _id_ | supports nothing ranked | no issue |\n")
        put(v, "findings/CHECKLISTS.md", "| page | section | item | verdict |\n| D-1 | indexes | Use indexes | not met: F-1 |\n")
        FINDING = dedent('''
        # Report

        ## 4. Findings

        ### F-1 The frequent customer query scans the collection
        Severity: High | Confidence: High | Area: Queries
        Skill rule: "Prefer indexing as the optimization strategy" (mongodb-query-optimizer, SKILL.md)
        MEASURED: explain, queryPlanner, on shop.orders at 2026-11-19T07:10:00Z [E-2] [Q-1]
          winningPlan COLLSCAN
        KNOWLEDGE BASE: "how do indexes support queries" in MongoDB Manual, v8.0 [K-1] -> https://www.mongodb.com/docs/v8.0/indexes/
        DOCUMENTED: "Indexes support efficient execution of queries in MongoDB." https://www.mongodb.com/docs/v8.0/indexes/ [D-1:3]
        INFERRED: every request for a customer's orders reads the whole collection
        Would be disproved by: an index on customerId in $indexStats
        Valid for: the one member read
        Fix: T-1
        Needs verification: Check the same query shape on the remaining members.
        ''').lstrip("\n")
        TICKET = dedent('''
        # Fix plan

        ### T-1 Add the index the customer query needs  (fixes F-1)
        Where the change belongs: application migration
        Exact change: db.orders.createIndex({customerId: 1, createdAt: -1})
        Expected effect: IXSCAN in the plan of Q-1
        KNOWLEDGE BASE: "how do indexes support queries" in MongoDB Manual, v8.0 [K-1] -> https://www.mongodb.com/docs/v8.0/indexes/
        Documented basis: "Indexes support efficient execution of queries in MongoDB." https://www.mongodb.com/docs/v8.0/indexes/ [D-1:3]
        Risk: build time
        Test first: on a copy
        Rollback: db.orders.dropIndex("customerId_1_createdAt_-1")
        Evidence to rerun: the explain of F-1, on the same member
        ''').lstrip("\n")
        put(v, "REPORT.md", FINDING)
        put(v, "FIX-PLAN.md", TICKET)
        for n in (1, 2, 3, 4, 5):
            code, out = d(v, "validate", "--phase", str(n))
            check("gate %d: passes on the small complete run" % n, code == 0 and "PHASE %d passed" % n in out, out)
        code, out = d(v, "validate")
        check("final: the small complete run passes, with the validation line, the counts and the calls by tool",
              code == 0 and "Validation: passed" in out and "Counts: 1 findings, 1 tickets, 1 query rows, 2 steps, "
              "4 calls recorded (1 late), 1 pages, 1 knowledge-base queries, 0 excerpts not kept" in out
              and "Calls by tool: aggregate 1, explain 1, list-databases 1, search-knowledge 1" in out, out)
        check("final: QUOTES.md lists both quotes with their line", (v / "QUOTES.md").read_text().count("D-1 line 3") == 2,
              (v / "QUOTES.md").read_text())
        check("status: reads the gates from VALIDATION.md", "5 passed" in d(v, "status")[1])
        keep_v, keep_s = (v / "VALIDATION.md").read_text(), (v / "STATE.md").read_text()
        (v / "VALIDATION.md").write_text(re.sub(r"(?m)^PHASE 5 .*$", "", keep_v))
        code, out = d(v, "validate")
        check("final: a phase whose gate never ran fails, by name", code == 1 and "the gate of Phase 5 never ran" in out, out)
        (v / "VALIDATION.md").write_text(keep_v)
        (v / "STATE.md").write_text(keep_s.replace("latest plugin unknown: HTTP 403", "latest plugin current"))
        code, out = d(v, "validate", "--phase", "0")
        check("gate 0: a version written as a word fails with the form", code == 1 and "STATE.md Versions:" in out, out)
        (v / "STATE.md").write_text(keep_s.replace("Intake: baseline review", "Intake: baseline review; Atlas M30 cluster, not local"))
        code, out = d(v, "validate", "--phase", "2")
        check("gate 2: an intake that says 'not local' asks for no local listing (review 17, H6)",
              code == 0 and "atlas-local" not in out, out)
        for bad_series in ("8.0 (MEASURED, E-3)", "v8.0", "8.0.38"):
            (v / "STATE.md").write_text(keep_s.replace("Series: 8.0", "Series: " + bad_series))
            code, out = d(v, "validate", "--phase", "2")
            check("gate 2: Series: %s fails with the form (review 17, H10)" % bad_series,
                  code == 1 and "Series:" in out and "like 8.0" in out, out)
            code, out = d(v, "fetch", "https://www.mongodb.com/docs/manual/indexes/")
            check("fetch: Series: %s is refused before any request (review 17, H10)" % bad_series,
                  code == 1 and "like 8.0" in out and "saved" not in out, out)
        (v / "STATE.md").write_text(keep_s)


        def breaks(name, rel, old, new, expect, phase=None):
            """One change to the complete run must fail validation with its own message; then the file is restored."""
            p = v / rel
            before = p.read_text()
            assert old in before, (name, old)
            p.write_text(before.replace(old, new))
            code, out = d(v, "validate", *(["--phase", str(phase)] if phase is not None else []))
            check("hard check: " + name, code == 1 and expect in out, out[-400:])
            p.write_text(before)


        breaks("a finding with no DOCUMENTED line", "REPORT.md", "DOCUMENTED:", "Documented somewhere:", "F-1 has no 'DOCUMENTED' line")
        breaks("a citation line with no source id", "REPORT.md", " [D-1:3]", "", "a citation line with no [D-n:line]")
        breaks("quoted words that are not in the saved copy", "REPORT.md", "efficient execution", "fast execution", "words not in D-1")
        breaks("a citation whose address is not the source's", "REPORT.md",
               'MongoDB." https://www.mongodb.com/docs/v8.0/indexes/ [D-1:3]', 'MongoDB." https://www.mongodb.com/docs/v8.0/other/ [D-1:3]', "lacks D-1's address")
        breaks("a citation with no address at all", "FIX-PLAN.md", 'MongoDB." https://www.mongodb.com/docs/v8.0/indexes/ [D-1:3]',
               'MongoDB." [D-1:3]', "lacks D-1's address")
        breaks("a source id that is not in SOURCES.md", "REPORT.md", "[D-1:3]", "[D-5:3]", "D-5")
        breaks("an evidence id that does not exist", "REPORT.md", "[E-2]", "[E-9]", "F-1 names E-9, which does not exist")
        breaks("a MEASURED line that names no evidence", "REPORT.md", " [E-2] [Q-1]", "", "its MEASURED line names no E-n")
        breaks("a knowledge-base line with no query id", "REPORT.md", " [K-1]", "", "F-1: its KNOWLEDGE BASE line names no K-n")
        breaks("a knowledge-base id that does not exist", "FIX-PLAN.md", "[K-1]", "[K-4]", "T-1 names K-4, which does not exist")
        breaks("a Fix line with no ticket and no reason", "REPORT.md", "Fix: T-1", "Fix: later", "its Fix line names no T-n")
        breaks("a Fix line naming a ticket that does not exist", "REPORT.md", "Fix: T-1", "Fix: T-3", "F-1 names T-3")
        breaks("a ticket with no rollback", "FIX-PLAN.md", "Rollback:", "Undo:", "T-1 has no 'Rollback:' line")
        breaks("a ticket whose heading names no finding", "FIX-PLAN.md", "(fixes F-1)", "", "its heading names no finding")
        breaks("a query row still pending at delivery", "app/QUERIES.md", "| F-1 |", "| pending |", "Q-1 is still pending")
        breaks("a query row with a verdict outside the closed words", "app/QUERIES.md", "| F-1 |", "| looks bad |",
               "Q-1: its last cell must be one of", phase=1)
        breaks("a query row naming a finding the report lacks", "app/QUERIES.md", "| F-1 |", "| F-8 |", "Q-1 names F-8")
        breaks("a 'resolved' row with no package file and line", "app/QUERIES.md", "| literal |", "| resolved |",
               "Q-1 is 'resolved' with no package file and line", phase=1)
        breaks("an index row with no verdict word", "deployment/INDEXES.md", "| no issue |", "| unused? |", "I-1: its last cell", phase=2)
        breaks("a checklist row not met and not carried", "findings/CHECKLISTS.md", "not met: F-1", "not met", "'not met' names no F-n", phase=4)
        breaks("a required tool with no call and no reason", "deployment/TOOLS.md", "| atlas-list-alerts | observe | Atlas plane not proven |",
               "| atlas-list-alerts | observe | |", "TOOLS.md: atlas-list-alerts has no recorded call and no reason")
        breaks("no query row and no reason", "app/QUERIES.md", QROW % "F-1", "", "no Q row and no 'NO ROWS:", phase=2)
        breaks("no knowledge-base row and no error", "research/KB.md", "| K-1 |", "| note |", "no K row", phase=3)
        breaks("a missing target", "STATE.md", "Target: mcp", "Target was mcp", "no value on its 'Target:' line", phase=0)
        breaks("a missing hand-off line", "STATE.md", "Phase 3 open: b", "", "STATE.md needs three lines", phase=3)
        p = v / "app/QUERIES.md"
        keep = p.read_text()
        p.write_text(keep.replace("| F-1 |", "| pending |"))
        check("pending passes a gate before the end", d(v, "validate", "--phase", "2")[0] == 0)
        p.write_text(keep.replace("| literal |", "| resolved from mongoengine 0.29.1, queryset/base.py:240 |"))
        check("a 'resolved' row with its package file and line passes", d(v, "validate", "--phase", "1")[0] == 0)
        p.write_text(keep)
        r = v / "REPORT.md"
        first = d(v, "validate")[1]
        r.write_text(FINDING.replace("# Report\n", "# Report\n\n" + "\n".join(first.splitlines()[1:3]) + "\n"))
        again = d(v, "validate")[1]
        check("the Counts line copied into the summary does not change the next run's counts",
              "0 excerpts not kept" in first and first.splitlines()[1:4] == again.splitlines()[1:4], again)
        r.write_text(FINDING.replace("### F-1", "#### F-1"))
        code, out = d(v, "validate")
        check("a finding under another heading form fails, with the form to use",
              code == 1 and "F-1: write its heading as '### F-1 <title>'" in out, out[-400:])
        keep_plan, keep_q, keep_c = (v / "FIX-PLAN.md").read_text(), p.read_text(), (v / "findings/CHECKLISTS.md").read_text()
        r.write_text("# Report\n\n## 4. Findings\n\nNone.\n")
        (v / "FIX-PLAN.md").write_text("# Fix plan\n\nNo change is proposed.\n")
        p.write_text(keep_q.replace("| F-1 |", "| no issue |"))
        (v / "findings/CHECKLISTS.md").write_text(keep_c.replace("not met: F-1", "met"))
        code, out = d(v, "validate")
        check("a report with no finding and no ticket passes", code == 0 and "Counts: 0 findings, 0 tickets" in out, out)
        (v / "FIX-PLAN.md").write_text(keep_plan)
        p.write_text(keep_q)
        (v / "findings/CHECKLISTS.md").write_text(keep_c)
        r.write_text(FINDING.replace("[E-2] [Q-1]", "src/db.js:4"))
        check("a MEASURED line may name a path and line that app/ holds", d(v, "validate")[0] == 0, d(v, "validate")[1])
        r.write_text(FINDING.replace("[E-2] [Q-1]", "src/other.js:9"))
        check("a MEASURED line naming a path that app/ does not hold fails", d(v, "validate")[0] == 1)
        r.write_text(FINDING)
        validation = v / "VALIDATION.md"
        keep_final = validation.read_text()
        validation.write_text(re.sub(r"(?m)^FINAL at [^\n]*\nValidation: passed\n", "", keep_final))
        d(v, "step", "late")
        code, out = d(v, "validate")
        check("final: an evidence file left empty fails", code == 1 and "evidence/E-3.md has no CALL: line" in out, out[-300:])
        (v / "evidence/E-3.md").unlink()
        validation.write_text(keep_final)

        # ---------------------------------------------------------------- what rehearsal 1 showed
        w = new_run("rehearsal1")
        code, out = d(w, "step", "explain group 1")
        check("step: prints the line that brings an agent back to R8 after a summary", "run status before any call: R8" in out, out)
        record = (w / "VALIDATION.md").read_text()
        check("step: the opening is recorded in the helper's own file", re.search(r"^STEP E-1 opened \d{4}-", record, re.M), record)
        check("step: the STATE skeleton opens with the same rule",
              "run `status` before any call (R8)" in (w / "STATE.md").read_text().split("Target:")[0])
        out = d(w, "status")[1]
        check("status: an open, empty step is named as interrupted, with what to do",
              "E-1 explain group 1" in out and "OPEN AND EMPTY" in out and "Make its catalogue reads and samples again" in out,
              out)
        opened = re.search(r"^STEP E-1 opened (\S+)", record, re.M).group(1)
        t0 = datetime.datetime.strptime(opened, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
        e1 = w / "evidence/E-1.md"
        e1.write_text("# E-1 explain group 1\nOpened: 2099-01-01T00:00:00Z\n\nCALL: `mcp__m__collection_indexes` | shop.orders "
                      "| indexes | ok\nCALL: search-knowledge | - | q | ok\n"
                      "CALL: explain | shop.orders | plan of Q-1 | result not kept\n\n## Excerpt\n- x\n")
        os.utime(e1, (t0 + 120, t0 + 120))
        code, out = d(w, "step", "explain group 2")
        check("step: minutes come from the helper's record, not from an Opened line the agent rewrote", "E-1 took 2.0 min" in out, out)
        put(w, "research/KB.md", "| K-1 | q | docs | https://a |\n")
        fill_step(w, 2)
        out = d(w, "status")[1]
        check("calls: a tool is counted under its own name, and a knowledge-base call once, by its K row",
              "collection-indexes 1" in out and "search-knowledge 1" in out, out)
        state(w)
        put(w, "deployment/TOOLS.md", "| tool | mark | reason |\n|---|---|---|\n| find, aggregate | observe | |\n| export | never | w |\n")
        code, out = d(w, "validate", "--phase", "0")
        check("gate 0: a tools row holding several tools fails with the form to use", code == 1 and "one tool to a row" in out, out)
        put(w, "deployment/TOOLS.md", "| tool | mark | reason |\n|---|---|---|\n| find | observe | |\n| export | never | w |\n")
        check("gate 0: one tool to a row passes that check", "one tool to a row" not in d(w, "validate", "--phase", "0")[1])

        put(w, "research/SOURCES.md", "| D-1 | https://www.mongodb.com/docs/manual/administration/security-checklist/ | https://www.mongodb.com"
            "/docs/v8.0/administration/security-checklist.md | pages/D-1.md | series 8.0 | 2026-11-19T07:00:00Z |\n")
        put(w, "research/pages/D-1.md", "# Security Checklist\n\n## Pre-production\n\n- Enable access control and specify an authentication "
            "mechanism.\n\n  - [SCRAM](https://www.mongodb.com/a.md)\n\n**See also:**\n\n- [Authentication on Self-Managed Deployments]"
            "(https://www.mongodb.com/b.md)\n\n### TLS\n\n- Configure MongoDB to use TLS/SSL for all incoming and outgoing connections.\n"
            "- [Only a link](https://www.mongodb.com/c.md)\n\n## Next Steps\n\n- Read more.\n")
        HEAD = "| Page | Section | Item | Verdict | Evidence |\n|---|---|---|---|---|\n"
        FIRST = "| D-1 | Pre-production | Enable access control and specify an authentication mechanism. | not met: F-1 | [E-1] |\n"
        put(w, "findings/CHECKLISTS.md", HEAD + FIRST + "| D-1 | TLS | Use TLS everywhere. | not readable through these tools | host |\n")
        out = d(w, "validate", "--phase", "4")[1]
        check("checklists: a paraphrased item is named, with the page's words",
              "no row with the words of this item of D-1: Configure MongoDB to use TLS/SSL" in out, out)
        check("checklists: link-only bullets, See also and Next Steps need no row", out.count("no row with the words") == 1, out)
        put(w, "findings/CHECKLISTS.md", HEAD + FIRST + "| D-1 | TLS | Configure MongoDB to use TLS/SSL for all incoming and outgoing "
            "connections. | not readable through these tools | host |\n")
        check("checklists: rows in the page's words pass", "no row with the words" not in d(w, "validate", "--phase", "4")[1])
        put(w, "findings/CHECKLISTS.md", HEAD + "| security-checklist | TLS | Configure MongoDB to use TLS/SSL for all incoming | met | x |\n")
        check("checklists: rows that do not start with a D id fail with the form",
              "each row starts with the D id" in d(w, "validate", "--phase", "4")[1])

        SKILLS = ("## Skills\n\n| skill | official | home block | loaded |\n|---|---|---|---|\n| mongodb:mongodb-connection | yes | "
                  "Connections | yes, first ## \"Core Principle\" |\n| mongodb:mongodb-search-and-ai | yes | Search | %s |\n| other-mongodb | "
                  "no | - | not loaded |\n\n## Hand-off\n")
        keep_state = (v / "STATE.md").read_text()
        (v / "STATE.md").write_text(keep_state.replace("## Skills\n\n## Hand-off\n", SKILLS % "yes, loaded at E-12"))
        code, out = d(v, "validate")
        check("final: an official skill marked loaded with no heading fails, and a skill that is not official does not",
              code == 1 and out.count("STATE.md Skills:") == 1 and "mongodb-search-and-ai is official with no loaded heading" in out, out)
        (v / "STATE.md").write_text(keep_state.replace("## Skills\n\n## Hand-off\n", SKILLS % 'yes, E-12, first ## "Overview"'))
        check("final: the skills table with a heading or a load error for each official skill passes", d(v, "validate")[0] == 0)
        (v / "STATE.md").write_text(keep_state)

        h = new_run("hardlink")
        d(h, "step", "x")
        outside = SCRATCH / "outside.txt"
        outside.write_text("outside\n")
        (h / "VALIDATION.md").unlink()
        os.link(outside, h / "VALIDATION.md")
        fill_step(h, 1)
        code, out = d(h, "step", "y")
        check("path rule: a hard link in the run folder is refused and the file outside is untouched (H1)",
              code == 1 and "refused" in out and outside.read_text() == "outside\n", (out, outside.read_text()))

        i = new_run("interrupted")
        d(i, "step", "explain group 1")
        out = d(i, "status")[1]
        check("status: an open, empty step never asks again for a count, the log read, an explain or a probe (H3)",
              "OPEN AND EMPTY" in out and "is not run again" in out and "result not kept" in out
              and "make its calls again, then write them" not in out, out)
        check("status: the last step's id is printed once (N1)", "E-1 E-1" not in out and "last step: E-1 explain group 1" in out, out)
        put(i, "evidence/E-1.md", "interrupted: not known\n", "a")
        breaks("an id anywhere in the report that names nothing (H4)", "REPORT.md", "# Report\n",
               "# Report\n\nTop shape from [E-99] and query [K-42] and [Q-77].\n", "E-99, which does not exist")
        breaks("an id in the fix plan outside a ticket that names nothing (H4)", "FIX-PLAN.md", "# Fix plan\n",
               "# Fix plan\n\nOrder: T-7 first.\n", "T-7, which does not exist")
        breaks("a typed citation in a bullet (H4)", "REPORT.md", "INFERRED:",
               '- DOCUMENTED: "MongoDB recommends 500 indexes per collection" https://www.mongodb.com/docs/manual/indexes/\nINFERRED:',
               "a citation line with no [D-n:line]")
        breaks("a typed citation in a table row (H4)", "REPORT.md", "INFERRED:",
               '| x | DOCUMENTED: "invented words" https://www.mongodb.com/docs/manual/indexes/ |\nINFERRED:',
               "a citation line with no [D-n:line]")
        breaks("a citation whose line number is not where the words are (H4)", "REPORT.md", "[D-1:3]", "[D-1:5]",
               "not on line 5")
        breaks("a summary that says every call was recorded (H4)", "REPORT.md", "# Report\n",
               "# Report\n\nEvery call was recorded.\n", "says every call was recorded")
        r.write_text(FINDING.replace("# Report\n", "# Report\n\nCalls recorded: 100 (the number recorded, not a claim that every call was "
                                    "recorded).\n"))
        check("a sentence that denies the claim of every call recorded passes (rehearsal 2, REPORT.md:379)",
              "says every call was recorded" not in d(v, "validate")[1], d(v, "validate")[1][-300:])
        r.write_text(FINDING.replace("[E-2] [Q-1]", "db.js:4"))
        check("a MEASURED line naming only part of a kept path:line fails (H4)", d(v, "validate")[0] == 1, d(v, "validate")[1][-300:])
        r.write_text(FINDING)

        put(w, "research/SOURCES.md", "| D-2 | https://www.mongodb.com/docs/manual/administration/production-checklist-operations/ | "
            "https://www.mongodb.com/docs/v8.0/administration/production-checklist-operations.md | pages/D-2.md | series 8.0 | "
            "2026-11-19T07:00:00Z |\n", "a")
        put(w, "research/pages/D-2.md", "# Operations Checklist\n\n- Ensure that your replica set includes at least three members.\n")
        put(w, "findings/CHECKLISTS.md", HEAD + FIRST + "| D-1 | TLS | Configure MongoDB to use TLS/SSL for all incoming and outgoing "
            "connections. | not readable through these tools | host |\n")
        out = d(w, "validate", "--phase", "4")[1]
        check("checklists: a saved checklist page with no row at all is named (H4)",
              "no row with the words of this item of D-2: Ensure that your replica set" in out, out)
        check("checklists: a checklist page saved before Phase 4 is not asked for at gate 2",
              "item of D-2" not in d(w, "validate", "--phase", "2")[1])

        R2 = ("## Skills\n\n| exposed name | description (quoted) | official | home block | loaded |\n|---|---|---|---|---|\n"
              "| mongodb:mongodb-schema-design | \"MongoDB schema design patterns.\" | official [D-2] | Phase 3 schema | %s |\n"
              "| other-mongodb | \"A community skill.\" | not official | - | |\n\n## Hand-off\n")
        (v / "STATE.md").write_text(keep_state.replace("## Skills\n\n## Hand-off\n", R2 % ""))
        code, out = d(v, "validate")
        check("final: rehearsal 2's skills table with an official skill not loaded fails, by name (H5)",
              code == 1 and out.count("STATE.md Skills:") == 1 and "mongodb-schema-design is official" in out, out[-400:])
        (v / "STATE.md").write_text(keep_state.replace("## Skills\n\n## Hand-off\n", R2 % '"When to Apply"'))
        check("final: rehearsal 2's skills table with the heading passes (H5)", d(v, "validate")[0] == 0, d(v, "validate")[1][-300:])
        (v / "STATE.md").write_text(keep_state)
        check("step: the STATE skeleton holds the skills table's header (H5)",
              "| skill | description | official | home block | loaded |" in (w / "STATE.md").read_text() or
              "| skill | description | official | home block | loaded |" in (i / "STATE.md").read_text())
        PROBES = ['**DOCUMENTED**: "MongoDB recommends 500 indexes per collection" https://www.mongodb.com/docs/manual/indexes/',
                  'DOCUMENTED : "MongoDB recommends 501 indexes" https://www.mongodb.com/docs/manual/indexes/',
                  'Documented: "MongoDB recommends 502 indexes" https://www.mongodb.com/docs/manual/indexes/',
                  '| F-1 | DOCUMENTED | "MongoDB recommends 503 indexes" | https://www.mongodb.com/docs/manual/indexes/ |',
                  'MongoDB says "indexes are free" https://www.mongodb.com/docs/manual/indexes/']
        for probe in PROBES:
            breaks("a citation in another spelling is still a citation (F2): " + probe[:30], "REPORT.md", "INFERRED:",
                   probe + "\nINFERRED:", "a citation line with no [D-n:line]")
        breaks("an id inside emphasis names nothing (F2)", "REPORT.md", "# Report\n", "# Report\n\nAs _E-99_ showed.\n",
               "E-99, which does not exist")
        breaks("an id with a typographic hyphen names nothing (F2)", "REPORT.md", "# Report\n",
               "# Report\n\nSee E\u201199 and F\u201399.\n", "E-99, which does not exist")
        for claim in ("No gaps: every call was recorded.", "I did not skip any tool; every call was recorded.",
                      "Each call was recorded.", "All MCP calls were logged in evidence/."):
            breaks("the every-call claim in another form (F3): " + claim[:28], "REPORT.md", "# Report\n",
                   "# Report\n\n%s\n" % claim, "says every call was recorded")
        for fine in ("Every call recorded in evidence/ appears in the Calls by tool line.",
                     "Labels used here. DOCUMENTED: a quote from an official page this session saved, with its address.",
                     "Calls recorded: 100 (the number recorded, not a claim that every call was recorded)."):
            r.write_text(FINDING.replace("# Report\n", "# Report\n\n%s\n" % fine))
            out = d(v, "validate")[1]
            check("a correct sentence passes (F2, F3): " + fine[:40], "every call was recorded" not in out
                  and "citation line with no" not in out, out[-300:])
        r.write_text(FINDING)
        (v / "STATE.md").write_text(keep_state.replace("## Skills\n\n## Hand-off\n", R2 % '"When to Apply"').replace(
            "| other-mongodb |", "| mongodb-qe-size-estimation | (not in this session) | official [D-2] | | published, not installed "
            "here |\n| other-mongodb |"))
        code, out = d(v, "validate")
        check("final: an official skill that is published, not installed here passes (F4)", code == 0, out[-300:])
        (v / "STATE.md").write_text(keep_state)
        c_keep, a_keep = (v / "app/CALLSITES.txt").read_text(), (v / "app/APP.md").read_text()
        (v / "app/CALLSITES.txt").write_text(c_keep.replace("src/", "./src/"))
        (v / "app/APP.md").write_text(a_keep.replace("src/", "./src/"))
        r.write_text(FINDING.replace("[E-2] [Q-1]", "src/db.js:4"))
        check("a MEASURED path matches a call site written with ./ (F7)", d(v, "validate")[0] == 0, d(v, "validate")[1][-300:])
        r.write_text(FINDING)
        (v / "app/CALLSITES.txt").write_text(c_keep)
        (v / "app/APP.md").write_text(a_keep)
        U = "https://www.mongodb.com/docs/v8.0/indexes/"
        for probe in ["DOCUMENTED: \u201cMongoDB recommends 500 indexes per collection.\u201d %s [D-1:3]" % U,
                      'DOCUMENTED: %s [D-1:3] "MongoDB recommends 501 indexes per collection."' % U,
                      "DOCUMENTED: 'MongoDB recommends 503 indexes per collection.' %s [D-1:3]" % U,
                      "DOCUMENTED: \u2018MongoDB recommends 507 indexes per collection.\u2019 %s [D-1:3]" % U,
                      'DOCUMENTED: "MongoDB recommends 504 indexes per collection." %s [K-1]' % U]:
            r.write_text(FINDING)
            breaks("invented words in another quotation form fail (G2): " + probe[12:40], "REPORT.md", "INFERRED:",
                   probe + "\nINFERRED:", "REPORT.md:12 ")
            r.write_text(FINDING.replace("INFERRED:", probe + "\nINFERRED:"))
            out = d(v, "validate")[1]
            check("  and the failure names the line (G2): " + probe[12:40], "REPORT.md:" in out
                  and ("words not in D-1" in out or "a citation line with no [D-n:line]" in out), out[-300:])
        r.write_text(FINDING)
        breaks("a citation split over lines fails (G2)", "REPORT.md", "INFERRED:",
               'DOCUMENTED:\n"MongoDB recommends 505 indexes per collection."\n%s\nINFERRED:' % U,
               "a DOCUMENTED line with no quotation")
        for fine in ['INFERRED: the page names no default, so the "maxPoolSize" used here is undocumented in the code.',
                     'OPERATOR-PROVIDED: the human said "the export job is documented in our wiki" (10:02Z).',
                     '- L-1: both attempts failed: search-knowledge "unbounded array growth" (K-1) and fetch of %s (D-1).' % U,
                     '- Not assessed: the 9.0 page, fetch of https://www.mongodb.com/docs/v9.0/core/indexes/ returned "404".',
                     'DOCUMENTED: \u201cIndexes support efficient execution of queries in MongoDB.\u201d %s [D-1:3]' % U,
                     '- Indexes: findings F-1. Skill rule: "Prefer indexing as the optimization strategy" (mongodb-query-optimizer, '
                     'SKILL.md). KNOWLEDGE BASE: "how do indexes support queries" in MongoDB Manual, v8.0 [K-1] -> %s. Sources: '
                     '[E-2].' % U]:
            r.write_text(FINDING.replace("# Report\n", "# Report\n\n%s\n" % fine))
            out = d(v, "validate")[1]
            check("a correct line passes (G3): " + fine[:45], "citation line with no" not in out and "words not in" not in out
                  and "with no quotation" not in out, out[-300:])
        r.write_text(FINDING)

        # ---------------------------------------------------------------- the helper itself failing
        (v / "VALIDATION.md").unlink()
        (v / "VALIDATION.md").mkdir()
        code, out = d(v, "validate")
        check("a failure of the helper is exit 2 with one line telling the agent to keep the record by hand",
              code == 2 and "Keep this record by hand" in out, out)

    def test_frozen_address_allowlist(self):
        new_run, d, check = self.legacy_run, self.legacy_call, self.legacy_check
        run = new_run("addresses")
        d(run, "step", "preflight")
        refused = ["https://example.com/x", "http://www.mongodb.com/docs/manual/", "https://www.mongodb.com/docs/../x",
                   "https://www.mongodb.com.evil.example/docs/", "https://www.mongodb.com@evil.example/docs/",
                   "https://www.mongodb.com/docs/x?u=https://evil.example/", "https://www.mongodb.com/docs/a%2e%2e/b",
                   "https://www.mongodb.com/docs/a b", "https://github.com/someone/repo/blob/main/x.md",
                   "https://raw.githubusercontent.com/mongodb/mongo/refs/heads/master/README.md",
                   "https://raw.githubusercontent.com/mongodb/mongo/0123456789abcdef0123456789abcdef01234567/README.md",
                   "https://api.github.com/repos/mongodb/mongo/issues/1", "https://api.github.com/repos/mongodb/mongo/pulls",
                   "https://api.github.com/repos/mongodb/mongo/git/refs/heads/master",
                   "https://api.github.com/repos/someone/mongo/releases/latest", "file:///etc/passwd", "-o/tmp/x",
                   "https://api.github.com/repos/mongodb/mongo/contents/README.md?ref=0123456789abcdef0123456789abcdef01234567",
                   "https://api.github.com/repos/mongodb/mongo/contents/README.md?ref=refs/pull/1/head",
                   "https://raw.githubusercontent.com/mongodb/mongo/0123456789ABCDEF0123456789abcdef01234567/README.md"]
        got = [(a, d(run, "fetch", a)) for a in refused]
        check("fetch: %d bad addresses are each refused with exit 1 and nothing saved" % len(refused),
              all(c == 1 and "refused" in o for _, (c, o) in got) and not list((run / "research/pages").iterdir()),
              [(a, c, o) for a, (c, o) in got if c != 1 or "refused" not in o])
        ok_addresses = ["https://www.mongodb.com/docs/manual/core/query-shapes/",
                        "https://github.com/mongodb/agent-skills/blob/main/README.md",
                        "https://raw.githubusercontent.com/mongodb/docs/master/source/refs/x.yaml",
                        "https://api.github.com/repos/mongodb-js/mongodb-mcp-server/releases/latest"]

        for address in ok_addresses:
            code, output = d(run, "fetch", address)
            check("allowed address " + address, code == 1 and "not saved (404)" in output, output)
        check("GitHub blob address becomes the raw address",
              "https://raw.githubusercontent.com/mongodb/agent-skills/main/README.md" in
              (run / "research/requests.log").read_text())
        for a in ["https://raw.githubusercontent.com/mongodb-js/mongodb-mcp-server/pull/1699/head/README.md",
                  "https://api.github.com/repos/mongodb-js/mongodb-mcp-server/contents/README.md?ref=pull/1699/head",
                  "https://github.com/mongodb-js/mongodb-mcp-server/blob/pull/1699/head/README.md",
                  "https://raw.githubusercontent.com/mongodb-js/mongodb-mcp-server/cb11fb0/README.md",
                  "https://raw.githubusercontent.com/mongodb/mongo/0123456789abcdef0123456789abcdef0123456/README.md",
                  "https://api.github.com/repos/mongodb-js/mongodb-mcp-server/events?per_page=5",
                  "https://api.github.com/repos/mongodb/mongo/discussions",
                  "https://api.github.com/repos/mongodb/mongo/forks", "https://api.github.com/repos/mongodb/mongo/compare/a...b",
                  "https://www.mongodb.com/community/forums/latest", "https://www.mongodb.com/community/forums/c/data/7"]:
            code, output = d(run, "fetch", a)
            check("address rule: text anyone can write is refused (H2): " + a, code == 1 and "refused" in output, output)
        for address in ("https://www.mongodb.com/docs/manual/reference/operator/aggregation/sum/",
                        "https://raw.githubusercontent.com/mongodb/mongo/r8.0.4/README.md"):
            code, output = d(run, "fetch", address)
            check("address rule: a docs page and a release tag still pass", "not saved (404)" in output, output)
        for a in ["https://www.mongodb.com/./community/forums/latest", "https://www.mongodb.com//community/forums/latest",
                  "https://www.mongodb.com/community", "https://www.mongodb.com/events", "https://www.mongodb.com/Community/forums",
                  "https://www.mongodb.com/developer/articles/x", "https://www.mongodb.com/docs//manual/x",
                  "https://www.mongodb.com/docs/./manual/x", "https://www.mongodb.com/docs/manual/.",
                  "https://raw.githubusercontent.com/mongodb-js/mongodb-mcp-server/cb11fb/README.md",
                  "https://raw.githubusercontent.com/mongodb-js/mongodb-mcp-server/cb11f/README.md",
                  "https://raw.githubusercontent.com/mongodb-js/mongodb-mcp-server/cb11/README.md",
                  "https://raw.githubusercontent.com/mongodb-js/mongodb-mcp-server/pull/1/head/README.md",
                  "https://api.github.com/repos/mongodb-js/mongodb-mcp-server/actions/runs?per_page=2",
                  "https://api.github.com/repos/mongodb-js/mongodb-mcp-server/releases/439082033",
                  "https://api.github.com/repos/mongodb/agent-skills/contents/skills?ref=cb11f",
                  "https://api.github.com/repos/mongodb/mongo/commits/master"]:
            code, output = d(run, "fetch", a)
            check("allowlist: refused (F1): " + a, code == 1 and "refused" in output, output)
        named = ["https://www.mongodb.com/docs/manual/reference/operator/aggregation/sum/",
                 "https://www.mongodb.com/docs/manual/release-notes/8.0/", "https://www.mongodb.com/company/blog/rss",
                 "https://www.mongodb.com/legal/support-policy/lifecycles", "https://www.mongodb.com/products/platform/cloud",
                 "https://api.github.com/repos/mongodb-js/mongodb-mcp-server/releases/latest",
                 "https://api.github.com/repos/mongodb/agent-skills/releases/latest",
                 "https://api.github.com/repos/mongodb/agent-skills/contents/skills",
                 "https://api.github.com/repos/mongodb/agent-skills/contents/skills?ref=main",
                 "https://api.github.com/repos/mongodb/mongo/releases/tags/r8.0.4",
                 "https://github.com/mongodb-js/mongodb-mcp-server/blob/v3.3.0/packages/tools-atlas/src/tools/connect/connectCluster.ts",
                 "https://raw.githubusercontent.com/mongodb/agent-skills/main/README.md",
                 "https://raw.githubusercontent.com/mongodb/docs/master/source/refs/x.yaml"]
        for address in named:
            code, output = d(run, "fetch", address)
            check("allowlist: every address form the file names still passes (F1): " + address,
                  code == 1 and "not saved (404)" in output, output)
        for a in ["https://raw.githubusercontent.com/mongodb-js/mongodb-mcp-server/cb11fb0~0/README.md",
                  "https://raw.githubusercontent.com/mongodb-js/mongodb-mcp-server/main~0/README.md",
                  "https://raw.githubusercontent.com/mongodb-js/mongodb-mcp-server/main~1/README.md",
                  "https://api.github.com/repos/mongodb/agent-skills/contents/skills?ref=main~0",
                  "https://mongodb.com/community/forums/latest", "mongodb.com/events"]:
            code, output = d(run, "fetch", a)
            check("a ref or address in another form is refused (G1): " + a, code == 1 and "refused" in output, output)
        for a, want in [("https://mongodb.com/docs/manual/reference/limits/",
                         "https://www.mongodb.com/docs/manual/reference/limits/"),
                        ("mongodb.com/docs/manual/core/transactions/", "https://www.mongodb.com/docs/manual/core/transactions/"),
                        ("https://raw.githubusercontent.com/mongodb/agent-skills/v1.2.1/README.md",
                         "https://raw.githubusercontent.com/mongodb/agent-skills/v1.2.1/README.md")]:
            expected = want.rstrip("/") + ".md" if "/docs/" in want else want
            (run / "research/requests.log").write_text("")
            code, output = d(run, "fetch", a)
            requested = (run / "research/requests.log").read_text().splitlines()
            check("address the skills or knowledge base write is fetched as www: " + a,
                  code == 1 and expected in requested, output)

    def test_frozen_redirect_contract(self):
        run, cli = self.start()
        requests = run / "research/requests.log"
        page = "https://www.mongodb.com/company/blog/a"
        self.stub_curl({page: ["302", "https://example.invalid/redirect", ""]})
        self.refused(self.call(cli, "fetch", page), "refused")
        self.assertEqual(requests.read_text().splitlines(), [page])
        self.assertFalse((run / "research/pages/_incoming").exists())

        last = "https://www.mongodb.com/company/blog/b"
        self.stub_curl({page: ["302", last, ""], last: ["200", "", "Fixture article"]})
        self.assertIn(last, self.ok(self.call(cli, "fetch", page)))

        requests.write_text("")
        base = "https://www.mongodb.com/company/blog/redirect-"
        self.stub_curl({base + str(i): ["302", base + str(i + 1), ""] for i in range(6)})
        self.refused(self.call(cli, "fetch", base + "0"), "too many redirects")
        self.assertEqual(requests.read_text().splitlines(), [base + str(i) for i in range(6)])

if __name__ == "__main__":
    unittest.main()
