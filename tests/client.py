"""A plain MCP client over stdio: the same messages Claude Code sends."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/mongodb-diagnose"


class Client:
    def __init__(self, uri=None, project=".", answer=None, env=None):
        config = json.loads((PLUGIN / ".mcp.json").read_text())["mcpServers"]["diagnose"]
        args = [a.replace("${CLAUDE_PLUGIN_ROOT}", str(PLUGIN)) for a in config["args"]]
        environ = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "CLAUDE_PROJECT_DIR": str(project),
                   "CLAUDE_PLUGIN_DATA": os.environ.get("DIAGNOSE_TEST_DATA", str(Path.home() / ".cache/mongodb-diagnose-test"))}
        if uri:
            environ["DIAGNOSE_CONNECTION_STRING"] = uri
        self.answer, self.log, self.count = answer, [], 0
        self.process = subprocess.Popen([sys.executable or shutil.which("python3"), *args], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, env={**environ, **(env or {})}, cwd=project)
        capabilities = {"elicitation": {}} if answer else {}
        self.hello = self.request("initialize", {"protocolVersion": "2025-11-25", "capabilities": capabilities,
                                                 "clientInfo": {"name": "live-test", "version": "0"}})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def send(self, message):
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        self.process.stdin.flush()

    def request(self, method, params):
        self.count += 1
        self.send({"jsonrpc": "2.0", "id": self.count, "method": method, "params": params})
        while line := self.process.stdout.readline():
            self.log.append(line.decode())
            message = json.loads(line)
            if message.get("method") == "elicitation/create":
                self.send({"jsonrpc": "2.0", "id": message["id"], "result": self.answer})
            elif message.get("id") == self.count:
                return message.get("result", message.get("error"))
        raise AssertionError("The gateway closed its output")

    def call(self, tool, /, **arguments):
        return self.request("tools/call", {"name": tool, "arguments": arguments})

    def ok(self, tool, /, **arguments):
        result = self.call(tool, **arguments)
        assert not result.get("isError"), result
        return result["structuredContent"]

    def error(self, tool, /, **arguments):
        result = self.call(tool, **arguments)
        assert result.get("isError"), result
        return result["content"][0]["text"]

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=10)
        self.process.stdout.close()
