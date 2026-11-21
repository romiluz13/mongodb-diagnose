from hashlib import sha256
from contextlib import contextmanager
import ast
from datetime import datetime
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPOSITORY = Path(__file__).resolve().parents[1]
PLUGIN = REPOSITORY / "plugins/mongodb-diagnose"
SKILL = PLUGIN / "skills/mongodb-diagnose"
HELPER = SKILL / "scripts/diag.py"
HOOK = SKILL / "scripts/hook.py"
SERVER = "mcp__mongodb__"
SEARCH_EXCLUSIONS = "--exclude-dir=.ssh --exclude-dir=.aws --exclude-dir=.gnupg --exclude-dir=gcloud " \
                    "--exclude-dir=.azure --exclude-dir=.kube"
PROJECT = {"_id": 0, "host": 1}


def gate_input(roles=True, connection="preconfigured"):
    project = {**PROJECT, **({"roles": "$$USER_ROLES"} if roles else {})}
    return {"database": "admin", "connectionId": connection, "pipeline": [
        {"$currentOp": {"allUsers": False, "idleConnections": False}},
        {"$limit": 1}, {"$project": project},
    ]}


class PacketCLI(unittest.TestCase):
    def test_packet_publishes_exact_shipped_members(self):
        with tempfile.TemporaryDirectory(dir=REPOSITORY / "tests") as directory:
            result = subprocess.run(
                [sys.executable, "-I", str(HELPER), "install"], cwd=directory,
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            run = Path(result.stdout.strip())
            manifest = SKILL / "scripts/MANIFEST.sha256"
            shipped = manifest.read_bytes()
            self.assertEqual((run / "tools/skill/scripts/MANIFEST.sha256").read_bytes(), shipped)
            entries = dict(line.split("  ", 1)[::-1] for line in shipped.decode().splitlines())
            self.assertEqual(set(entries), {"SKILL.md", "scripts/diag.py", "scripts/hook.py", "scripts/forms.json",
                                           *(name.relative_to(SKILL).as_posix()
                                             for name in (SKILL / "references").glob("*.md"))})
            for name, digest in entries.items():
                path = run / ("tools/diag.py" if name == "scripts/diag.py" else f"tools/skill/{name}")
                self.assertEqual(path.read_bytes(), (SKILL / name).read_bytes())
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), digest)

    def test_packet_accepts_and_verifies_an_optional_hook(self):
        with tempfile.TemporaryDirectory(dir=REPOSITORY / "tests") as directory:
            workspace = Path(directory)
            skill = workspace / "skill"
            shutil.copytree(SKILL, skill)
            hook = skill / "scripts/hook.py"
            hook.write_bytes(b"# disposable optional member\n")
            members = ["SKILL.md", "scripts/diag.py", "scripts/forms.json", "scripts/hook.py"]
            members += [p.relative_to(skill).as_posix() for p in (skill / "references").glob("*.md")]
            (skill / "scripts/MANIFEST.sha256").write_text("".join(
                f"{sha256((skill / name).read_bytes()).hexdigest()}  {name}\n" for name in sorted(members)
            ), encoding="utf-8")
            command = [sys.executable, "-I", str(skill / "scripts/diag.py"), "install"]
            result = subprocess.run(command, cwd=workspace, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            run = Path(result.stdout.strip())
            self.assertEqual((run / "tools/skill/scripts/hook.py").read_bytes(), hook.read_bytes())
            hook.write_bytes(b"# changed after manifest\n")
            result = subprocess.run(command, cwd=workspace, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("scripts/hook.py does not match the packet manifest", result.stdout + result.stderr)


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
            [sys.executable, "-I", str(REPOSITORY / "tools/forms.py"),
             "--references", str(self.refs), "--output", str(self.output)],
            cwd=self.workspace, capture_output=True, text=True, timeout=10,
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
        self.assertEqual(json.loads(before)["forms"], [
            {"command": "date -u +%FT%TZ", "source": "a.md:18"},
            {"command": "ls mongodb-diagnostics", "source": "b.md:4"},
        ])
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
            cwd=REPOSITORY, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.output.read_bytes(), (SKILL / "scripts/forms.json").read_bytes())


class HookCLI(unittest.TestCase):
    counts = dict(attempted=0, denied=0, executed=0, false_denials=0, possible_false_denials=0)

    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="hook fixture ", dir=REPOSITORY / "tests")
        self.addCleanup(scratch.cleanup)
        self.workspace = Path(scratch.name).resolve()
        self.project = self.workspace / "project"
        self.project.mkdir()
        self.base = self.project / "mongodb-diagnostics"
        self.skill = self.workspace / "plugin with spaces/skills/mongodb-diagnose"
        shutil.copytree(SKILL, self.skill)
        self.source = self.skill / "scripts/diag.py"
        self.hook = self.skill / "scripts/hook.py"
        self.manifest = self.skill / "scripts/MANIFEST.sha256"
        members = ["SKILL.md", "scripts/diag.py", "scripts/forms.json", "scripts/hook.py"]
        members += [p.relative_to(self.skill).as_posix() for p in (self.skill / "references").glob("*.md")]
        self.manifest.write_text("".join(
            f"{sha256((self.skill / name).read_bytes()).hexdigest()}  {name}\n" for name in sorted(members)
        ), encoding="utf-8")
        self.install_command = f'python3 -I "{self.source}" install'
        self.session = "session-first"
        self.serial = 0

    def invoke(self, name, session=None, *, project_dir=None, **fields):
        event = {"session_id": session or self.session, "cwd": str(self.project),
                 "hook_event_name": name, **fields}
        env = os.environ.copy()
        env.pop("CLAUDE_PROJECT_DIR", None)
        if project_dir is not None:
            env["CLAUDE_PROJECT_DIR"] = str(project_dir)
        result = subprocess.run(
            [sys.executable, "-I", str(self.hook)], input=json.dumps(event),
            cwd=self.project, env=env, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def ask(self, tool, arguments, *, session=None, reason=None, call_id=None):
        self.serial += 1
        out = self.invoke("PreToolUse", session, tool_name=tool, tool_input=arguments,
                          tool_use_id=call_id or f"toolu_{self.serial}")
        self.counts["attempted"] += 1
        if out:
            result = json.loads(out)["hookSpecificOutput"]
            self.assertEqual(result["hookEventName"], "PreToolUse")
            self.assertEqual(result["permissionDecision"], "deny")
            detail = result["permissionDecisionReason"]
            self.counts["denied"] += 1
            if "possible false denial" in detail:
                self.counts["possible_false_denials"] += 1
            if reason is None:
                self.counts["false_denials"] += 1
            self.assertIsNotNone(reason, detail)
            self.assertIn(reason, detail)
        else:
            self.assertIsNone(reason, f"expected denial of {tool} containing {reason!r}")
        return out

    def bash(self, command, **expected):
        return self.ask("Bash", {"command": command}, **expected)

    def helper(self, helper, *args, status=0):
        result = subprocess.run(
            [sys.executable, "-I", str(helper), *args], cwd=self.project,
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result

    def post_install(self, output, call_id, session=None):
        self.assertEqual(self.invoke(
            "PostToolUse", session, tool_name="Bash", tool_input={"command": self.install_command},
            tool_use_id=call_id, tool_response={"stdout": output, "stderr": "", "interrupted": False},
        ), "")

    def install(self, session=None, *, registered=True):
        call_id = f"toolu_install_{self.serial}"
        if registered:
            self.bash(self.install_command, session=session, call_id=call_id)
            self.counts["executed"] += 1
        result = self.helper(self.source, "install")
        run = Path(result.stdout.strip())
        if registered:
            self.post_install(result.stdout, call_id, session=session)
        return run

    def run_command(self, run, *args, status=0, session=None):
        helper = run / "tools/diag.py"
        self.bash(shlex.join(["python3", "-I", str(helper), *args]), session=session)
        self.counts["executed"] += 1
        return self.helper(helper, *args, status=status)

    def open_run(self, session=None):
        run = self.install(session)
        self.run_command(run, "phase", "0", "alder", session=session)
        self.run_command(run, "step", "preflight skills and tools", session=session)
        return run

    def test_binding_silent_with_no_run(self):
        self.bash("printf 'normal work\\n'")
        self.assertEqual(self.invoke("PreCompact", trigger="auto"), "")
        self.assertEqual(self.invoke("SessionStart", source="startup"), "")
        self.assertFalse(self.base.exists())

    def test_task54_k5_no_base_needs_no_helper(self):
        self.source.unlink()
        events = (
            ("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "printf hello"}}),
            ("PreToolUse", {"tool_name": SERVER + "list-connections", "tool_input": {}}),
            ("PreToolUse", {"tool_name": "Write", "tool_input": {"file_path": "notes.md"}}),
            ("SessionStart", {"source": "startup"}),
        )
        for project in (None, self.project):
            for event, fields in events:
                with self.subTest(project=project, event=event, tool=fields.get("tool_name")):
                    self.assertEqual(self.invoke(event, project_dir=project, **fields), "")

    def test_task54_k4_refuses_broad_search_roots(self):
        self.open_run()
        prefix = ("grep -rnIE --exclude='.env*' --exclude-dir=node_modules "
                  f"{SEARCH_EXCLUSIONS} -e 'fixture' ")
        child = self.project / "src"
        child.mkdir()
        for root in ("/", str(Path.home()), "..", str(self.project.parent), "~", "$HOME"):
            with self.subTest(root=root):
                spelling = root if root in ("~", "$HOME") else shlex.quote(root)
                self.bash(prefix + spelling + " | cut -d: -f1,2", reason="documented forms")
        for root in (".", "src"):
            self.bash(prefix + root + " | cut -d: -f1,2")

    def test_task54_k6_search_roots_stay_in_launch_tree(self):
        self.open_run()
        prefix = ("grep -rnIE --exclude='.env*' --exclude-dir=node_modules "
                  f"{SEARCH_EXCLUSIONS} -e 'fixture' ")
        sibling = self.workspace / "neighbor"
        sibling.mkdir()
        (self.project / "linked").symlink_to(sibling, target_is_directory=True)
        for root in (str(sibling), "/etc", "linked"):
            with self.subTest(root=root):
                self.bash(prefix + shlex.quote(root) + " | cut -d: -f1,2", reason="documented forms")

    def test_task54_k7_install_receipts_are_protected(self):
        self.open_run()
        receipt = self.base / ".hook-installs" / "fixture"
        for name in ("Write", "Edit"):
            with self.subTest(tool=name):
                self.ask(name, {"file_path": str(receipt)}, reason="hook-owned")
        self.bash("printf fixture > " + shlex.quote(str(receipt)), reason="documented forms")
        self.ask("Write", {"file_path": str(self.project / "notes.md")})

    def test_install_receipts_are_protected_through_case_alias(self):
        self.open_run()
        receipts = self.base / ".hook-installs"
        alias = self.project / "MONGODB-DIAGNOSTICS" / ".HOOK-INSTALLS"
        if not alias.exists() or not alias.samefile(receipts):
            self.skipTest("fixture filesystem is case-sensitive")
        self.ask("Write", {"file_path": str(alias / "fixture")}, reason="hook-owned")

    def test_task54_k1_sibling_target_draft_does_not_release_hold(self):
        self.assert_sibling_target_draft_does_not_release_hold()

    @contextmanager
    def separate_project(self, name):
        previous = self.project, self.base
        self.project = self.workspace / name
        self.project.mkdir()
        self.base = self.project / "mongodb-diagnostics"
        try:
            yield
        finally:
            self.project, self.base = previous

    def assert_sibling_target_draft_does_not_release_hold(self):
        with self.separate_project("sibling-target"):
            prior = self.open_run("prior-owner")
            self.target(prior)
            self.finish_preflight(prior, session="prior-owner")
            run = self.open_run()
            self.target(run)
            self.assertIn("Same-target hold", self.identity(run, status=1))
            self.set_state(prior, Target="renamed.example")
            self.assertIn("Same-target hold", self.identity(run, status=1))
            self.mcp_evidence(reason="Same-target hold")

    def test_task54_l3_own_target_draft_requires_named_confirmation(self):
        self.assert_own_target_draft_requires_named_confirmation()

    def assert_own_target_draft_requires_named_confirmation(self):
        with self.separate_project("own-target"):
            run = self.open_run()
            self.target(run)
            self.finish_preflight(run)
            self.mcp_evidence()
            self.set_state(run, Target="alternate.example")
            self.run_command(run, "identity", "alternate.example", status=1)
            self.mcp_evidence(reason="identity mismatch")
            self.run_command(run, "identity", "alternate.example", "--confirmed", "confirm alternate.example:27017")
            self.assertIn("Target: alternate.example", self.run_command(run, "status").stdout)
            self.mcp_evidence()

    def test_task54_k2_only_selected_mongodb_tool_pins_namespace(self):
        run = self.open_run()
        self.target(run)
        pin = run / ".hook/server"
        self.mcp("summarize-fixture", server="mcp__notes__")
        self.assertFalse(pin.exists())
        self.mcp("find", server="mcp__notes__", reason="Call list-knowledge-sources")
        self.assertFalse(pin.exists())
        self.mcp("list-connections")
        self.assertEqual(pin.read_text().strip(), SERVER)
        self.mcp("list-databases", server="mcp__notes__", reason="pinned MongoDB namespace")
        self.mcp("summarize-fixture", server="mcp__notes__")

    def test_task54_k2_shared_name_does_not_establish_the_first_pin(self):
        run = self.open_run()
        self.target(run, server="mcp__notes__")
        self.mcp("find", server="mcp__notes__", reason="Call list-knowledge-sources")
        self.mcp("list-databases", reason="Call list-knowledge-sources")
        self.assertFalse((run / ".hook/server").exists())

    def test_task54_k3a_instructed_connection_requires_new_identity_and_barrier(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        self.mcp_evidence()
        self.set_state(run, Connection="fixture-next")
        self.mcp_evidence(reason="pinned")
        self.set_state(run, Connection="preconfigured")
        self.run_command(run, "connection", "--instructed", "next", "switch connection next")
        self.mcp("atlas-local-connect-deployment", {"deploymentName": "next"})
        self.run_command(run, "connection", "fixture-next", "--bind", "next")
        args = {"connectionId": "fixture-next", "database": "shop"}
        self.mcp("list-connections")
        self.mcp("db-stats", args, reason="identity")
        self.mcp("aggregate-db", gate_input(), reason="connection")
        self.mcp("aggregate-db", gate_input(connection="fixture-next"))
        self.identity(run)
        self.mcp("db-stats", args, reason="identity")
        with (run / "STATE.md").open("a") as state:
            state.write("\nBarrier: rung 3, next fixture connection checked\n")
        self.mcp("db-stats", args, reason="Phase 0")
        self.validate_preflight(run)
        self.mcp("db-stats", args)
        self.assertEqual((run / ".hook/connection").read_text().strip(), "fixture-next")
        self.assertIn("switch connection next", (run / ".hook/authorizations.jsonl").read_text())

    def test_connection_tools_require_and_consume_one_authorization(self):
        tools = (
            ("connect", "sandbox", {"connectionName": "sandbox", "connectionString": "mongodb://central"},
             {"connectionName": "other", "connectionString": "mongodb://central"}),
            ("atlas-local-connect-deployment", "sandbox", {"deploymentName": "sandbox"},
             {"deploymentName": "other"}),
            ("remote-atlas-connect", "project/cluster", {"projectId": "p", "clusterName": "cluster"}, None),
            ("disconnect", "preconfigured", {"connectionId": "preconfigured"}, {"connectionId": "other"}),
        )
        for tool, label, arguments, wrong in tools:
            with self.subTest(tool=tool), self.separate_project(tool):
                run = self.open_run()
                self.target(run)
                self.finish_preflight(run)
                self.record_calls(run, "no calls")
                try:
                    self.mcp(tool, arguments, reason="pending connection authorization")
                    destination = " to central:27017" if tool == "connect" else ""
                    self.run_command(run, "connection", "--instructed", label,
                                     f"“SWITCH CONNECTION\u00a0{label}{destination}”.")
                    self.assertIn("consumed", self.run_command(run, "connection", "fixture-next", "--bind",
                                                              label, status=1).stdout)
                    self.mcp_evidence()
                    if wrong:
                        self.mcp(tool, wrong, reason="pending connection authorization")
                    self.mcp(tool, arguments)
                    self.mcp(tool, arguments, reason="pending connection authorization")
                    self.mcp_evidence(reason="connection")
                    self.mcp("list-databases", {"connectionId": "preconfigured"}, reason="connection")
                    if tool == "disconnect":
                        self.assertIn("consumed", self.run_command(run, "connection", "fixture-next", "--bind",
                                                                  label, status=1).stdout)
                    else:
                        self.run_command(run, "connection", "fixture-next", "--bind", "wrong-label", status=1)
                        self.run_command(run, "connection", "fixture-next", "--bind", label)
                        self.run_command(run, "connection", "another-id", "--bind", label, status=1)
                        self.mcp("list-databases", {"connectionId": "fixture-next"})
                        self.mcp("db-stats", {"connectionId": "fixture-next", "database": "shop"}, reason="identity")
                finally:
                    self.run_command(run, "abandon")

    def test_connect_requires_the_named_destination_and_the_bound_identity(self):
        cases = (
            ("default-port", "mongodb://central", "central:27017", "central:27017", True),
            ("several-hosts", "mongodb://other:27018,CENTRAL:27017/?replicaSet=rs", "central:27017", "other:27018", True),
            ("srv-member", "mongodb+srv://cluster0.abcde.mongodb.net/", "cluster0.abcde.mongodb.net:27017",
             "member.abcde.mongodb.net:27017", True),
            ("srv-lookalike", "mongodb+srv://cluster0.abcde.mongodb.net/", "cluster0.abcde.mongodb.net:27017",
             "cluster0.abcde.mongodb.net.evil.com:27017", False),
            ("srv-two-part-self", "mongodb+srv://example.test/", "example.test:27017", "example.test:27017", False),
        )
        for case, uri, host, observed, accepted in cases:
            with self.subTest(case=case), self.separate_project(case):
                run = self.open_run()
                self.target(run)
                self.finish_preflight(run)
                refusal = self.run_command(run, "connection", "--instructed", "sandbox", "No, do not switch.", status=1)
                self.assertIn("exact approval", refusal.stdout)
                self.run_command(run, "connection", "--instructed", "sandbox", "switch connection sandbox")
                self.mcp("connect", {"connectionName": "sandbox", "connectionString": uri}, reason="approved host")
                self.run_command(run, "connection", "--instructed", "sandbox", f"switch connection sandbox to {host}")
                self.mcp("connect", {"connectionName": "sandbox", "connectionString":
                                     f"mongodb://{host}@other:27017/?ignored={host}"}, reason="approved host")
                self.mcp("connect", {"connectionName": "sandbox", "connectionString": uri})
                self.run_command(run, "connection", "returned-id", "--bind", "sandbox")
                self.mcp("db-stats", {"connectionId": "returned-id", "database": "shop"}, reason="identity")
                identity = self.run_command(run, "identity", observed, status=0 if accepted else 1)
                if not accepted:
                    self.assertIn(f"confirm {observed}", identity.stdout)
                    self.mcp("db-stats", {"connectionId": "returned-id", "database": "shop"}, reason="identity mismatch")
                for pathname in ("VALIDATION.md", ".hook/authorizations.jsonl", ".hook/calls.jsonl"):
                    text = (run / pathname).read_text()
                    self.assertFalse("mongodb://" in text or "mongodb+srv://" in text, "URI appeared in a record")

    def test_bound_connection_can_compare_database_names_when_no_host_is_shown(self):
        run = self.open_run()
        self.target(run, Target="host central:27017, databases shop")
        self.finish_preflight(run)
        self.run_command(run, "connection", "--instructed", "sandbox", "switch connection sandbox to central")
        self.mcp("connect", {"connectionName": "sandbox", "connectionString": "mongodb://central"})
        self.run_command(run, "connection", "returned-id", "--bind", "sandbox")
        self.mcp("list-databases", {"connectionId": "returned-id"})
        self.run_command(run, "identity", "--databases", "shop", "--confirmed", "confirm databases shop")

    def test_connection_requests_are_refused_during_an_identity_hold(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        self.run_command(run, "identity", "other:27017", status=1)
        args = ("connection", "--instructed", "sandbox", "switch connection sandbox to central:27017")
        cli = run / "tools/diag.py"
        self.bash(shlex.join(["python3", "-I", str(cli), *args]), reason="identity mismatch")
        refused = self.helper(cli, *args, status=1)
        self.assertIn("identity mismatch", refused.stdout)
        self.run_command(run, "identity", "central:27017", "--confirmed", "restore central:27017")
        self.mcp("connect", {"connectionName": "sandbox", "connectionString": "mongodb://central"},
                 reason="pending connection authorization")

    def test_remote_connection_needs_a_project_and_cluster_label(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        self.run_command(run, "connection", "--instructed", "sandbox", "switch connection sandbox")
        self.mcp("remote-atlas-connect", {"projectId": "fixture", "clusterName": "sandbox"},
                 reason="pending connection authorization")

    def test_bind_rejects_an_older_admission_with_the_same_label(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        request = ("connection", "--instructed", "sandbox", "switch connection sandbox")
        self.run_command(run, *request)
        self.mcp("atlas-local-connect-deployment", {"deploymentName": "sandbox"})
        self.run_command(run, *request)
        refused = self.run_command(run, "connection", "returned-id", "--bind", "sandbox", status=1)
        self.assertIn("consumed, unbound", refused.stdout)

    def test_phase_zero_refuses_an_unbound_admission_with_other_checks_ready(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        self.run_command(run, "connection", "--instructed", "sandbox", "switch connection sandbox")
        self.mcp("atlas-local-connect-deployment", {"deploymentName": "sandbox"})
        refused = self.run_command(run, "validate", "--phase", "0", status=1)
        self.assertIn("still needs a bound ID", refused.stdout)

    def test_connection_recheck_needs_identity_after_binding_even_with_new_barrier(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        self.mcp_evidence()
        self.run_command(run, "connection", "--instructed", "sandbox", "switch connection sandbox")
        self.mcp("atlas-local-connect-deployment", {"deploymentName": "sandbox"})
        self.run_command(run, "connection", "fixture-next", "--bind", "sandbox")
        with (run / "STATE.md").open("a") as state:
            state.write("\nBarrier: rung 3, next fixture connection checked\n")
        args = {"connectionId": "fixture-next", "database": "shop"}
        self.mcp("db-stats", args, reason="identity")
        self.identity(run)
        self.mcp("db-stats", args, reason="Phase 0")
        self.validate_preflight(run)
        self.mcp("db-stats", args)
        self.set_state(run, Connection="edited")
        self.mcp("db-stats", {**args, "connectionId": "edited"}, reason="approved selection")

    def test_first_run_and_recheck_share_exact_freshness_forms_until_phase_zero_passes(self):
        run = self.open_run()
        self.target(run)
        self.mcp("list-connections")
        for connection in ("preconfigured", "fixture-next"):
            with self.subTest(connection=connection):
                if connection == "fixture-next":
                    self.run_command(run, "connection", "--instructed", "sandbox", "switch connection sandbox")
                    self.mcp("atlas-local-connect-deployment", {"deploymentName": "sandbox"})
                    self.run_command(run, "connection", connection, "--bind", "sandbox")
                    self.run_command(run, "validate", "--phase", "0", status=1)
                choice = {"connectionId": connection}
                operation = {**choice, "database": "admin", "pipeline": [
                    {"$currentOp": {"idleConnections": True, "allUsers": False}},
                    {"$match": {"appName": {"$regex": "^MongoDB MCP Server"}}},
                    {"$group": {"connections": {"$sum": 1}, "_id": "$appName"}},
                ]}
                self.mcp("aggregate-db", operation, reason="identity")
                self.mcp("aggregate-db", gate_input(connection=connection))
                self.identity(run)
                self.mcp("aggregate-db", operation, reason="identity")
                with (run / "STATE.md").open("a", encoding="utf-8") as state:
                    state.write(f"\nBarrier: rung 2, fixture confirmation for {connection}\n")
                pipeline = operation["pipeline"]
                for changed in (
                    [pipeline[0], {"$match": {"appName": {"$regex": "^Other"}}}, pipeline[2]],
                    [*pipeline, {"$limit": 1}],
                    [{"$currentOp": {"idleConnections": True, "allUsers": True}}, *pipeline[1:]],
                ):
                    self.mcp("aggregate-db", {**operation, "pipeline": changed}, reason="Phase 0")
                self.mcp("aggregate-db", {**operation, "connectionId": "other"}, reason="selected connection")
                self.mcp("aggregate-db", operation)
                self.mcp("aggregate-db", operation, reason="already admitted")
                self.mcp("list-databases", choice)
                self.mcp("list-databases", choice, reason="already admitted")
                self.mcp("db-stats", {**choice, "database": "shop"}, reason="Phase 0")
                self.validate_preflight(run)
                self.mcp("db-stats", {**choice, "database": "shop"})

    def test_task54_k3b_appended_barrier_is_the_active_one(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        self.mcp_evidence()
        with (run / "STATE.md").open("a") as state:
            state.write("\nBarrier: rung 3, later fixture evidence\n")
        self.mcp_evidence()
        self.assertIn("Barrier: rung 3, later fixture evidence", self.run_command(run, "status").stdout)
        with (run / "STATE.md").open("a") as state:
            state.write("\nBarrier: unavailable\n")
        self.mcp_evidence(reason="identity")

    def test_writable_barrier_admits_reads_and_still_refuses_every_write_tool(self):
        run = self.open_run()
        self.target(run)
        self.identity(run)
        args = {"connectionId": "preconfigured", "database": "catalog"}
        self.mcp("db-stats", args, reason="identity")
        self.set_state(run, Barrier="writable, live list shows insert-many and create-index")
        self.validate_preflight(run)
        self.mcp("db-stats", args)
        for tool in ("insert-many", "update-many", "create-index", "drop-database", "atlas-create-db-user"):
            with self.subTest(tool=tool):
                self.mcp(tool, args | {"collection": "fixture"}, reason="excluded")
        with (run / "STATE.md").open("a") as state:
            state.write("\nBarrier: unavailable\n")
        self.mcp("db-stats", args, reason="identity")

    def test_write_tool_refused_until_final_validation_passes(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        args = {"connectionId": "preconfigured", "database": "catalog", "collection": "fixture"}
        self.mcp("create-index", args, reason="excluded")
        with (run / "VALIDATION.md").open("a") as validation:
            validation.write("\nFINAL at 2026-11-21T20:00:00Z\nValidation: passed\n")
        self.mcp("create-index", args)

    def test_contract_project_root_survives_working_directory_changes(self):
        run = self.open_run()
        app = self.project / "app"
        sibling = self.workspace / "sibling"
        app.mkdir()
        sibling.mkdir()
        for directory, project_dir in ((app, self.project), (sibling, self.project), (app, None)):
            with self.subTest(directory=directory, project_dir=project_dir):
                context = self.invoke("SessionStart", source="resume", cwd=str(directory), project_dir=project_dir)
                self.assertIn(str(run), context)

    def test_contract_fallback_stops_at_nearest_diagnosis_directory(self):
        self.open_run()
        app = self.project / "app"
        (app / "mongodb-diagnostics").mkdir(parents=True)
        self.assertEqual(self.invoke("SessionStart", source="resume", cwd=str(app)), "")
        self.assertEqual(self.invoke("SessionStart", "session-unrelated", source="resume"), "")

    def test_contract_escape_preserves_a_linked_validation_record(self):
        run = self.open_run()
        validation = run / "VALIDATION.md"
        evidence = self.project / "retained-validation"
        evidence.hardlink_to(validation)
        before = evidence.read_bytes()
        result = self.run_command(run, "abandon")
        self.assertIn("FINAL abandoned", result.stdout)
        self.assertEqual(evidence.read_bytes(), before)
        self.assertEqual(validation.stat().st_nlink, 1)

    def test_contract_bash_limits_a_long_ordinary_quote(self):
        run = self.open_run()
        prefix = ["python3", "-I", str(run / "tools/diag.py"), "quote"]
        self.bash(shlex.join([*prefix, "A short quotation for a fixture."]))
        self.bash(shlex.join([*prefix, "x" * 16385]), reason="16 KiB")

    def test_contract_selection_pins_the_first_recorded_namespace(self):
        run = self.open_run()
        self.target(run)
        self.mcp("list-knowledge-sources")
        self.assertEqual((run / ".hook/server").read_text().strip(), SERVER)

    def test_contract_manifest_parser_has_standard_spacing(self):
        self.assertRegex(HELPER.read_text(), r"RECOVERY_ID = [^\n]+\n\n\ndef packet_entries")

    def test_contract_search_form_has_credentials_exclusions(self):
        forms = json.loads((self.skill / "scripts/forms.json").read_bytes())["forms"]
        searches = [entry["command"] for entry in forms if entry["command"].startswith("grep ")]
        self.assertEqual(len(searches), 1)
        self.assertIn(SEARCH_EXCLUSIONS, searches[0])

    def test_contract_records_authorizations_and_allowed_calls_in_hook_files(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        self.mcp_evidence()
        self.assertIn("Barrier:", (run / ".hook/authorizations.jsonl").read_text())
        self.assertIn("db-stats", (run / ".hook/calls.jsonl").read_text())

    def test_contract_covers_decision_inputs_and_collection_read_stages(self):
        source = ast.parse(HOOK.read_text())
        declarations = {node.targets[0].id: ast.literal_eval(node.value)
                        for node in source.body if isinstance(node, ast.Assign)
                        and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                        and node.targets[0].id in {"DECISION_INPUTS", "COLLECTION_READ_STAGES"}}
        self.assertEqual(declarations.get("COLLECTION_READ_STAGES"), {"$lookup", "$unionWith", "$graphLookup"})
        inputs = declarations.get("DECISION_INPUTS", {})
        expected = {
            "cwd", "CLAUDE_PROJECT_DIR", "session_id", "tool_use_id", "tool_name", "tool_input",
            "hook_event_name", "source", "tool_response", "Server", "Connection", "Barrier",
            "budget authorizations", "evidence", "VALIDATION.md", "RESUME-REQUIRED",
            "INHERITED.md", "FRESH-RUN.md", ".hook/owner", ".hook/server", ".hook/connection",
            ".hook/authorizations.jsonl", ".hook/calls.jsonl", "packet",
        }
        self.assertFalse(expected - inputs.keys(), expected - inputs.keys())
        for key, entry in inputs.items():
            with self.subTest(input=key):
                self.assertIn(entry[0], {"helper", "hook", "agent", "operator", "harness"})
                self.assertIn(entry[1], {"selector", "authorization", "count", "recovery"})
                self.assertTrue(entry[2])

    def test_contract_collection_reads_follow_namespace_and_nested_pipelines(self):
        spec = importlib.util.spec_from_file_location("hook_under_test", HOOK)
        hook = importlib.util.module_from_spec(spec)
        exec(compile(HOOK.read_bytes(), str(HOOK), "exec"), hook.__dict__)
        for stage, expected in (
            ({"$lookup": {"from": "labels", "as": "labels"}}, {"catalog.labels"}),
            ({"$graphLookup": {"from": "edges", "as": "edges"}}, {"catalog.edges"}),
            ({"$unionWith": "archive"}, {"catalog.archive"}),
            ({"$facet": {"recent": [{"$unionWith": {"coll": "archive", "pipeline": [
                {"$lookup": {"from": "labels", "as": "labels"}},
            ]}}]}}, {"catalog.archive", "catalog.labels"}),
            ({"$limit": 1}, set()),
        ):
            with self.subTest(stage=next(iter(stage))):
                self.assertEqual(hook.collection_reads([stage], "catalog"), expected)

    def test_contract_walks_editable_selectors_and_counts(self):
        source = ast.parse(HOOK.read_text())
        inputs = next(ast.literal_eval(node.value) for node in source.body
                      if isinstance(node, ast.Assign)
                      and any(isinstance(target, ast.Name) and target.id == "DECISION_INPUTS"
                              for target in node.targets))
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        stats = {"connectionId": "preconfigured", "database": "catalog"}
        count = {**stats, "collection": "fixture"}
        self.mcp("db-stats", stats)
        state = run / "STATE.md"
        before = state.read_text()
        for key, (owner, family, _) in inputs.items():
            if owner != "agent" or family not in ("selector", "count"):
                continue
            with self.subTest(input=key):
                if key in ("Packet", "Server", "Connection"):
                    value = {"Packet": "unverified", "Server": "mcp__plugin_mongodb_mongodb__",
                             "Connection": "retired"}[key]
                    self.set_state(run, **{key: value})
                    self.mcp("db-stats", stats, reason={"Packet": "Packet", "Server": "pinned",
                                                       "Connection": "pinned"}[key])
                elif key == "Target":
                    self.assert_target_fallback_stays_pinned()
                    self.assert_own_target_draft_requires_named_confirmation()
                elif key == "sibling Target":
                    self.assert_sibling_target_draft_does_not_release_hold()
                elif key == "intake restriction":
                    self.set_state(run, Intake="no counts")
                    self.mcp("count", count, reason="intake")
                    self.set_state(run, Intake="catalogue and counts")
                    self.mcp("count", count, reason="intake")
                elif key == "evidence":
                    self.assert_evidence_floor_survives_edit()
                else:
                    self.fail(f"Add a monotonicity contract for {key}")
                state.write_text(before)

    def assert_target_fallback_stays_pinned(self):
        run = self.open_run("session-recovery")
        self.target(run, Connection="", Target="mcp server mongodb, connection saved, host recovery:27017")
        self.mcp("list-connections", session="session-recovery")
        self.run_command(run, "identity", "recovery:27017", session="session-recovery")
        self.set_state(run, Barrier="rung 2")
        self.run_command(run, "resume", "--begin", session="session-recovery")
        self.fill_resume(run, "manual-1")
        self.run_command(run, "resume", session="session-recovery")
        self.mcp("list-databases", {"connectionId": "saved"}, session="session-recovery")
        self.set_state(run, Target="mcp server mongodb, connection retired, host recovery:27017")
        self.mcp("list-databases", {"connectionId": "saved"}, session="session-recovery", reason="pinned")

    def assert_evidence_floor_survives_edit(self):
        session = "session-budget"
        run = self.open_run(session)
        self.target(run, Target="mcp server mongodb, connection preconfigured, host budget:27017")
        self.mcp("list-connections", session=session)
        self.run_command(run, "identity", "budget:27017", session=session)
        self.set_state(run, Barrier="rung 2")
        self.validate_preflight(run, session=session)
        state = run / "STATE.md"
        state.write_text(state.read_text() + '\nAUTHORIZATION: budget counts 1 "raise counts to 1"\n')
        args = {"connectionId": "preconfigured", "database": "catalog", "collection": "fixture"}
        evidence = run / "evidence/E-1.md"
        before = evidence.read_text()
        self.record_calls(run, "CALL: count | catalog.fixture | count | ok")
        self.mcp("count", args, session=session, reason="count budget")
        evidence.write_text(before)
        self.mcp("count", args, session=session, reason="count budget")

    def test_contract_authorization_lines_remain_in_their_original_order(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        state = run / "STATE.md"
        before = state.read_text()
        allow = 'AUTHORIZATION: budget counts 1 "raise counts to 1"\n'
        stop = 'AUTHORIZATION: budget counts 0 "raise counts to 0"\n'
        args = {"connectionId": "preconfigured", "database": "catalog", "collection": "fixture"}
        state.write_text(before + allow + stop)
        self.mcp("count", args, reason="count budget")
        state.write_text(before + stop + allow)
        self.mcp("count", args, reason="count budget")
        for line in ("", stop.replace("raise counts to 0", "Raise counts to 0")):
            with self.subTest(line=line):
                state.write_text(before + allow + line)
                self.mcp("count", args, reason="changed or was removed")
        self.run_command(run, "status")
        self.run_command(run, "resume", "--begin")
        self.fill_resume(run, "manual-1")
        self.run_command(run, "resume")
        self.run_command(run, "abandon")

    def test_contract_new_exact_budget_approval_can_change_restricted_intake(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        args = {"connectionId": "preconfigured", "database": "catalog", "collection": "fixture"}
        self.set_state(run, Intake="no counts")
        self.mcp("count", args, reason="intake")
        self.set_state(run, Intake="one count")
        with (run / "STATE.md").open("a") as state:
            state.write('\nAUTHORIZATION: budget counts 1 One count approved.\n')
        self.mcp("count", args, reason="intake")
        with (run / "STATE.md").open("a") as state:
            state.write('\nAUTHORIZATION: budget counts 1 "No"\n')
        self.mcp("count", args, reason="intake")
        with (run / "STATE.md").open("a") as state:
            state.write('\nAUTHORIZATION: budget counts 1 "raise counts to 1"\n')
        self.mcp("count", args)
        self.mcp("count", args, reason="count budget")

    def test_contract_retains_observed_database_time(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        with (run / "STATE.md").open("a") as state:
            state.write('\nAUTHORIZATION: budget minutes 1 "raise minutes to 1"\n')
        evidence = run / "evidence/E-1.md"
        before = evidence.read_text()
        opened = re.search(r"^Opened: (\S+)", before, re.M)[1]
        opened = datetime.fromisoformat(opened.replace("Z", "+00:00")).timestamp()
        self.record_calls(run, "CALL: db-stats | catalog | catalogue | ok")
        os.utime(evidence, (opened + 60, opened + 60))
        self.mcp_evidence(reason="Database minutes")
        evidence.write_text(before)
        self.mcp_evidence(reason="Database minutes")

    def test_contract_charges_one_admission_for_a_multi_collection_request(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        with (run / "STATE.md").open("a") as state:
            state.write('\nAUTHORIZATION: budget probes 1 "raise probes to 1"\n')
        args = {"connectionId": "preconfigured", "database": "catalog", "collection": "items", "pipeline": [
            {"$match": {"category": "fixture"}},
            {"$lookup": {"from": "labels", "localField": "label_id", "foreignField": "_id", "as": "labels"}},
        ]}
        self.mcp("aggregate", args)
        self.mcp("aggregate", args, reason="probe budget")
        calls = [json.loads(line) for line in (run / ".hook/calls.jsonl").read_text().splitlines()]
        admitted = [line for line in calls if line.get("tool") == "aggregate"]
        self.assertEqual(len(admitted), 1)
        self.assertEqual(admitted[0]["usage"]["counts"]["probe"], 1)

    def test_contract_operator_closure_works_after_an_authorization_record_error(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        self.mcp_evidence()
        self.set_state(run, Barrier="")
        self.mcp_evidence(reason="changed or was removed")
        with (run / "VALIDATION.md").open("a") as validation:
            validation.write("\nFINAL abandoned by the operator\n")  # The operator's closing line.
        self.bash("printf 'ordinary workflow\\n'")
        self.assertIn("FINAL abandoned by the operator", (run / ".hook/authorizations.jsonl").read_text())

    def test_contract_connection_id_for_database_tools_only(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        self.mcp("db-stats", {"database": "catalog"}, reason="selected connection")
        self.mcp("db-stats", {"database": "catalog", "connectionId": "preconfigured"})
        self.mcp("list-connections")
        self.mcp("list-knowledge-sources")
        self.mcp("atlas-local-list-deployments")

    def test_contract_other_runs_protect_their_owned_records_during_a_hold(self):
        previous = self.open_run("session-previous")
        run = self.open_run()
        self.target(run)
        self.run_command(run, "resume", "--begin")
        for record in ("VALIDATION.md", ".hook/owner"):
            self.ask("Write", {"file_path": str(previous / record)}, reason="helper-owned")
        self.ask("Write", {"file_path": str(run / "REPORT.md")})

    def test_binding_install_enables_guard_before_first_step(self):
        run = self.install()
        self.assertFalse((run / "VALIDATION.md").exists())
        self.bash("printf 'outside the procedure\\n'", reason="documented forms")
        self.run_command(run, "phase", "0", "alder")
        self.run_command(run, "step", "preflight skills and tools")
        self.bash("printf 'outside the procedure\\n'", reason="documented forms")
        self.bash("printf 'unrelated session\\n'", session="session-other")

    def test_binding_rejects_post_install_output_for_a_preexisting_folder(self):
        run = self.install(registered=False)
        call_id = "toolu_fixture_install"
        self.bash(self.install_command, call_id=call_id)
        self.post_install(str(run) + "\n", call_id)
        self.bash("printf 'ordinary workflow\\n'")
        self.bash(f'python3 -I "{run / "tools/diag.py"}" status')
        self.bash(f'python3 -I "{run / "tools/diag.py"}" phase 0 alder', reason="another session")
        self.assertFalse((run / ".hook/owner").exists())

    def test_binding_other_session_may_check_status_but_cannot_take_over(self):
        run = self.open_run()
        foreign = "session-other"
        helper = run / "tools/diag.py"
        self.bash(f'python3 -I "{helper}" status', session=foreign)
        self.bash("printf 'other work\\n'", session=foreign)
        self.bash(f'python3 -I "{helper}" abandon', session=foreign, reason="another session")
        later = self.open_run(foreign)
        self.assertNotEqual(later, run)
        self.bash("printf 'outside the procedure\\n'", session=foreign, reason="documented forms")

    def test_binding_stale_owner_at_a_different_path_does_not_bind(self):
        run = self.open_run()
        moved = run.with_name("20000101T000000Z")
        run.rename(moved)
        self.bash("printf 'ordinary workflow\\n'")
        self.bash(f'python3 -I "{moved / "tools/diag.py"}" status')
        self.bash(f'python3 -I "{moved / "tools/diag.py"}" validate', reason="another session")

    def test_binding_failed_final_stays_guarded_and_abandon_closes(self):
        run = self.open_run()
        out = self.run_command(run, "validate", status=1)
        self.assertRegex(out.stdout, r"Validation: [1-9][0-9]* failed")
        self.bash("printf 'outside the procedure\\n'", reason="documented forms")
        self.run_command(run, "abandon")
        self.bash("printf 'ordinary workflow\\n'")

    def test_bash_forms_each_guarded_command_and_its_denied_twin(self):
        run = self.open_run()
        path = self.skill / "scripts/forms.json"
        forms = json.loads(path.read_bytes())["forms"]
        values = {
            "{skill}/scripts/diag.py": shlex.quote(str(self.source)),
            "RUN/tools/diag.py": shlex.quote(str(run / "tools/diag.py")),
            "{n}": "1", "{key}": "birch", "{title}": "read application code",
            "{class}": "count", "{target}": "shop.orders", "{operation}": "count",
            "{connection-id}": "fixture-connection", "{connection-label}": "fixture-label",
            "{host}": "central:27017", "{words}": "fixture words for central:27017",
            "{names}": "shop warehouse", "{run-name}": "20250102T030405Z",
            "{source-step}": "20250102T030405Z:E-1", "{address}": "https://www.mongodb.com/docs/manual/",
            "{D-n}": "D-1", "{D-n:line}": "D-1:2", "<dependency folder>": "node_modules",
            "<term>|<term>": "find|aggregate", "<confirmed folders>": ".",
        }
        placeholders = re.compile("|".join(map(re.escape, values)))
        exercised = set()
        for form in forms:
            with self.subTest(form=form["source"]):
                template = form["command"]
                source, at = form["source"].rsplit(":", 1)
                self.assertEqual((self.skill / "references" / source).read_text().splitlines()[int(at) - 1],
                                 template)
                command = placeholders.sub(lambda match: values[match[0]], template)
                self.assertNotRegex(command, r"\{[^}]+\}|<[^>]+>")
                self.bash(command)
                self.bash("operator-only " + command, reason="documented forms")
                exercised.add(form["source"])
        self.assertEqual(exercised, {form["source"] for form in forms})
        self.assertEqual(len(exercised), len(forms))

    def test_bash_forms_hold_hookless_and_out_of_form_commands(self):
        self.open_run()
        for filename in ("harnesses.md", "phase-4-version-and-opportunities.md"):
            text = (self.skill / "references" / filename).read_text(encoding="utf-8")
            body = re.search(r"(?ms)^`{3}agent-command-hookless\n(.*?)^`{3}$", text)[1]
            self.bash(body.rstrip("\n"), reason="documented forms")
        for command in ("printf 'one' && printf 'two'", "cat README.md", "date -u +%FT%TZ | cat"):
            self.bash(command, reason="documented forms")

    def test_bash_forms_matches_literal_arguments_and_repeated_step_plans(self):
        run = self.open_run()
        helper = f'python3 -I "{run / "tools/diag.py"}"'
        self.bash(f"{helper} quote D-1 " + shlex.quote("a phrase with an apostrophe's exact text"))
        self.bash(f'{helper} step "count collection types" --plan count shop.orders count'
                  ' --plan count shop.customers count')
        self.bash("grep -rnIE --exclude='.env*' --exclude-dir='build output' "
                  f"{SEARCH_EXCLUSIONS} -e 'find|aggregate' "
                  ". | cut -d: -f1,2")
        self.bash("grep -rnIE --exclude='.env*' --exclude-dir='node_modules' "
                  f"{SEARCH_EXCLUSIONS} -e 'find|aggregate' "
                  ". '|' cut -d: -f1,2", reason="documented forms")
        self.bash("grep -rnIE --exclude='.env*' --exclude-dir='node_modules' "
                  f"{SEARCH_EXCLUSIONS} -e 'find|aggregate' "
                  ".env.example | cut -d: -f1,2", reason="documented forms")

    def test_bash_forms_use_the_pinned_packet_and_refuse_missing_or_stale_forms(self):
        run = self.open_run()
        file = run / "tools/skill/scripts/forms.json"
        pinned = file.read_bytes()
        self.assertEqual(pinned, (self.skill / "scripts/forms.json").read_bytes())
        helper = f'python3 -I "{run / "tools/diag.py"}"'
        (self.skill / "scripts/forms.json").write_text('{"forms": []}\n', encoding="utf-8")
        self.bash("npm view mongodb-mcp-server version")
        file.unlink()
        for stale in (False, True):
            if stale:
                file.write_bytes(pinned + b" ")
            self.bash("npm view mongodb-mcp-server version", reason="pinned forms.json")
            self.bash(helper + " step 'next'", reason="pinned forms.json")
            self.bash(helper + " status")
            self.bash(helper + " abandon")
            self.bash(helper + " status --fixture-extra", reason="pinned forms.json")
        self.run_command(run, "abandon")
        self.bash("printf 'normal workflow\\n'")

    def test_owned_writes_hold_each_helper_file_for_every_file_editing_tool(self):
        run = self.open_run()
        protected = (
            "VALIDATION.md", "VALIDATION.linked.md", "RESUME-REQUIRED", ".hook/owner", "INHERITED.md", "FRESH-RUN.md",
            "INHERITED-EVIDENCE.md", "PHASE.md", "research/SOURCES.md", "tools/skill/notes.ipynb",
        )
        for tool, field in (("Edit", "file_path"), ("Write", "file_path"), ("NotebookEdit", "notebook_path")):
            for name in protected:
                with self.subTest(tool=tool, path=name):
                    self.ask(tool, {field: str(run / name)}, reason="helper-owned")
            for name in ("STATE.md", "RESUME.md", "evidence/E-1.md", "findings/notes.ipynb", "REPORT.md"):
                self.ask(tool, {field: str(run / name)})
            self.ask(tool, {field: str(self.project / "normal.ipynb")}, session="session-other")
        self.run_command(run, "abandon")
        self.ask("Write", {"file_path": str(run / "VALIDATION.md")})

    def test_owned_writes_refuse_an_alias_of_a_protected_file(self):
        run = self.open_run()
        alias = self.project / "validation-alias.md"
        alias.symlink_to(run / "VALIDATION.md")
        self.ask("Edit", {"file_path": str(alias)}, reason="helper-owned")
        self.ask("NotebookEdit", {"notebook_path": str(run / "findings/../PHASE.md")}, reason="helper-owned")

    def test_owned_writes_case_variants_follow_the_local_filesystem(self):
        run = self.open_run()
        lower = run / "validation.md"
        reason = "helper-owned" if lower.exists() else None
        self.ask("Write", {"file_path": str(lower)}, reason=reason)
        alias = self.base.with_name("MONGODB-DIAGNOSTICS") / run.name / "TOOLS/diag.py"
        reason = "helper-owned" if alias.exists() else None
        self.ask("Edit", {"file_path": str(alias)}, reason=reason)

    def set_state(self, run, **fields):
        path = run / "STATE.md"
        body = path.read_text(encoding="utf-8")
        for name, value in fields.items():
            pattern = r"^" + re.escape(name) + r":[^\n]*\n"
            body, replaced = re.subn(pattern, lambda _: f"{name}: {value}\n", body, count=1, flags=re.M)
            if not replaced:
                body += f"\n{name}: {value}\n"
        path.write_text(body, encoding="utf-8")

    def compact(self):
        output = json.loads(self.invoke("SessionStart", source="compact"))["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "SessionStart")
        context = output["additionalContext"]
        self.assertLess(len(context), 2000)
        self.assertNotIn("## Rules", context)
        return context

    def test_events_precompact_and_compact_use_pinned_paths(self):
        run = self.open_run()
        state = run / "STATE.md"
        body = state.read_text()
        state.write_text(body.replace("## Next action\n", "## Next action\n\nRead the catalogue.\n", 1))
        context = self.invoke("PreCompact", trigger="auto")
        for expected in (str(run), "Phase: 0", "E-1", "Read the catalogue.", "do not repeat"):
            self.assertIn(expected, context)
        self.assertEqual(self.invoke("PreCompact", "session-other", trigger="manual"), "")
        self.assertEqual(self.invoke("SessionStart", "session-other", source="compact"), "")
        context = self.compact()
        marker = (run / "RESUME-REQUIRED").read_text().splitlines()
        self.assertEqual(marker[0], "native-1")
        self.assertRegex(marker[1], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        for name in ("tools/diag.py", "tools/skill/SKILL.md",
                     "tools/skill/references/shell-and-recording.md",
                     "tools/skill/references/phase-0a-folder-and-barrier.md"):
            self.assertIn(str(run / name), context)
        self.assertIn("Recovery: native-1 hold", self.run_command(run, "status").stdout)
        self.run_command(run, "abandon")
        self.assertEqual(self.invoke("PreCompact", trigger="auto"), "")
        self.assertEqual(self.invoke("SessionStart", source="compact"), "")

    def test_events_cold_start_lists_only_unfinished_runs(self):
        run = self.open_run()
        crash = self.install("session-crashed", registered=False)
        for source in ("startup", "resume"):
            out = self.invoke("SessionStart", "session-other", source=source)
            context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
            self.assertIn(str(run), context)
            self.assertNotIn(str(crash), context)
            self.assertIn("new run", context)
        self.run_command(run, "abandon")
        self.assertEqual(self.invoke("SessionStart", source="startup"), "")

    def test_events_two_native_notifications_before_status_advance_past_manual(self):
        run = self.open_run()
        self.assertIn("manual-1", self.run_command(run, "resume", "--begin").stdout)
        self.compact()
        self.compact()
        self.assertIn("Recovery: native-3 hold", self.run_command(run, "status").stdout)

    def test_events_config_registers_the_process_for_each_fixture_event(self):
        config = json.loads((PLUGIN / "hooks/hooks.json").read_text())["hooks"]
        positive = {"PreToolUse": ("Bash", "Edit", "Write", "NotebookEdit", "mcp__mongodb__count"),
                    "PostToolUse": ("Bash",), "PreCompact": ("manual", "auto"),
                    "SessionStart": ("startup", "resume", "compact")}
        self.assertEqual(set(config), set(positive))
        for name, values in positive.items():
            for value in values:
                matched = [group for group in config[name] if re.search(group.get("matcher", ".*"), value)]
                self.assertEqual(len(matched), 1, (name, value))
                handler = {
                    "type": "command", "command": "python3",
                    "args": ["-I", "${CLAUDE_PLUGIN_ROOT}/skills/mongodb-diagnose/scripts/hook.py"],
                }
                if name == "PreToolUse":
                    handler["onFailure"] = "block"
                self.assertEqual(matched[0]["hooks"], [handler])
        self.assertFalse(any(re.search(group["matcher"], "Read") for group in config["PreToolUse"]))

    def test_events_pretooluse_unexpected_exception_denies_in_an_open_run(self):
        self.open_run()
        self.ask("Bash", ["fixture sends an invalid input shape"],
                 reason="could not verify the run state")

    def test_events_unreadable_stdin_reports_a_process_failure_for_the_hook_policy(self):
        result = subprocess.run(
            [sys.executable, "-I", str(self.hook)], input="{", cwd=self.project,
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Could not read the hook event", result.stderr)

    def mcp(self, suffix, args=None, *, server=SERVER, **expected):
        return self.ask(server + suffix, args or {}, **expected)

    def target(self, run, server=SERVER, **extra):
        fields = {"Server": server, "Target": "mcp server mongodb, connection preconfigured, host central:27017",
                  "Connection": "preconfigured"}
        self.set_state(run, **(fields | extra))

    def identity(self, run, *, status=0, session=None):
        if not (run / ".hook/server").exists():
            server = re.search(r"(?m)^Server: (.+)$", (run / "STATE.md").read_text())[1]
            self.mcp("list-connections", server=server, session=session)
        result = self.run_command(run, "identity", "central:27017", status=status, session=session)
        return result.stdout + result.stderr

    def finish_preflight(self, run, *, session=None):
        self.identity(run, session=session)
        self.set_state(run, Barrier="rung 2, running tool inventory and read-only setting")
        self.validate_preflight(run, session=session)

    def validate_preflight(self, run, *, session=None):
        self.record_calls(run, "no calls")
        self.set_state(run, Confirmed='"Use this fixture target."', Intake="fixture catalogue",
                       Versions="MCP server in use 3.3.0; latest MCP server 3.3.0; "
                                "installed plugin 1.2.1; latest plugin 1.2.1",
                       **{f"Phase 0 {key}": "fixture" for key in ("established", "open", "next")})
        (run / "deployment/TOOLS.md").write_text("| list-databases | observe | fixture |\n", encoding="utf-8")
        self.run_command(run, "validate", "--phase", "0", session=session)

    def fill_resume(self, run, event):
        phase = (run / "PHASE.md").read_text().splitlines()
        key = lambda path: (run / path).read_text().splitlines()[-1]
        packet = sha256((run / "tools/skill/scripts/MANIFEST.sha256").read_bytes()).hexdigest()
        evidence = sorted((run / "evidence").glob("E-*.md"))[-1]
        target = re.search(r"(?m)^Target: (.+)$", (run / "STATE.md").read_text())[1]
        calls_recorded = "yes" if "\nCALL:" in evidence.read_text() else "no"
        (run / "RESUME.md").write_text(
            f"Recovery: {event}\nRun: {run}\nPacket: {packet}\n{phase[0]}\nStep: {evidence.stem}\n"
            f"Calls recorded: {calls_recorded}\nTarget: {target}\n"
            f"{key('tools/skill/SKILL.md')}\n{key(phase[1].split(': ', 1)[1])}\n"
            "Uncertain requests: none\nApprovals: none\nNext action: return to the catalogue\n"
        )

    def assert_identity_only(self, *, server=SERVER):
        self.mcp("list-connections", server=server)
        self.mcp("aggregate-db", gate_input(), server=server)
        self.mcp("aggregate_db", gate_input(roles=False), server=server)
        self.mcp("list-databases", {"connectionId": "preconfigured"}, server=server)
        self.mcp("aggregate-db", {**gate_input(), "database": "shop"}, server=server, reason="identity")
        self.mcp("aggregate-db", {**gate_input(), "pipeline": [{"$currentOp": {"allUsers": True}}]},
                 server=server, reason="identity")
        self.mcp("list-databases", {"connectionId": "other"}, server=server, reason="connection")
        self.mcp("list-databases", {}, server=server, reason="connection")
        self.mcp("db-stats", {"connectionId": "preconfigured", "database": "shop"},
                 server=server, reason="identity")

    def mcp_evidence(self, **expected):
        return self.mcp("db-stats", {"connectionId": "preconfigured", "database": "shop"}, **expected)

    def test_mcp_boundary_holds_preflight_and_normalizes_only_the_tool_suffix(self):
        run = self.open_run()
        scoped = "mcp__plugin_mongodb_mongodb__"
        other = "mcp__plugin_other_mongodb__"
        for server in (SERVER, scoped, other):
            self.mcp("list-knowledge-sources", server=server, reason="Server:")
            self.mcp("aggregate-db", gate_input(), server=server, reason="Server:")
            self.mcp("rename_collection", server=server, reason="Server:")
        self.target(run, server=scoped)
        self.mcp("list-knowledge-sources", server=scoped)
        self.assert_identity_only(server=scoped)
        self.mcp("new-unknown-tool", server=scoped, reason="excluded")
        self.mcp("rename_collection", server=scoped, reason="excluded")
        self.mcp("find", server=other, reason="pinned MongoDB namespace")
        self.mcp("summarize-fixture", server=other)
        self.finish_preflight(run)
        self.mcp_evidence(server=scoped)
        self.mcp("aggregate-db", {**gate_input(), "pipeline": [{"$changeStream": {}}]}, server=scoped,
                 reason="excluded")
        self.mcp("aggregate", {"connectionId": "preconfigured", "pipeline": [
            {"$facet": {"copy": [{"$merge": "another"}]}},
        ]}, server=scoped, reason="excluded")
        self.mcp("list-connections", server=scoped, session="session-unrelated")
        self.run_command(run, "resume", "--begin")
        self.mcp("aggregate-db", gate_input(), server=scoped, reason="checklist")
        self.mcp("aggregate-db", gate_input(), server=SERVER, reason="pinned MongoDB namespace")

    def test_mcp_boundary_manual_and_native_recovery_to_first_evidence_call(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        for event in ("manual-1", "native-2", "native-3"):
            with self.subTest(event=event):
                if event.startswith("manual"):
                    self.assertIn(event, self.run_command(run, "resume", "--begin").stdout)
                else:
                    self.compact()
                self.mcp("aggregate-db", gate_input(), reason="checklist")
                self.mcp("list-connections", reason="checklist")
                self.mcp("list-knowledge-sources", reason="checklist")
                self.mcp("summarize-fixture", server="mcp__unrelated__")
                self.assertIn(f"Recovery: {event} hold", self.run_command(run, "status").stdout)
                self.fill_resume(run, event)
                self.run_command(run, "resume")
                self.assertIn(f"Recovery: {event} identity", self.run_command(run, "status").stdout)
                self.assert_identity_only()
                self.mcp("list-knowledge-sources", reason="identity")
                self.identity(run)
                self.assertIn(f"Recovery: {event} restored", self.run_command(run, "status").stdout)
                self.mcp_evidence()

    def test_mcp_boundary_uses_target_connection_only_as_recovery_fallback(self):
        run = self.open_run()
        self.target(run, Connection="", Target="mcp server mongodb, connection saved, host central:27017")
        self.mcp("list-connections")
        self.mcp("aggregate-db", gate_input(connection="saved"), reason="connection")
        self.finish_preflight(run)
        self.run_command(run, "resume", "--begin")
        self.fill_resume(run, "manual-1")
        self.run_command(run, "resume")
        self.mcp("aggregate-db", gate_input(connection="saved"))
        self.mcp("list-databases", {"connectionId": "preconfigured"}, reason="connection")

    def test_recovery_fallback_first_pins_the_recorded_target(self):
        run = self.open_run()
        self.target(run, Connection="", Target="mcp server mongodb, connection saved, host central:27017")
        self.finish_preflight(run)
        self.run_command(run, "resume", "--begin")
        self.fill_resume(run, "manual-1")
        self.run_command(run, "resume")
        self.set_state(run, Target="mcp server mongodb, connection edited, host central:27017")
        self.mcp("list-databases", {"connectionId": "edited"}, reason="differs from its pinned choice")
        self.assertEqual((run / ".hook/target-connection").read_text().strip(), "saved")

    def test_mcp_boundary_b9_holds_after_a_successful_preflight_until_human_confirmation(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        self.mcp_evidence()
        result = self.run_command(run, "identity", "east:27017", status=1)
        self.assertIn("differs from the recorded target", result.stdout)
        self.mcp_evidence(reason="identity mismatch")
        self.mcp("list-databases", {"connectionId": "preconfigured"})
        self.mcp("list-knowledge-sources", reason="identity mismatch")
        self.bash(shlex.join(["python3", "-I", str(run / "tools/diag.py"), "identity", "central:27017"]),
                  reason="--confirmed")
        self.run_command(run, "identity", "east:27017", "--confirmed", "confirm east:27017")
        self.mcp_evidence()

    def record_calls(self, run, *lines, evidence="E-1"):
        with (run / f"evidence/{evidence}.md").open("a", encoding="utf-8") as file:
            file.write("\n" + "\n".join(lines) + "\n")

    def predecessor(self, *, completed=False):
        session = "session-previous"
        run = self.open_run(session)
        self.target(run)
        if completed:
            self.finish_preflight(run, session=session)
            self.record_calls(run, "no calls")
            self.run_command(run, "step", "count and explain fixture orders and one approved probe",
                             "--plan", "count", "shop.orders", "count",
                             "--plan", "explain", "shop.orders", "find for order lookup",
                             "--plan", "probe", "shop.sales", "approved probe count exact lookup", session=session)
            self.record_calls(run, "CALL: count | shop.orders | count | ok",
                              "CALL: explain | shop.orders | find for order lookup | ok",
                              "CALL: count | shop.sales | approved probe count exact lookup | ok", evidence="E-2")
        else:
            self.identity(run, session=session)
        self.run_command(run, "abandon", session=session)
        return run

    def prepare(self, run, old):
        return self.run_command(run, "inherit", "--prepare", old.name,
                                f"inherit {old.name}")

    def test_mcp_history_same_target_then_operator_closure_and_prepare(self):
        old = self.open_run("session-previous")
        self.target(old)
        self.identity(old, session="session-previous")
        run = self.open_run()
        self.target(run)
        self.mcp("list-connections")
        self.mcp("aggregate-db", gate_input())
        self.record_calls(run, "CALL: aggregate-db | admin | identity (0.4) | ok")
        self.assertIn(old.name, self.identity(run, status=1))
        self.mcp_evidence(reason="Same-target hold")
        self.mcp("list-databases", {"connectionId": "preconfigured"})
        refused = self.run_command(run, "inherit", "--prepare", old.name, f"inherit {old.name}", status=1)
        self.assertIn("interrupted run closed", refused.stdout + refused.stderr)
        with (old / "VALIDATION.md").open("a", encoding="utf-8") as file:
            file.write("\nFINAL abandoned by the operator\n")  # The operator's closing line.
        old_validation = (old / "VALIDATION.md").read_bytes()
        self.assertIn("prepared", self.prepare(run, old).stdout)
        self.mcp("list-knowledge-sources")
        authorizations = [json.loads(line) for line in (run / ".hook/authorizations.jsonl").read_text().splitlines()]
        self.assertIn({"source": f"{old.name}/VALIDATION.md", "line": "FINAL abandoned by the operator"},
                      authorizations)
        self.assertEqual((old / "VALIDATION.md").read_bytes(), old_validation)
        self.assertFalse((old / ".hook/authorizations.jsonl").exists())
        self.mcp_evidence(reason="identity")
        self.identity(run)
        self.run_command(run, "inherit", "--activate")
        self.set_state(run, Barrier="rung 2")
        self.validate_preflight(run)
        self.mcp_evidence()

    def test_mcp_history_prepared_and_recovery_keep_their_own_gates(self):
        for activate_first in (False, True):
            with self.subTest(activate_first=activate_first):
                self.project = self.workspace / f"overlap-{activate_first}"
                self.project.mkdir()
                self.base = self.project / "mongodb-diagnostics"
                old = self.predecessor()
                run = self.open_run()
                self.target(run)
                self.prepare(run, old)
                self.assertIn("Inheritance: prepared", self.run_command(run, "status").stdout)
                self.mcp("list-knowledge-sources")
                self.assert_identity_only()
                if activate_first:
                    self.identity(run)
                self.compact()
                self.mcp("list-knowledge-sources", reason="checklist")
                if activate_first:
                    refusal = self.run_command(run, "inherit", "--activate", status=1)
                    self.assertIn("Complete the recovery checklist", refusal.stdout + refusal.stderr)
                self.fill_resume(run, "native-1")
                self.run_command(run, "resume")
                if activate_first:
                    self.run_command(run, "inherit", "--activate")
                    self.mcp_evidence(reason="identity")
                self.assert_identity_only()
                self.mcp("list-knowledge-sources", reason="identity")
                self.identity(run)
                self.set_state(run, Barrier="rung 2")
                if not activate_first:
                    self.mcp("list-knowledge-sources")
                    self.mcp_evidence(reason="identity")
                    self.run_command(run, "inherit", "--activate")
                self.validate_preflight(run)
                self.mcp_evidence()
                self.run_command(run, "abandon")

    def test_mcp_history_rejects_actual_replays_and_applies_spent_budgets(self):
        old = self.predecessor(completed=True)
        run = self.open_run()
        self.target(run)
        self.prepare(run, old)
        with (run / "STATE.md").open("a", encoding="utf-8") as file:
            file.write('\nAUTHORIZATION: budget minutes 0 "raise minutes to 0"\n')
        self.assert_identity_only()
        self.mcp("list-knowledge-sources")
        self.identity(run)
        self.run_command(run, "inherit", "--activate")
        self.set_state(run, Barrier="rung 2")
        self.validate_preflight(run)
        self.mcp_evidence(reason="Database minutes")
        self.mcp("aggregate-db", gate_input())
        with (run / "STATE.md").open("a", encoding="utf-8") as file:
            file.write('\nAUTHORIZATION: budget minutes 45 "raise minutes to 45"\n')
        self.record_calls(run, "no calls")
        self.assertIn("inherited counts: 1 | local: 0 | combined: 1", self.run_command(run, "status").stdout)
        replay = self.run_command(run, "step", "count orders", "--plan", "count", "shop.orders", "count", status=1)
        self.assertIn("Never repeat", replay.stdout + replay.stderr)
        args = {"connectionId": "preconfigured", "database": "shop", "collection": "orders"}
        self.mcp("count", args, reason="Never repeat")
        self.mcp("count", {**args, "collection": "sales"}, reason="possible false denial")
        self.run_command(run, "step", "count customers", "--plan", "count", "shop.customers", "count")
        self.mcp("count", {**args, "collection": "customers"})
        self.mcp("explain", {**args, "method": [{"name": "find", "arguments": {"filter": {}}}]},
                 reason="possible false denial")
        self.mcp("explain", {**args, "method": [{"name": "aggregate", "arguments": {"pipeline": []}}]})
        self.mcp("explain", {**args, "collection": "customers",
                            "method": [{"name": "find", "arguments": {"filter": {}}}]})
        with (run / "STATE.md").open("a", encoding="utf-8") as file:
            file.write('\nAUTHORIZATION: budget counts 1 "raise counts to 1"\n')
        self.mcp("count", {**args, "collection": "customers"}, reason="count budget")
        self.mcp_evidence()

    def test_mcp_history_distinguishes_catalogue_reads_from_executing_probes(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        with (run / "STATE.md").open("a", encoding="utf-8") as file:
            file.write('\nAUTHORIZATION: budget probes 0 "raise probes to 0"\n')
        args = {"connectionId": "preconfigured", "database": "local", "collection": "oplog.rs"}
        self.mcp("aggregate", {**args, "pipeline": [{"$limit": 1}, {"$project": {"_id": 0, "ts": 1, "wall": 1}}]})
        self.mcp("aggregate", {**args, "pipeline": [{"$limit": 2}]}, reason="probe budget")
        self.mcp("aggregate-db", {"connectionId": "preconfigured", "database": "admin",
                                  "pipeline": [{"$documents": []}]}, reason="probe budget")
        self.mcp("find", {**args, "database": "admin", "collection": "system.users"})
        self.mcp("find", {**args, "database": "shop", "collection": "orders"}, reason="probe budget")
        method = [{"name": "find", "arguments": {"filter": {}}}]
        self.mcp("explain", {**args, "method": method, "verbosity": "queryPlanner"})
        self.mcp("explain", {**args, "method": method, "verbosity": "executionStats"}, reason="probe budget")

    def test_recovery_faults_partial_marker_rename_with_and_without_supersession(self):
        for superseded in (False, True):
            with self.subTest(superseded=superseded):
                self.project = self.workspace / f"partial-{superseded}"
                self.project.mkdir()
                self.base = self.project / "mongodb-diagnostics"
                run = self.open_run()
                self.target(run)
                self.finish_preflight(run)
                self.compact()
                self.run_command(run, "status")
                self.fill_resume(run, "native-1")
                destination = run / ".hook"
                permissions = destination.stat().st_mode & 0o777
                try:
                    destination.chmod(0o500)  # Fault injection: the destination directory cannot accept the rename.
                    output = self.run_command(run, "resume", status=2)
                    self.assertIn("PermissionError", output.stdout + output.stderr)
                finally:
                    destination.chmod(permissions)
                self.assertIn("Recovery: native-1 identity", self.run_command(run, "status").stdout)
                self.mcp("aggregate-db", gate_input())
                self.mcp_evidence(reason="identity")
                recovery = "native-1"
                if superseded:
                    self.compact()
                    self.mcp("aggregate-db", gate_input(), reason="checklist")
                    refusal = self.run_command(run, "resume", status=1)
                    self.assertIn("current Recovery", refusal.stdout + refusal.stderr)
                    recovery = "native-2"
                    self.fill_resume(run, recovery)
                self.run_command(run, "resume")
                self.assertIn(f"Recovery: {recovery} identity", self.run_command(run, "status").stdout)
                self.mcp_evidence(reason="identity")
                self.identity(run)
                self.mcp_evidence()

    def test_recovery_faults_reused_hook_marker_keeps_mcp_held_until_a_new_event(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        self.compact()
        self.fill_resume(run, "native-1")
        self.run_command(run, "resume")
        self.identity(run)
        self.mcp_evidence()
        marker = run / "RESUME-REQUIRED"
        marker.write_bytes((run / ".hook/consumed-native-1").read_bytes())  # Fault injection: replay exact hook bytes.
        refused = self.run_command(run, "status", status=1)
        self.assertIn("reuses or predates", refused.stdout + refused.stderr)
        self.mcp("aggregate-db", gate_input(), reason="reuses or predates")
        self.compact()
        self.assertIn("Recovery: native-2 hold", self.run_command(run, "status").stdout)
        self.mcp("list-connections", reason="checklist")

    def test_binding_passing_final_releases_bash_mcp_and_recovery(self):
        run = self.open_run()
        self.target(run)
        self.finish_preflight(run)
        self.record_calls(run, "no calls")
        self.set_state(run, Confirmed='"Use this target."', Intake="catalogue", Series="8.0", Current="8.0",
                       Versions="MCP server in use 3.3.0; latest MCP server 3.3.0; "
                                "installed plugin 1.2.1; latest plugin 1.2.1")
        with (run / "STATE.md").open("a", encoding="utf-8") as file:
            for phase in range(6):
                for field in ("established", "open", "next"):
                    file.write(f"Phase {phase} {field}: synthetic closure fixture\n")
        files = {
            "deployment/TOOLS.md": "| list-databases | observe | synthetic closure fixture |",
            "app/APP.md": "No application supplied.", "app/MODELS.md": "No application supplied.",
            "app/QUERIES.md": "NO ROWS: no application supplied.", "app/CALLSITES.txt": "No repository.",
            "deployment/DEPLOYMENT.md": "Synthetic fixture", "deployment/COLLECTIONS.md": "Empty fixture",
            "deployment/INDEXES.md": "None reviewed", "research/KB.md": "not available (synthetic fixture)",
            "findings/CHECKLISTS.md": "| D-1 | Synthetic closure | Checklist row | dismissed: fixture |",
            "findings/CAPABILITIES.md": "None reviewed", "findings/BLOG.md": "None reviewed",
            "findings/LEDGER.md": "None reviewed", "REPORT.md": "Synthetic closure fixture.", "FIX-PLAN.md": "None.",
        }
        for path, body in files.items():
            (run / path).write_text(body + "\n", encoding="utf-8")
        for phase in range(6):
            self.run_command(run, "validate", "--phase", str(phase))
        self.bash("printf 'still guarded\n'", reason="documented forms")
        self.assertIn("Validation: passed", self.run_command(run, "validate").stdout)
        self.bash("printf 'ordinary workflow\n'")
        self.mcp("new-unknown-tool")
        self.assertEqual(self.invoke("PreCompact", trigger="manual"), "")
        self.assertEqual(self.invoke("SessionStart", source="compact"), "")


if __name__ == "__main__":
    suite = unittest.main(exit=False)
    print("Hook fixture counts:", json.dumps(HookCLI.counts, sort_keys=True))
    sys.exit(not suite.result.wasSuccessful())
