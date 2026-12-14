"""Portable split checks; --maintainer also runs v1's complete test_check_split.py."""

from contextlib import redirect_stdout
from hashlib import sha256
import io
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


REPOSITORY = Path(__file__).resolve().parents[1]
CHECKER = REPOSITORY / "eval-harness/check-split.py"
CHECK = runpy.run_path(str(CHECKER))
REFERENCE = "references/phase-0a-folder-and-barrier.md"
SKILL = f"# MongoDB\n\nRead `RUN/tools/skill/{REFERENCE}` before preflight.\n\nSkill key: willow\n"
PHASE = "# Gate\n\nConfirm the target.\n\nPhase key: alder\n"


class Structure(unittest.TestCase):
    def problems(self, skill=SKILL, phase=PHASE):
        with redirect_stdout(io.StringIO()):
            problems = CHECK["check_structure"]({"SKILL.md": skill.encode(), REFERENCE: phase.encode()})
        return "\n".join(problems)

    def test_shipped_control(self):
        result = subprocess.run([sys.executable, "-I", CHECKER], text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("packet verified", result.stdout)

    def test_map_links_and_packet_root(self):
        self.assertEqual(self.problems(), "")
        self.assertIn("no packet pointer", self.problems(SKILL.replace(REFERENCE, "")))
        self.assertIn("packet reference root", self.problems(SKILL.replace("RUN/tools/skill/", "")))
        self.assertIn("points to missing", self.problems(phase=PHASE.replace("target", "`references/missing.md`")))

    def test_key_location_unique_and_outside_examples(self):
        self.assertIn("Skill key belongs on the final line", self.problems(SKILL + "\n"))
        self.assertIn("Phase key belongs on the final line", self.problems(phase=PHASE + "More steps.\n"))
        self.assertIn("Phase key belongs on the final line", self.problems(phase=PHASE + "Phase key: alder\n"))
        self.assertIn("Skill key belongs on the final line", self.problems("```\n" + SKILL + "```\n"))

    def test_line_limit_independent_of_utf8_estimate(self):
        size = len(SKILL.splitlines())
        self.assertEqual(self.problems("\n" * (499 - size) + SKILL), "")
        self.assertIn("fewer than 500", self.problems("\n" * (500 - size) + SKILL))
        long_phase = "\n" * 300 + PHASE
        self.assertIn("needs contents", self.problems(phase=long_phase))
        self.assertEqual(self.problems(phase="## Contents\n" + long_phase), "")
        padding = "x" * (13500 - len(SKILL.encode()) - 1)
        self.assertEqual(self.problems(padding + "\n" + SKILL), "")
        self.assertIn("4501 estimated tokens", self.problems("é" + padding[1:] + "\n" + SKILL))
        self.assertIn("exceeds 4500", self.problems(phase="x" * 13500 + "\n" + PHASE))

    def test_rendering_guard_distinguishes_prose_from_examples(self):
        for text, reason in (
            ("~~Confirm~~", "strikethrough"), ("<!-- Confirm -->", "HTML comment"),
            ("    Confirm", "indented code"), ("In this file", "this file"),
        ):
            with self.subTest(reason=reason):
                self.assertIn(reason, self.problems(phase=PHASE.replace("Confirm", text)))
                self.assertEqual(self.problems(phase=f"~~~text\n{text}\n~~~\n" + PHASE), "")

    def test_malformed_command_fences_fail(self):
        for body, reason in (("```sh\n", "unterminated"), ("```agent-command\n\n```\n", "empty command"),
                             ("~~~agent-command\nstatus\n~~~\n", "delimiter differs"),
                             ("```agent-command-hookless \nx\n```\n", "delimiter differs"),
                             ("```agent-command-codex\nx\n```\n", "unknown command")):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, reason):
                self.problems(phase=body + PHASE)


class FrozenV1(unittest.TestCase):
    """Use a synthetic archive so public CI works even in a shallow export."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name).resolve()
        self.source = self.work / "private.md"
        self.source.write_text("original procedure\n")

    def archive(self, programs):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w") as archive:
            for name, body in programs.items():
                member = tarfile.TarInfo(name)
                member.size = len(body)
                archive.addfile(member, io.BytesIO(body))
        return subprocess.CompletedProcess([], 0, stdout=data.getvalue())

    def test_private_mode_demands_frozen_history(self):
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1)) as invoke:
            with self.assertRaisesRegex(ValueError, "requires local history"):
                CHECK["maintainer_check"](self.source, CHECK["V1_LOCK"])
        self.assertIn(CHECK["V1_COMMIT"], invoke.call_args.args[0])
        self.assertNotIn("HEAD", invoke.call_args.args[0])

    def test_private_mode_runs_pinned_programs_outside_checkout(self):
        programs = {name: name.encode() for name in CHECK["V1_PROGRAMS"]}
        archive = self.archive(programs)
        pins = {name: sha256(body).hexdigest() for name, body in programs.items()}
        calls = []

        def invoke(command, *, cwd, **kwargs):
            if command[0] == "git":
                return archive
            self.assertNotEqual(cwd, REPOSITORY)
            self.assertEqual((cwd.parent / "MONGODB-DIAGNOSE.md").read_bytes(), self.source.read_bytes())
            self.assertEqual((cwd / command[2]).read_bytes(), programs[command[2]])
            calls.append(command)

        with patch.dict(CHECK["V1_PROGRAMS"], pins), patch("subprocess.run", side_effect=invoke):
            with redirect_stdout(io.StringIO()):
                CHECK["maintainer_check"](self.source, CHECK["V1_LOCK"])
        self.assertEqual([args[2] for args in calls], list(programs))
        self.assertIn(CHECK["V1_LOCK"], calls[0])

    def test_maintainer_cannot_run_modified_programs_or_escape_snapshot(self):
        for programs, reason in (({name: b"changed" for name in CHECK["V1_PROGRAMS"]}, "program differs"),
                                 ({"../escape": b"no"}, "invalid v1 archive member")):
            with self.subTest(reason=reason), patch("subprocess.run", return_value=self.archive(programs)) as run:
                with self.assertRaisesRegex(ValueError, reason):
                    CHECK["maintainer_check"](self.source, CHECK["V1_LOCK"])
                run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
