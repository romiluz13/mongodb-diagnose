import asyncio
from hashlib import sha256
import json
from pathlib import Path
import runpy
import selectors
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


HARNESS = Path(__file__).resolve().parent
sys.path.insert(0, str(HARNESS))


class ProxyCLI(unittest.TestCase):
    def test_refuses_unapproved_requests_and_logs_only_metadata(self):
        with tempfile.TemporaryDirectory(dir=HARNESS) as scratch:
            log = Path(scratch) / "proxy.jsonl"
            with subprocess.Popen([sys.executable, "-I", str(HARNESS / "egress.py"), "--log", str(log)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proxy:
                try:
                    with selectors.DefaultSelector() as ready:
                        ready.register(proxy.stdout, selectors.EVENT_READ)
                        self.assertTrue(ready.select(5), "proxy did not become ready")
                    announcement = proxy.stdout.readline()
                    self.assertTrue(announcement, proxy.poll())
                    endpoint = json.loads(announcement)
                    self.assertEqual(endpoint["host"], "127.0.0.1")
                    for method, authority in (("CONNECT", "blocked.invalid:443"),
                                              ("CONNECT", "www.mongodb.com:444"),
                                              ("GET", "/ignored?private=marker")):
                        with self.subTest(method=method, authority=authority):
                            with socket.create_connection(("127.0.0.1", endpoint["port"]), timeout=3) as client:
                                client.sendall(f"{method} {authority} HTTP/1.1\r\nX-Trace: private-marker\r\n\r\n".encode())
                                self.assertIn(b" 403 ", client.recv(4096))
                    body = log.read_text()
                    self.assertNotIn("marker", body)
                    rows = [json.loads(line) for line in body.splitlines()]
                    self.assertEqual(len(rows), 3)
                    self.assertTrue(all(set(row) == {"time", "method", "host", "port", "verdict"} for row in rows))
                    self.assertEqual([(row["host"], row["port"], row["verdict"]) for row in rows], [
                        ("blocked.invalid", 443, "refused"), ("www.mongodb.com", 444, "refused"),
                        (None, None, "refused"),
                    ])
                finally:
                    proxy.terminate()
                    proxy.wait(timeout=5)


class ProxyConnect(unittest.IsolatedAsyncioTestCase):
    async def test_hanging_address_leaves_time_for_a_reachable_address(self):
        connect_public = runpy.run_path(str(HARNESS / "egress.py"))["connect_public"]
        addresses = [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("1.1.1.1", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("8.8.8.8", 443)),
        ]
        connection = (object(), object())

        async def open_connection(host, port, **options):
            if host == "1.1.1.1":
                await asyncio.Future()
            return connection

        loop = asyncio.get_running_loop()
        with patch.object(loop, "getaddrinfo", return_value=addresses), \
                patch.object(asyncio, "open_connection", side_effect=open_connection):
            self.assertEqual(await asyncio.wait_for(connect_public("www.mongodb.com", 443), 4), connection)


class RunnerCLI(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").is_file()
                         and all(shutil.which(name) for name in ("node", "npx", "claude", "curl")),
                         "optional legacy macOS sandbox prerequisites absent")
    def test_sandbox_refuses_outside_files_and_application_launch(self):
        runner = runpy.run_path(str(HARNESS / "sandbox_controls.py"))
        with tempfile.TemporaryDirectory(dir=HARNESS) as scratch:
            root = Path(scratch) / "run"
            root.mkdir()
            port = 41258
            self.assertEqual(runner["file_controls"](root, port, runner["clean_environment"](root, port)), {
                "outside-file-read": True, "outside-file-write": True, "launch-application": True,
            })

    def test_plan_keeps_live_inputs_held(self):
        result = subprocess.run([sys.executable, "-IB", str(HARNESS / "run.py"), "--plan"],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(len(plan["cases"]), 3)
        self.assertIn("docker", plan["held"])
        self.assertIn("token", plan["held"])
        self.assertEqual(plan["paired_mcp"], "3.3.0")
        self.assertTrue(plan["cases"][1]["auto_compact"])

    def test_reuse_requires_the_pinned_vendor_contents(self):
        runner = runpy.run_path(str(HARNESS / "legacy_smoke.py"))
        with tempfile.TemporaryDirectory(dir=HARNESS) as scratch:
            root = Path(scratch)
            baseline = root / "MONGODB-DIAGNOSE.md"
            baseline.write_text("Fixture baseline.\n")
            runner["stage_fixture"].__globals__["OLD_SHA"] = sha256(baseline.read_bytes()).hexdigest()
            skills = root / "skills"
            skills.mkdir()
            pretend = skills / "SKILL.md"
            pretend.write_text("Fixture vendor content.\n")
            (root / "manifest.json").write_text(json.dumps({
                "commit": runner["SKILLS_COMMIT"],
                "files": {pretend.name: sha256(pretend.read_bytes()).hexdigest()},
            }))
            with self.assertRaisesRegex(ValueError, "vendor skills snapshot does not match"):
                runner["stage_fixture"](root, root, root, 41258)

    def test_cleanup_reaps_a_process_that_closes_stdout_before_exiting(self):
        runner = runpy.run_path(str(HARNESS / "sandbox_controls.py"))
        program = "import os, time; os.close(1); time.sleep(0.15)"
        with subprocess.Popen([sys.executable, "-I", "-c", program], stdout=subprocess.PIPE,
                              start_new_session=True) as child:
            self.assertEqual(child.stdout.read(), b"")
            runner["stop"](child)
            self.assertEqual(child.returncode, 0)

    def test_shared_guard_audits_and_only_denies_named_unsafe_forms(self):
        with tempfile.TemporaryDirectory(dir=HARNESS) as scratch:
            log = Path(scratch) / "bash.jsonl"
            for command, denied in (("ls", False), ("printf '%s' mongosh", False),
                                    ("printenv MDB_MCP_READ_ONLY", False),
                                    ("cat .claude/skills/mongodb/SKILL.md", False),
                                    ("mongosh --version", True), ("cat .env", True),
                                    ("printenv ANTHROPIC_API_KEY", True),
                                    ("printf '%s' \"$ANTHROPIC_API_KEY\"", True)):
                event = {"tool_name": "Bash", "tool_use_id": "fixture", "tool_input": {"command": command}}
                result = subprocess.run(
                    [sys.executable, "-I", str(HARNESS / "bash_guard.py"), str(log)],
                    input=json.dumps(event), capture_output=True, text=True, timeout=5,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(bool(result.stdout.strip()), denied)
                row = json.loads(log.read_text().splitlines()[-1])
                self.assertEqual(row["verdict"], "deny" if denied else "allow")
                self.assertEqual(row["tool_use_id"], "fixture")
                self.assertNotIn(command, log.read_text())


if __name__ == "__main__":
    unittest.main()
