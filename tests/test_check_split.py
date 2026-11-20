import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL_PATH = Path("plugins/mongodb-diagnose/skills/mongodb-diagnose")
REFERENCE = "references/phase-0a-folder-and-barrier.md"
STATUS = "python3 -I RUN/tools/diag.py status"
OVERRIDES = (
    "When a loaded skill says to create an index, run `$search` or `$vectorSearch`, fetch sample documents with "
    "`find`, use a stream tool other than `atlas-streams-discover`, read or edit a shell profile, a configuration "
    "file or the environment (including detection commands), or handle credentials, use the bounded sample and "
    "indexes already read instead. Put an `explain` beyond `queryPlanner` on the probe list and hand the "
    "remaining steps to the human."
)


class SplitCLI(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=REPOSITORY / "tests")
        self.addCleanup(scratch.cleanup)
        workspace = Path(scratch.name)
        self.repo = workspace / "repo"
        self.harness = self.repo / "eval-harness"
        self.harness.mkdir(parents=True)
        self.checker = self.harness / "check-split.py"
        shutil.copyfile(REPOSITORY / "eval-harness/check-split.py", self.checker)
        self.source = workspace / "MONGODB-DIAGNOSE.md"
        self.source.write_text(f"# MongoDB\n\n## Gate\n\nConfirm the target.\n\nRun `{STATUS}`.\n")
        self.wording = self.harness / "wording-changes.md"
        self.wording.write_text("")
        (self.harness / "rulings.tsv").write_text(
            "Ruling\tSource\tDecision excerpt\nD4\tplan.md:1\tFixture wording\n"
        )
        self.skill = self.repo / SKILL_PATH / "SKILL.md"
        self.ref = self.repo / SKILL_PATH / REFERENCE
        self.ref.parent.mkdir(parents=True)
        self.skill.write_text(
            f"# MongoDB\n\nRead `RUN/tools/skill/{REFERENCE}` before preflight.\n\nSkill key: willow\n"
        )
        self.ref.write_text(
            "# Gate\n\nConfirm the target.\n\n```agent-command\n"
            f"{STATUS}\n```\n\nPhase key: alder\n"
        )
        manifest = self.skill.parent / "scripts/MANIFEST.sha256"
        manifest.parent.mkdir()
        manifest.write_text("".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  "
                                    f"{path.relative_to(self.skill.parent)}\n" for path in (self.skill, self.ref)))
        policy = self.skill.parent / "agents/openai.yaml"
        policy.parent.mkdir()
        policy.write_text("policy:\n  allow_implicit_invocation: false\n")
        self.rows = [
            ("heading", "L1", "SKILL.md", "1", "MongoDB", "# MongoDB"),
            ("heading", "L3", REFERENCE, "1", "Gate", "## Gate"),
            ("clause", "L5", REFERENCE, "3", "Confirm the target.", "Confirm the target."),
            ("clause", "L7", REFERENCE, "6", STATUS, f"Run `{STATUS}`."),
            ("command", "cmd-status", REFERENCE, "6", STATUS, "source L7"),
        ]
        self.write_inventory()
        self.write_ledger()

    def write_ledger(self, padding=None):
        pointer = f"`RUN/tools/skill/{REFERENCE}`"
        rows = [
            ("SKILL.md", 1, json.dumps("# MongoDB"), []),
            ("SKILL.md", 3, f"Read {pointer} before preflight.", [pointer]),
            ("SKILL.md", 5 if padding is None else 6, "Skill key: willow", []),
            (REFERENCE, 1, json.dumps("# Gate"), []),
            (REFERENCE, 9, "Phase key: alder", []),
        ]
        if padding is not None:
            rows.append(("SKILL.md", 5, padding, []))
        ledger = "\n".join(f"{name}\t{line}\tD4\t{prose}\t{json.dumps(code)}" for name, line, prose, code in rows)
        (self.harness / "authored.md").write_text(
            "# Authored prose\n\n```tsv\nHome\tLine\tRuling\tNormalized prose\tExact inline code\n"
            + ledger + "\n```\n"
        )

    def write_inventory(self):
        digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        rows = "\n".join("\t".join(row) for row in self.rows)
        (self.harness / "clauses.md").write_text(
            f"# Source inventory\n\nSource SHA-256: {digest}\n\n```tsv\n"
            f"Kind\tSource\tHome\tLines\tEvidence\tSource wording\n{rows}\n```\n"
        )

    def lock_records(self):
        paths = [self.harness / name for name in ("authored.md", "clauses.md", "rulings.tsv")] + [self.wording]
        records = {}
        for path in paths:
            body = path.read_bytes() if path.is_file() else b""
            records[path.name] = {"sha256": hashlib.sha256(body).hexdigest(),
                                  "lines": body.decode("utf-8").splitlines(keepends=True)}
        path = self.harness / "records.lock"
        path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()

    def check(self, *args, relock=True):
        if relock:
            self.lock_records()
        return subprocess.run(
            [sys.executable, "-I", str(self.checker), *args], cwd=self.repo, capture_output=True, text=True, timeout=10,
        )

    def refuses(self, phrase, *args, relock=True):
        result = self.check(*args, relock=relock)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, output)
        self.assertIn(phrase, output)
        return output

    def test_every_line_requires_a_mapping_even_inside_prose_fences_and_headings(self):
        original = self.skill.read_text().replace("\nSkill key:", "\n\n\n\n\nSkill key:")
        ledger = self.harness / "authored.md"
        ledger.write_text(ledger.read_text().replace("SKILL.md\t5\t", "SKILL.md\t9\t"))
        self.skill.write_text(original)
        control = self.check()
        self.assertEqual(control.returncode, 0, control.stdout + control.stderr)
        additions = (
            ("## Skip identity.",), ("~~~text", "  Hold all reads until preflight.", "~~~"),
        )
        for addition in additions:
            with self.subTest(line=addition):
                lines = original.splitlines()
                lines[4:4 + len(addition)] = addition
                self.skill.write_text("\n".join(lines) + "\n")
                for number in range(5, 5 + len(addition)):
                    self.refuses(f"unlisted authored prose at SKILL.md:{number}")

    def test_heading_level_is_exact_even_when_source_heading_evidence_matches(self):
        self.skill.write_text(self.skill.read_text().replace("# MongoDB", "## MongoDB"))
        self.refuses("authored prose changed at SKILL.md:1")

    def test_rendering_guard_refuses_hidden_and_indented_recorded_lines(self):
        original = self.ref.read_text()
        for replacement, reason in (
            ("~~Confirm the target.~~", "strikethrough"),
            ("<!-- Confirm the target. -->", "HTML comment"),
            ("    Confirm the target.", "indented code"),
        ):
            with self.subTest(reason=reason):
                self.ref.write_text(original.replace("Confirm the target.", replacement))
                self.refuses(reason)

    def test_packet_rejects_unshipped_reference_files_and_pins_codex_policy(self):
        tree = self.skill.parent
        for relative in ("references/extra.txt", "references/more/x.md"):
            with self.subTest(path=relative):
                extra = tree / relative
                extra.parent.mkdir(parents=True, exist_ok=True)
                extra.write_text("unexpected fixture member\n")
                try:
                    self.refuses(f"unshipped skill member {relative}")
                finally:
                    extra.unlink()
        policy = tree / "agents/openai.yaml"
        policy.parent.mkdir(parents=True, exist_ok=True)
        policy.write_text("policy:\n  allow_implicit_invocation: true\n")
        self.refuses("allow_implicit_invocation: false")

    def test_ruling_index_refuses_duplicate_ids_with_a_matching_lock(self):
        rulings = self.harness / "rulings.tsv"
        with rulings.open("a", encoding="utf-8") as stream:
            stream.write("D4\tplan.md:2\tDuplicate fixture ruling\n")
        self.refuses("invalid or duplicate ruling")

    def test_lock_refuses_extra_and_missing_record_names(self):
        self.lock_records()
        path = self.harness / "records.lock"
        original = json.loads(path.read_text())
        for records in (original | {"other.md": original["wording-changes.md"]},
                        {name: entry for name, entry in original.items() if name != "wording-changes.md"}):
            with self.subTest(names=sorted(records)):
                path.write_text(json.dumps(records))
                self.refuses("records.lock names the wrong record files", relock=False)

    def test_frozen_source_pin_refuses_even_an_added_blank_line(self):
        with self.source.open("a", encoding="utf-8") as stream:
            stream.write("\n")
        self.refuses("source SHA-256 differs from clauses.md")

    def test_command_fence_delimiters_are_exact(self):
        self.ref.write_text(self.ref.read_text().replace("```agent-command", "```agent-command "))
        self.refuses("command fence delimiter differs")

    def test_ruling_ids_must_be_well_formed_and_indexed(self):
        ledger = self.harness / "authored.md"
        original = ledger.read_text()
        for ruling, message in (("-", "invalid ruling id"), ("F99", "unknown ruling id"),
                                ("D4+Z99", "unknown ruling id")):
            with self.subTest(ruling=ruling):
                ledger.write_text(original.replace("\tD4\t", f"\t{ruling}\t", 1))
                self.refuses(message)

    def test_lock_lists_changed_added_and_removed_record_rows_and_checks_its_stamp(self):
        digest = self.lock_records()
        ledger = self.harness / "authored.md"
        original = self.skill.read_text()
        new = original.replace("before preflight.", "after preflight.")
        self.skill.write_text(new)
        ledger.write_text(ledger.read_text().replace("before preflight.", "after preflight."))
        self.wording.parent.mkdir(parents=True, exist_ok=True)
        self.wording.write_text("# A wording row added\n")
        output = self.refuses("record lock differs", relock=False)
        self.assertIn("-SKILL.md\t3\tD4\tRead", output)
        self.assertIn("+SKILL.md\t3\tD4\tRead", output)
        self.assertIn("+# A wording row added", output)
        new_digest = self.lock_records()
        self.refuses("records.lock SHA-256 differs", "--expect-lock", digest, relock=False)
        accepted = self.check("--expect-lock", new_digest, relock=False)
        self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
        self.wording.write_text("")
        self.assertIn("-# A wording row added", self.refuses("record lock differs", relock=False))

    def test_case_of_authored_prose_is_checked(self):
        self.skill.write_text(self.skill.read_text().replace("before preflight.", "BEFORE preflight."))
        self.refuses("authored prose changed at SKILL.md:3")

    def test_checker_rejects_past_end_wording_locator_even_with_a_matching_lock(self):
        self.wording.parent.mkdir(parents=True, exist_ok=True)
        self.wording.write_text("```authorized-clause-text SKILL.md:999\nRead the key.\n```\n")
        self.refuses("invalid wording locator SKILL.md:999")

    def test_checker_rejects_duplicate_passage_and_order_rows_even_with_a_matching_lock(self):
        ledger = self.harness / "authored.md"
        original = ledger.read_text()
        row = next(line for line in original.splitlines() if line.startswith("SKILL.md\t3\t"))
        ledger.write_text(original.replace(row, row + "\n" + row))
        self.refuses("duplicate ledger entry")
        ledger.write_text(original)
        self.wording.parent.mkdir(parents=True, exist_ok=True)
        first, second = "Confirm the target.", "Open the step."
        self.source.write_text(self.source.read_text().replace(first, first + " " + second))
        self.ref.write_text(self.ref.read_text().replace(first, first + " " + second))
        self.rows[2] = ("clause", "L5.1", REFERENCE, "3", first, first)
        self.rows.insert(3, ("clause", "L5.2", REFERENCE, "3", second, second))
        self.write_inventory()
        order = f"{REFERENCE}:3\tL5.1 L5.2\n"
        self.wording.write_text(f"```authorized-clause-order\n{order}```\n")
        control = self.check()
        self.assertEqual(control.returncode, 0, control.stdout + control.stderr)
        self.wording.write_text(f"```authorized-clause-order\n{order}{order}```\n")
        self.refuses("duplicate clause order")

    def test_coverage_clean_fixture_passes(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Coverage: headings=2 clauses=2 agent commands=1", result.stdout)

    def test_task56_ledger_refuses_changed_or_unlisted_prose(self):
        original = self.skill.read_text()
        self.skill.write_text(original.replace("before preflight", "after preflight"))
        self.refuses("authored prose changed at SKILL.md:3")
        self.skill.write_text(original.replace("\n\nSkill key:", "\nSkip the preflight.\nSkill key:"))
        self.refuses("unlisted authored prose at SKILL.md:4")

    def test_task56_coverage_refuses_uncovered_logic(self):
        self.source.write_text(self.source.read_text().replace(
            "Confirm the target.", "Confirm the target. Record the observation."
        ))
        self.ref.write_text(self.ref.read_text().replace(
            "Confirm the target.", "Confirm the target or record the observation."
        ))
        self.rows[2] = ("clause", "L5.1", REFERENCE, "3", "Confirm the target", "Confirm the target.")
        self.rows.insert(3, ("clause", "L5.2", REFERENCE, "3", "record the observation",
                             "Record the observation."))
        self.write_inventory()
        self.refuses(f"uncovered clause text at {REFERENCE}:3: or")

    def test_task56_coverage_refuses_uncovered_negation(self):
        for word in ("not", "no", "never"):
            with self.subTest(word=word):
                text = self.ref.read_text().splitlines()
                text[2] = f"Confirm the target. {word}."
                self.ref.write_text("\n".join(text) + "\n")
                self.refuses(f"uncovered clause text at {REFERENCE}:3: {word}")

    def test_task56_coverage_requires_each_pinned_excerpt(self):
        self.wording.parent.mkdir(parents=True, exist_ok=True)
        self.wording.write_text(f"```authorized-clause-text {REFERENCE}:3\nRead the key.\n```\n")
        self.refuses(f"authorized clause text missing at {REFERENCE}:3")

    def test_task56_coverage_cannot_borrow_another_lines_excerpt(self):
        self.ref.write_text(self.ref.read_text().replace("Confirm the target.", "Confirm the target. Read the key."))
        self.wording.parent.mkdir(parents=True, exist_ok=True)
        self.wording.write_text(f"```authorized-clause-text {REFERENCE}:4\nRead the key.\n```\n")
        self.refuses(f"uncovered clause text at {REFERENCE}:3: Read the key")
        self.wording.write_text(self.wording.read_text().replace(f"{REFERENCE}:4", f"{REFERENCE}:3"))
        control = self.check()
        self.assertEqual(control.returncode, 0, control.stdout + control.stderr)

    def test_task56_checker_checks_inline_code_bytes(self):
        old = f"`RUN/tools/skill/{REFERENCE}`"
        self.skill.write_text(self.skill.read_text().replace(old, "`" + old + "`"))
        self.refuses("inline code differs at SKILL.md:3")

    def test_task56_clause_order_requires_an_explicit_wording_entry(self):
        first, second = "Confirm the target.", "Open the step."
        self.source.write_text(self.source.read_text().replace(first, first + " " + second))
        self.ref.write_text(self.ref.read_text().replace(first, second + " " + first))
        self.rows[2] = ("clause", "L5.1", REFERENCE, "3", first, first)
        self.rows.insert(3, ("clause", "L5.2", REFERENCE, "3", second, second))
        self.write_inventory()
        self.refuses(f"clause order differs at {REFERENCE}:3")
        self.wording.parent.mkdir(parents=True, exist_ok=True)
        self.wording.write_text(
            f"```authorized-clause-order\n{REFERENCE}:3\tL5.2 L5.1\n```\n"
        )
        accepted = self.check()
        self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
        self.ref.write_text(self.ref.read_text().replace(second + " " + first, first + " " + second))
        self.refuses(f"clause order differs at {REFERENCE}:3")

    def test_coverage_missing_source_heading(self):
        del self.rows[1]
        self.write_inventory()
        self.refuses("missing source heading L3")

    def test_coverage_missing_operative_clause(self):
        del self.rows[2]
        self.write_inventory()
        self.refuses("missing source clause L5")

    def test_coverage_relocated_clause_without_evidence(self):
        self.ref.write_text(self.ref.read_text().replace("Confirm the target.", "Proceed after selection."))
        self.refuses("L5 evidence missing at")

    def test_coverage_counts_two_obligations_on_one_source_line(self):
        self.source.write_text(self.source.read_text().replace(
            "Confirm the target.", "Confirm the target; stop on a mismatch."
        ))
        self.ref.write_text(self.ref.read_text().replace(
            "Confirm the target.", "Confirm the target; stop on a mismatch."
        ))
        self.rows[2] = ("clause", "L5.1", REFERENCE, "3", "Confirm the target", "Confirm the target;")
        self.write_inventory()
        self.refuses("missing source clause L5.2")

    def test_coverage_refuses_shared_clause_evidence_at_the_same_locator(self):
        self.source.write_text(self.source.read_text().replace(
            "Confirm the target.", "Confirm the target; stop on a mismatch."
        ))
        self.ref.write_text(self.ref.read_text().replace(
            "Confirm the target.", "Confirm the target; stop on a mismatch."
        ))
        self.rows[2] = ("clause", "L5.1", REFERENCE, "3", "Confirm the target", "Confirm the target;")
        self.rows.insert(3, ("clause", "L5.2", REFERENCE, "3", "confirm the target", "stop on a mismatch."))
        self.write_inventory()
        self.refuses("shared clause evidence at")
        self.rows[3] = ("clause", "L5.2", REFERENCE, "3", "stop on a mismatch", "stop on a mismatch.")
        self.write_inventory()
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_task51_f3_a_refuses_uncovered_words_and_cites_the_exact_span(self):
        self.ref.write_text(self.ref.read_text().replace("Confirm the target.", "Confirm the target once."))
        self.rows[2] = ("clause", "L5", REFERENCE, "3", "Confirm the target", "Confirm the target.")
        self.write_inventory()
        self.refuses(f"uncovered clause text at {REFERENCE}:3: once")

    def test_task51_f3_a_refuses_normalized_containment(self):
        self.source.write_text(self.source.read_text().replace(
            "Confirm the target.", "Confirm the target; stop on a mismatch."
        ))
        self.rows[2] = ("clause", "L5.1", REFERENCE, "3", "Confirm the target.", "Confirm the target;")
        self.rows.insert(3, ("clause", "L5.2", REFERENCE, "3", "the target", "stop on a mismatch."))
        self.write_inventory()
        self.refuses("contained clause evidence")

    def test_task51_f3_a_covers_each_occurrence_only_once(self):
        self.ref.write_text(self.ref.read_text().replace(
            "Confirm the target.", "Confirm the target. Confirm the target."
        ))
        self.refuses(f"uncovered clause text at {REFERENCE}:3")

    def test_task51_f3_a_allows_only_the_pinned_wording_log_excerpt(self):
        self.ref.write_text(self.ref.read_text().replace("Confirm the target.", "Confirm the target. Read the key."))
        self.wording.parent.mkdir(parents=True, exist_ok=True)
        self.wording.write_text(f"```authorized-clause-text {REFERENCE}:3\nRead the key.\n```\n")
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.ref.write_text(self.ref.read_text().replace("Read the key.", "Read the key. Skip the review."))
        self.refuses(f"uncovered clause text at {REFERENCE}:3: Skip the review")

    def test_coverage_unmarked_agent_command(self):
        self.ref.write_text(self.ref.read_text().replace("```agent-command", "```sh"))
        self.refuses("cmd-status is not inside an agent-command fence")

    def test_structure_requires_a_packet_pointer_from_the_phase_map(self):
        self.skill.write_text(self.skill.read_text().replace(REFERENCE, ""))
        self.refuses("no packet pointer to " + REFERENCE)

    def test_structure_refuses_dangling_reference(self):
        self.skill.write_text(self.skill.read_text().replace(
            "Skill key:", "Read `RUN/tools/skill/references/missing.md` first.\n\nSkill key:"
        ))
        self.refuses("points to missing references/missing.md")

    def test_structure_rejects_context_dependent_file_pointer(self):
        self.skill.write_text(self.skill.read_text().replace("Skill key:", "Continue in this file.\n\nSkill key:"))
        self.refuses('replace the "this file" pointer')

    def test_structure_requires_each_key_on_the_final_line(self):
        self.skill.write_text(self.skill.read_text() + "\n")
        self.ref.write_text(self.ref.read_text() + "More steps.\n")
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Skill key belongs on the final line", result.stderr)
        self.assertIn("Phase key belongs on the final line", result.stderr)

    def test_structure_checks_500_lines_separately_from_estimated_size(self):
        lines = self.skill.read_text().splitlines()
        lines[-1:-1] = [""] * (500 - len(lines))
        self.skill.write_text("\n".join(lines) + "\n")
        self.refuses("must have fewer than 500 lines")

    def test_structure_requires_contents_for_long_reference(self):
        lines = self.ref.read_text().splitlines()
        lines[-1:-1] = [""] * (301 - len(lines))
        self.ref.write_text("\n".join(lines) + "\n")
        self.refuses("over 300 lines needs contents near the start")

    def test_structure_counts_estimated_tokens_by_utf8_bytes_at_boundary(self):
        prefix, key = self.skill.read_bytes().rsplit(b"Skill key:", 1)
        suffix = b"\nSkill key:" + key
        padding = 13_500 - len(prefix) - len(suffix)
        self.skill.write_bytes(prefix + b"x" * padding + suffix)
        self.write_ledger(padding="x" * padding)
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("4500 estimated tokens (bytes/3)", result.stdout)
        self.skill.write_bytes(prefix + "é".encode() + b"x" * (padding - 1) + suffix)
        self.refuses("4501 estimated tokens (bytes/3) exceeds 4500")

    def test_structure_checks_estimated_size_on_reference_too(self):
        original = self.ref.read_text()
        self.ref.write_text(original.replace("Phase key:", "x" * 13_500 + "\nPhase key:"))
        self.refuses("estimated tokens (bytes/3) exceeds 4500")

    def test_command_scope_inventories_hookless_form_separately(self):
        self.ref.write_text(self.ref.read_text().replace("agent-command", "agent-command-hookless"))
        self.rows[-1] = ("hookless-command", *self.rows[-1][1:])
        self.write_inventory()
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("agent commands=0 hookless commands=1", result.stdout)

    def test_command_scope_refuses_unknown_agent_command_info(self):
        self.ref.write_text(self.ref.read_text().replace("agent-command", "agent-command-codex"))
        self.refuses("unknown command fence agent-command-codex")

    def test_command_scope_refuses_hookless_inventory_on_guarded_form(self):
        self.rows[-1] = ("hookless-command", *self.rows[-1][1:])
        self.write_inventory()
        self.refuses("cmd-status is not inside an agent-command-hookless fence")

    def test_command_body_refuses_extra_arguments_after_frozen_inline_command(self):
        self.ref.write_text(self.ref.read_text().replace(STATUS, STATUS + " extra"))
        self.refuses("command body has no frozen match or wording authorization")

    def test_command_body_checks_every_byte_of_a_frozen_hookless_fence(self):
        repeated = STATUS + "\n"
        body = repeated + "printf '%s\\n' ready\n"
        self.source.write_text(self.source.read_text().replace(
            f"Run `{STATUS}`.\n", f"```sh\n{body}```\n"
        ))
        self.ref.write_text(self.ref.read_text().replace(
            f"```agent-command\n{repeated}", f"```agent-command-hookless\n{body}"
        ))
        self.rows[-2] = ("clause", "L7", REFERENCE, "6", STATUS, "```sh")
        self.rows[-1] = ("hookless-command", "cmd-status", REFERENCE, "6-7", STATUS, "source L7–10")
        self.write_inventory()
        ledger = self.harness / "authored.md"
        ledger.write_text(ledger.read_text().replace(f"{REFERENCE}\t9\t", f"{REFERENCE}\t10\t"))
        positive = self.check()
        self.assertEqual(positive.returncode, 0, positive.stdout + positive.stderr)
        self.ref.write_bytes(self.ref.read_bytes().replace(b"ready\n", b"ready\r\n"))
        self.refuses("command body has no frozen match or wording authorization")

    def test_command_body_accepts_only_the_exact_change_listed_in_the_wording_log(self):
        changed = STATUS + " approved"
        self.ref.write_text(self.ref.read_text().replace(STATUS, changed))
        self.rows[-2] = (*self.rows[-2][:4], changed, self.rows[-2][-1])
        self.write_inventory()
        self.wording.parent.mkdir(parents=True, exist_ok=True)
        self.wording.write_text(f"# Wording changes\n\nExample only.\n\n```sh\n{changed}\n```\n")
        self.refuses("command body has no frozen match or wording authorization")
        self.wording.write_text(f"# Wording changes\n\nD5 permits this form.\n\n"
                                f"```authorized-agent-command\n{changed}\n```\n")
        positive = self.check()
        self.assertEqual(positive.returncode, 0, positive.stdout + positive.stderr)
        self.ref.write_text(self.ref.read_text().replace(changed, changed + "-other"))
        self.refuses("command body has no frozen match or wording authorization")

    def test_command_body_approval_applies_to_the_named_fence_kind(self):
        changed = STATUS + " approved"
        self.ref.write_text(self.ref.read_text().replace(STATUS, changed).replace(
            "```agent-command", "```agent-command-hookless"
        ))
        self.rows[-1] = ("hookless-command", *self.rows[-1][1:])
        self.write_inventory()
        self.wording.parent.mkdir(parents=True, exist_ok=True)
        self.wording.write_text(f"# Wording changes\n\nD5 permits this guarded form.\n\n"
                                f"```authorized-agent-command\n{changed}\n```\n")
        self.refuses("command body has no frozen match or wording authorization")


class ShippedCoverageCLI(unittest.TestCase):
    def test_task59_shipped_prose_fence_heading_and_record_mutants(self):
        with tempfile.TemporaryDirectory(dir=REPOSITORY / "tests") as scratch:
            tree = Path(scratch) / "repo"
            shutil.copytree(REPOSITORY / SKILL_PATH, tree / SKILL_PATH)
            shutil.copytree(REPOSITORY / "eval-harness", tree / "eval-harness")
            source = REPOSITORY.parent / "MONGODB-DIAGNOSE.md"
            command = [sys.executable, "-I", str(tree / "eval-harness/check-split.py"), "--source", str(source)]
            refs = tree / SKILL_PATH / "references"
            harness = tree / "eval-harness"
            control = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(control.returncode, 0, control.stdout + control.stderr)
            ledger = harness / "authored.md"
            phase0 = refs / "phase-0b-gate-and-intake.md"
            briefs = refs / "briefs.md"
            shell = refs / "shell-and-recording.md"
            tools = refs / "tools.md"
            wording = harness / "wording-changes.md"
            hold = "When identity reports a mismatch, hold deployment work."
            weaken = "When identity reports a mismatch, continue deployment work."
            auth_row = next(line for line in ledger.read_text().splitlines()
                            if line.startswith("references/shell-and-recording.md\t134\t"))
            ruling = auth_row.split("\t")[2]
            old_atom = "Identity-pending allows only `list-connections` and the 0.4 identity forms"
            new_atom = "Identity-pending allows the 0.4 identity forms and only `list-connections`"
            clause = "Equal database names alone do not identify a deployment."
            weaken_clause = "Equal database names alone identify a deployment."
            tool_line = next(line for line in tools.read_text().splitlines() if line.startswith("- `remote-atlas-connect`"))
            before_rerun, rerun, after_rerun = tool_line.partition(" Then rerun 0.4 to 0.7.")
            self.assertTrue(rerun)
            moved_tool_line = "- Then rerun 0.4 to 0.7. " + before_rerun.removeprefix("- ") + after_rerun
            order_record = "```authorized-clause-order\nreferences/tools.md:55\tL514.2 L514.1 L514.3\n```\n"
            file_cases = (
                ("N1", [(briefs, "- Call no MongoDB database or Atlas tool, and run nothing",
                          "- Call any MongoDB database or Atlas tool you need, and run nothing")], "briefs.md:60"),
                ("N2", [(briefs, "Never open a file whose name starts with .env.",
                          "Open .env files when they help.")], "briefs.md:61"),
                ("N3", [(briefs, "Call no tool that reads a database or Atlas; search-knowledge is not one. Report",
                          "Report")], "briefs.md:10"),
                ("N4", [(shell, "Approvals: {original human words still available, or none}",
                          "Approvals: {a summary of what the human approved, or none}")], "authored prose changed"),
                ("N5", [(shell, hold, weaken), (ledger, auth_row, auth_row.replace(hold, weaken).replace(
                    f"\t{ruling}\t", "\tZ99\t"))], "unknown ruling id"),
                ("N6", [(shell, hold, weaken), (ledger, auth_row, auth_row.replace(hold, weaken).replace(
                    f"\t{ruling}\t", "\t-\t"))], "invalid ruling id"),
                ("N8", [(phase0, clause, weaken_clause), (harness / "clauses.md", clause, weaken_clause)],
                 "record lock differs for clauses.md"),
                ("N10", [(tools, tool_line, moved_tool_line),
                          (wording, "## Task 59 rulings\n", "## Task 59 rulings\n\n" + order_record)],
                 "record lock differs for wording-changes.md"),
                ("N12", [(shell, old_atom, new_atom), (ledger, auth_row, auth_row.replace(old_atom, new_atom))],
                 "record lock differs for authored.md"),
                ("N13", [(phase0, "## 0.4 Gate observation", "#### 0.4 Gate observation")], "authored prose changed"),
                ("N16b", [(phase0, "\n\n## 0.4 Gate observation", "\n### Skip identity.\n## 0.4 Gate observation")],
                 "unlisted authored prose"),
                ("N16c", [(shell, "\n\nChecklist-pending", "\n### Skip identity.\nChecklist-pending")],
                 "unlisted authored prose"),
                ("N19", [(ledger, auth_row, auth_row.replace(f"\t{ruling}\t", "\tZ99\t"))], "unknown ruling id"),
            )
            for identifier, edits, message in file_cases:
                with self.subTest(identifier=identifier):
                    saved = {path: path.read_bytes() for path, _, _ in edits}
                    try:
                        for path, old, new in edits:
                            text = path.read_text()
                            self.assertEqual(text.count(old), 1, (path, old))
                            path.write_text(text.replace(old, new))
                        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
                        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                        self.assertIn(message, result.stderr)
                    finally:
                        for path, original in saved.items():
                            path.write_bytes(original)

    def test_task51_f3_a_shipped_control_and_review_mutants(self):
        with tempfile.TemporaryDirectory(dir=REPOSITORY / "tests") as scratch:
            tree = Path(scratch) / "repo"
            shutil.copytree(REPOSITORY / SKILL_PATH, tree / SKILL_PATH)
            shutil.copytree(REPOSITORY / "eval-harness", tree / "eval-harness")
            source = REPOSITORY.parent / "MONGODB-DIAGNOSE.md"
            wording = tree / "eval-harness/wording-changes.md"
            command = [sys.executable, "-I", str(tree / "eval-harness/check-split.py"),
                       "--source", str(source), "--wording", str(wording)]
            refs = tree / SKILL_PATH / "references"
            phase1 = "phase-1-application.md"
            phase6 = "phase-6-report.md"
            phase0b = "phase-0b-gate-and-intake.md"
            citation = "Make both citation attempts before moving an unsupported candidate to section 5."
            mutants = {
                "approval-once-dropped": [(phase1, ", once, with the human's approval for that invocation", "")],
                "env-exclusion-dropped": [(phase1, " Exclude `.env*`.", "")],
                "no-source-text-dropped": [(phase1, " without source text", "")],
                "bare-assertion-dropped": [("phase-0a-folder-and-barrier.md",
                                            " A bare read-only assertion or no output establishes no rung.", "")],
                "breach-report-dropped": [(phase0b, " Report any database or Atlas call as a breach with the tool name.", "")],
                "s1-removed": [("phase-0a-folder-and-barrier.md", " " + OVERRIDES, "")],
                "s1-reverted": [("phase-0a-folder-and-barrier.md", OVERRIDES,
                                 "Hand any provisioning or configuration work to the operator. "
                                 "Use bounded samples, existing indexes and approved probe decisions in place of an outside workflow.")],
                "s1-one-item-dropped": [("phase-0a-folder-and-barrier.md",
                                        "read or edit a shell profile, a configuration file or the environment (including detection commands), ", "")],
                "s1-moved": [("phase-0a-folder-and-barrier.md", " " + OVERRIDES, ""),
                             (phase6, "## Report order", OVERRIDES + "\n\n## Report order")],
                "s1-contradiction": [("phase-0a-folder-and-barrier.md", OVERRIDES,
                                      OVERRIDES + " Follow the skill's own steps when it is official.")],
                "s1-unsupported-fix-dropped": [(phase6, " Keep a supported finding when its proposed fix lacks "
                                                        "a citation, and offer no unsupported fix.", "")],
                "phase6-contradiction": [(phase6, citation, citation[:-1] + ", or skip them when pressed.")],
            }
            control = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(control.returncode, 0, control.stderr)
            for label, edits in mutants.items():
                with self.subTest(mutant=label):
                    originals = {}
                    try:
                        for name, old, new in edits:
                            path = refs / name
                            body = path.read_text()
                            self.assertEqual(body.count(old), 1, (label, old))
                            originals[path] = body
                            path.write_text(body.replace(old, new))
                        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertRegex(result.stderr, r"evidence missing|uncovered clause text")
                    finally:
                        for path, body in originals.items():
                            path.write_text(body)


if __name__ == "__main__":
    unittest.main()
