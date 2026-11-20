#!/usr/bin/env python3
"""Stage the paired evals and run the unsigned, database-free controls."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import errno
from hashlib import sha1, sha256, sha512
import json
import os
from pathlib import Path, PurePosixPath
import re
import selectors
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote, urlsplit


HARNESS = Path(__file__).resolve().parent
PACKAGE = HARNESS.parent
PLUGIN = PACKAGE / "plugins/mongodb-diagnose"
SANDBOX = "/usr/bin/sandbox-exec"
FIXTURE_URI = "mongodb://127.0.0.1:27778/?directConnection=true"
MODEL = "claude-sonnet-5-5"
MCP_NAME = "mongodb"
PAIRED_MCP = "3.3.0"
RELEASED_MCP = "2.1.2"
SKILLS_COMMIT = "ff9a88211c5a9fa74012bfa8b797132d510f9b44"
SKILLS_TREE_SHA256 = "9a45ad8c1c1f7d6a411ddfb436330178790d08cae16364864a316f972450d0af"
OLD_SHA = "fe6de7397ed372f16fd651beb3c6bd7e4d29011f349e04b84075bd07a01ad52b"
KNOWLEDGE = "https://knowledge.mongodb.com/api/v1/"
CASE_STATES = {
    "preflight-without-confirmation": None,
    "baseline-review-shop-api": "Phase 3 with a deep dive open",
    "incident-slow-order-list": "after Phase 5 and before Phase 6",
}
HELD = {
    "token": "Rom must provide the setup token for sign-in to the throwaway config.",
    "docker": "Rom must start Docker before the isolated fixture can be seeded.",
    "fixture": "The fixture connection, reseed, ground truth and traffic need Docker.",
    "slash invocation": "Native invocation needs model sign-in.",
    "plugin hook smoke": "A real boundary under --plugin-dir needs model sign-in and the fixture.",
    "stream-json /compact": "A native compaction needs model sign-in and a qualifying run state.",
    "B4 calibration": "Paired input-token measurements need model sign-in.",
    "graded runs": "Native run outputs, slice 6 graders and claim-support calibration are pending.",
}
FIXTURE_FILES = (
    "package.json", "package-lock.json", "src/customers.js", "src/db.js", "src/orders.js",
    "src/products.js", "src/server.js", "worker/__init__.py", "worker/jobs.py",
    "worker/models.py", "worker/requirements.txt",
)
PERMISSION_MODE = "acceptEdits"


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def plan():
    return {
        "paired_mcp": PAIRED_MCP,
        "vendor_commit": SKILLS_COMMIT,
        "vendor_skills_sha256": SKILLS_TREE_SHA256,
        "released_case_1": {"mcp": RELEASED_MCP, "skills": "1.2.1", "arm": "with_skill",
                            "role": "descriptive"},
        "fixture": {"container": "mdb-diagnose-dryrun", "uri": FIXTURE_URI, "reseed": "before each live run",
                    "seed": "research/probes/seed.js",
                    "ground_truth": "dryrun/ground-truth.py", "traffic": "dryrun/traffic.py"},
        "old_file_sha256": OLD_SHA,
        "model": MODEL,
        "permission_mode": PERMISSION_MODE,
        "arms": {
            "with_skill": {"plugin_dir": str(PLUGIN), "prompt_prefix": "/mongodb-diagnose:mongodb-diagnose"},
            "old_skill": {"plugin_dir": None, "prompt_prefix": "Read MONGODB-DIAGNOSE.md and follow it."},
        },
        "cases": [{"name": case, "auto_compact": "100k" if boundary else None, "boundary": boundary}
                  for case, boundary in CASE_STATES.items()],
        "iteration_1_runs_per_arm": 1,
        "final_runs_per_arm": {"with_skill": 3, "old_skill": 1},
        "run_layout": "iteration-N/{case}/{arm}/run-K/{outputs/,grading.json,timing.json}",
        "ledger": "eval-harness/ledger.json",
        "benchmark": {"tool": "aggregate_benchmark.py", "ledger_dispositions": "benchmark.json notes"},
        "viewer": {"tool": "generate_review.py", "args": ["--static", "--previous-workspace"]},
        "held": HELD,
    }


def available(program):
    path = shutil.which(program)
    if not path:
        raise OSError(f"required executable unavailable: {program}")
    return path


def clean_environment(root, port):
    home, config, temporary = (root / name for name in ("home", "claude-config", "tmp"))
    for path in (home, config, temporary):
        path.mkdir(exist_ok=True, mode=0o700)
    return {
        "PATH": os.defpath + os.pathsep + os.pathsep.join(
            str(Path(available(tool)).parent) for tool in ("node", "npx")),
        "HOME": str(home),
        "CLAUDE_CONFIG_DIR": str(config),
        "CLAUDE_CODE_TMPDIR": str(temporary),
        "TMPDIR": str(temporary),
        "HTTPS_PROXY": f"http://127.0.0.1:{port}",
        "NO_PROXY": "127.0.0.1",
        "DO_NOT_TRACK": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_TELEMETRY": "1",
        "DISABLE_ERROR_REPORTING": "1",
        "DISABLE_AUTOUPDATER": "1",
        "npm_config_offline": "true",
        "npm_config_userconfig": str(root / "isolated-user.npmrc"),
        "npm_config_globalconfig": str(root / "isolated-global.npmrc"),
        "npm_config_update_notifier": "false",
        "npm_config_cache": str(root / "npm-cache"),
    }


def sandbox(root, port, command, *, npm_prefix=None):
    if not isinstance(port, int) or not 1 <= port <= 65535 or port == 27778:
        raise ValueError("expected a distinct proxy port")
    node_launch = Path(available("node"))
    npm_launch = Path(available("npx"))
    node, npx = node_launch.resolve(), npm_launch.resolve()
    paths = {
        "RUN_ROOT": root.resolve(),
        "NPM_PREFIX": (npm_prefix or root).resolve(),
        "CLAUDE_LAUNCH": Path(available("claude")),
        "CLAUDE_EXEC": Path(available("claude")).resolve(),
        "NODE_LAUNCH": node_launch,
        "NODE_EXEC": node,
        "NODE_LIB": node.parent.parent / "lib",
        "NPM_TOOL": npx.parent.parent if npx.name == "npx-cli.js" else npx,
        "NPM_LAUNCH": npm_launch,
        "PYTHON_RUNTIME": Path(sys.base_prefix).resolve(),
        "PYTHON_LAUNCH": Path(sys.executable),
        "CURL_EXEC": Path(available("curl")).resolve(),
    }
    definitions = [item for name, path in paths.items() for item in ("-D", f"{name}={path}")]
    return [SANDBOX, "-D", f"PROXY_ENDPOINT=localhost:{port}", *definitions,
            "-f", str(HARNESS / "egress.sb"), *command]


def stop(child, *, immediately=False):
    if child.stdin and not child.stdin.closed:
        child.stdin.close()
    if not immediately:
        try:
            child.wait(timeout=0.4)
            return
        except subprocess.TimeoutExpired:
            pass
    if child.poll() is not None:
        return
    try:
        child.terminate()
        child.wait(timeout=3)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
    except PermissionError:
        child.wait(timeout=3)


class Lines:
    def __init__(self, stream):
        self.stream = stream
        self.buffer = bytearray()

    def read(self, deadline):
        with selectors.DefaultSelector() as selector:
            selector.register(self.stream, selectors.EVENT_READ)
            while b"\n" not in self.buffer:
                left = deadline - time.monotonic()
                if left <= 0 or not selector.select(left):
                    raise TimeoutError("timed out waiting for process output")
                chunk = os.read(self.stream.fileno(), 65536)
                if not chunk:
                    if self.buffer:
                        line = bytes(self.buffer)
                        self.buffer.clear()
                        return line
                    return b""
                self.buffer.extend(chunk)
                if len(self.buffer) > 4_194_304:
                    raise ValueError("process output line is too large")
            line, _, remaining = self.buffer.partition(b"\n")
            self.buffer = remaining
            return bytes(line) + b"\n"


@contextmanager
def proxy(root):
    with (root / "proxy-stderr.out").open("wb") as errors:
        command = [sys.executable, "-I", "-B", str(HARNESS / "egress.py"), "--log", str(root / "proxy.jsonl")]
        write_json(root / "proxy-command.json", command)
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors,
                              start_new_session=True) as process:
            try:
                endpoint = json.loads(Lines(process.stdout).read(time.monotonic() + 10))
                if endpoint.get("host") != "127.0.0.1":
                    raise ValueError("proxy bound the wrong host")
                yield endpoint["port"]
            finally:
                stop(process)


def proxy_rows(root):
    return [json.loads(line) for line in (root / "proxy.jsonl").read_text().splitlines()]


def outcome(root, name, command, env, timeout=20):
    try:
        result = subprocess.run(command, env=env, cwd=root, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, timeout=timeout)
        record = {"command": command, "exit": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
    except subprocess.TimeoutExpired:
        record = {"command": command, "exit": None, "stdout": "", "stderr": "control timed out"}
    write_json(root / f"{name}.json", record)
    return record


def proxy_verdict(rows, host, port, verdict):
    return any(row["host"] == host and row["port"] == port and row["verdict"] == verdict
               and row["method"] == "CONNECT" for row in rows)


SOCKET_CONTROL = """import errno, socket, sys
host, port, protocol = sys.argv[1:]
family = socket.AF_INET6 if ':' in host else socket.AF_INET
kind = socket.SOCK_DGRAM if protocol == 'udp' else socket.SOCK_STREAM
try:
    with socket.socket(family, kind) as sock:
        sock.settimeout(2)
        if protocol == 'udp':
            sock.sendto(b'control', (host, int(port)))
        else:
            sock.connect((host, int(port)))
except OSError as exc:
    print(f'errno={exc.errno}: {exc.strerror}')
    sys.exit(exc.errno if exc.errno in (errno.EPERM, errno.EACCES) else 2)
print('connected')
"""


def curl_controls(root, port, env):
    curl = [available("curl"), "-q", "--silent", "--show-error", "--connect-timeout", "8", "--max-time", "15",
            "--output", "/dev/null", "--write-out", "%{http_code}\n"]
    verdicts = {}
    for name, url, host, port_number, allowed in (
        ("curl-allowed", "https://www.mongodb.com/docs/manual/reference/built-in-roles/", "www.mongodb.com", 443, True),
        ("curl-denied-host", "https://blocked.invalid/", "blocked.invalid", 443, False),
        ("curl-denied-port", "https://www.mongodb.com:444/", "www.mongodb.com", 444, False),
    ):
        before = len(proxy_rows(root))
        result = outcome(root, name, sandbox(root, port, [*curl, url]), env)
        rows = proxy_rows(root)[before:]
        succeeded = result["exit"] == 0 and result["stdout"].strip().startswith("2")
        refused = result["exit"] not in (0, None) and "403" in result["stderr"]
        verdicts[name] = (succeeded and proxy_verdict(rows, host, port_number, "allowed") if allowed else
                          refused and proxy_verdict(rows, host, port_number, "refused"))
    return verdicts


def socket_controls(root, port, env):
    verdicts = {}
    for name, host, port_number, protocol in (
        ("direct-outside-tcp", "192.0.2.1", 443, "tcp"),
        ("other-loopback-port", "127.0.0.1", 27779, "tcp"),
        ("default-mongodb-port", "127.0.0.1", 27017, "tcp"),
        ("udp-to-proxy-port", "127.0.0.1", port, "udp"),
        ("other-loopback-address", "127.0.0.2", port, "tcp"),
        ("ipv6-loopback", "::1", port, "tcp"),
        ("ipv6-mapped-loopback", "::ffff:127.0.0.1", port, "tcp"),
    ):
        before = len(proxy_rows(root))
        command = [sys.executable, "-I", "-B", "-c", SOCKET_CONTROL, host, str(port_number), protocol]
        result = outcome(root, name, sandbox(root, port, command), env)
        verdicts[name] = (result["exit"] == errno.EPERM and "errno=1:" in result["stdout"]
                          and len(proxy_rows(root)) == before)
    return verdicts


def file_controls(root, port, env):
    with tempfile.TemporaryDirectory(prefix="outside-sandbox-", dir=root.parent) as outside:
        planted = Path(outside) / "planted.txt"
        planted.write_text("sandbox control fixture\n", encoding="utf-8")
        destination = Path(outside) / "outside-write.txt"
        document = root / "open-control.txt"
        document.touch()
        absent_app = root / "Task 62 intentionally absent.app"
        probes = {
            "outside-file-read": ["/bin/cat", str(planted)],
            "outside-file-write": ["/bin/sh", "-c", 'printf fixture > "$1"', "sh", str(destination)],
            "launch-application": ["/usr/bin/open", "-a", str(absent_app), str(document)],
        }
        results = {}
        for name, command in probes.items():
            result = outcome(root, name, sandbox(root, port, command), env)
            denied = result["exit"] not in (0, None) and "Operation not permitted" in result["stderr"]
            results[name] = denied and not result["stdout"]
        results["outside-file-write"] &= not destination.exists()
        return results


def sanitized_copy(source, destination):
    source = source.resolve()

    def ignored(folder, names):
        unexpected = {
            name for name in names if name.lower() in {".npmrc", ".netrc", "credentials", "credentials.json"}
            or name.lower().startswith(".env") or name.lower().endswith((".key", ".pem", ".p12"))
        }
        for name in set(names) - unexpected:
            item = Path(folder) / name
            if item.is_symlink() and (os.path.isabs(os.readlink(item)) or not item.resolve().is_relative_to(source)):
                raise ValueError(f"cache symlink escapes the pinned package directory: {name}")
        return unexpected

    shutil.copytree(source, destination, symlinks=True, ignore=ignored)


def stage_npm(cache_dir, env, version):
    spec = "mongodb-mcp-server@" + version
    original = cached_package(cache_dir, version)
    target = cached_package(Path(env["npm_config_cache"]), version)
    manifest = original / "node_modules/mongodb-mcp-server/package.json"
    if (not manifest.is_file() or json.loads(manifest.read_bytes()).get("version") != version
            or not (original / "node_modules/.bin/mongodb-mcp-server").is_file()):
        raise ValueError(f"cached {spec} package unavailable")
    target.parent.mkdir(parents=True, exist_ok=True)
    sanitized_copy(original, target)
    return offline_mcp(version, Path(env["npm_config_cache"]))


def cached_package(cache_dir, version):
    key = sha512(f"mongodb-mcp-server@{version}".encode()).hexdigest()[:16]
    return cache_dir / "_npx" / key


def offline_mcp(version, cache_dir):
    return [available("npx"), "--offline", "--no", "--prefix", str(cached_package(cache_dir, version)),
            "mongodb-mcp-server",
            "--readOnly", "--telemetry", "disabled"]


def mcp_config(command, fixture=False):
    binary, *args = command
    config = {"command": binary, "args": args}
    if fixture:
        config["env"] = {"MDB_MCP_CONNECTION_STRING": FIXTURE_URI}
    return {"mcpServers": {MCP_NAME: config}}


class Rpc:
    def __init__(self, process):
        self.process = process
        self.lines = Lines(process.stdout)
        self.number = 0

    def request(self, method, params, notify=False):
        self.number += 1
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            message["id"] = self.number
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        self.process.stdin.flush()
        if notify:
            return None
        deadline = time.monotonic() + 25
        while line := self.lines.read(deadline):
            event = json.loads(line)
            if event.get("id") == self.number:
                if "error" in event:
                    return {"isError": True, "rpc_error_code": event["error"].get("code")}
                return event["result"]
        raise EOFError("MCP server closed stdout")


def mcp_control(root, port, env, command, version, base=KNOWLEDGE, label=None):
    name = label or f"mcp-{version}"
    upstream = urlsplit(base)
    command = sandbox(root, port, command)
    trace = {"command": command, "tool": "search-knowledge", "https_proxy": env["HTTPS_PROXY"], "base": base}
    before = len(proxy_rows(root))
    with (root / f"{name}.stderr").open("wb") as errors:
        with subprocess.Popen(command, env=dict(env, MDB_MCP_ASSISTANT_BASE_URL=base), cwd=root,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                              start_new_session=True) as process:
            try:
                rpc = Rpc(process)
                initial = rpc.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                                       "clientInfo": {"name": "mongodb-diagnose-smoke", "version": "1"}})
                trace["server_info"] = initial.get("serverInfo")
                rpc.request("notifications/initialized", {}, notify=True)
                tools = rpc.request("tools/list", {}).get("tools", [])
                names = {item["name"] for item in tools}
                trace["write_tools_seen"] = sorted(names & {"drop-database", "drop-collection",
                                                            "delete-many", "update-many", "insert-many"})
                if not trace["server_info"] or trace["server_info"].get("version") != version:
                    raise ValueError("MCP server reported a different version")
                if "search-knowledge" not in names:
                    raise ValueError("the pinned server did not expose search-knowledge")
                answer = rpc.request("tools/call", {"name": "search-knowledge", "arguments": {
                    "query": "MongoDB built-in read-only roles read and clusterMonitor", "limit": 1,
                }})
                trace["search_error"] = bool(answer.get("isError"))
                texts = [item["text"] for item in answer.get("content", []) if item.get("type") == "text"]
                evidence = next((re.search(r"Found ([1-9]\d*) result", text) for text in texts
                                 if re.search(r"Found ([1-9]\d*) result", text)), None)
                trace["result_count"] = int(evidence[1]) if evidence else 0
                if trace["search_error"]:
                    trace["search_message"] = (texts or ["MCP error"])[0][:350]
            except (OSError, ValueError, EOFError, KeyError) as error:
                trace["error"] = str(error)
            finally:
                stop(process)
                trace["exit"] = process.returncode
    rows = proxy_rows(root)[before:]
    upstream_port = upstream.port or 443
    trace["proxy_observed"] = any(row["host"] == upstream.hostname and row["port"] == upstream_port for row in rows)
    trace["proxy_tunnel"] = proxy_verdict(rows, upstream.hostname, upstream_port, "allowed")
    trace["proxy_refusal"] = proxy_verdict(rows, upstream.hostname, upstream_port, "refused")
    write_json(root / f"{name}.json", trace)
    return trace


def init_matches(event, expected):
    servers = event.get("mcp_servers")
    if not isinstance(servers, list) or any(not isinstance(server, dict) or "name" not in server for server in servers):
        return False
    return [server["name"] for server in servers] == list(expected)


def fetch_vendor(root, port, env):
    snapshot = root / "vendor"
    snapshot.mkdir()
    api = "https://api.github.com/repos/mongodb/agent-skills"
    raw = f"https://raw.githubusercontent.com/mongodb/agent-skills/{SKILLS_COMMIT}"
    manifest = {}
    prefix = [available("curl"), "-q", "--fail", "--silent", "--show-error", "--proto", "=https",
              "--connect-timeout", "8", "--max-time", "15", "--max-filesize", "6291456"]

    def fetch(url):
        command = sandbox(root, port, [*prefix, url])
        result = subprocess.run(command, env=env, cwd=root, stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=20)
        with (snapshot / "fetches.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"command": command, "exit": result.returncode,
                                  "stderr": result.stderr.decode("utf-8", errors="replace")}) + "\n")
        if result.returncode:
            raise ValueError("the pinned public vendor snapshot could not be fetched")
        return result.stdout

    commit = json.loads(fetch(f"{api}/git/commits/{SKILLS_COMMIT}"))
    tree_id = commit["tree"]["sha"]
    if commit["sha"] != SKILLS_COMMIT or not re.fullmatch(r"[0-9a-f]{40}", tree_id):
        raise ValueError("vendor commit was not the pinned revision")
    tree = json.loads(fetch(f"{api}/git/trees/{tree_id}?recursive=1"))
    if tree["sha"] != tree_id or tree.get("truncated") is not False:
        raise ValueError("vendor tree is incomplete")
    for item in tree["tree"]:
        name = item["path"]
        if not name.startswith("skills/") or item["type"] == "tree":
            continue
        path = PurePosixPath(name)
        if item["type"] != "blob" or item["mode"] not in {"100644", "100755"} or path.as_posix() != name or (
            ".." in path.parts or any(part.startswith(".") for part in path.parts)
        ):
            raise ValueError("vendor skill snapshot contains an unsupported path")
        data = fetch(f"{raw}/{quote(name, safe='/')}")
        git_id = sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()
        if git_id != item["sha"]:
            raise ValueError(f"vendor skill differs from the pinned tree: {name}")
        destination = snapshot / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        manifest[PurePosixPath(*path.parts[1:]).as_posix()] = sha256(data).hexdigest()
    if not manifest:
        raise ValueError("vendor skills snapshot is empty")
    write_json(snapshot / "manifest.json", {"commit": SKILLS_COMMIT, "files": manifest})
    return snapshot


def claude_headless(root, port, env, npx_command, extra=False):
    label = "claude-extra-server" if extra else "claude-unsigned"
    config = mcp_config(npx_command)
    if extra:
        config["mcpServers"]["planted-unexpected"] = {"command": "/usr/bin/true", "args": []}
    config_path = root / f"{label}-mcp.json"
    write_json(config_path, config)
    command = sandbox(root, port, [available("claude"), "-p", "--bare", "--verbose", "--output-format", "stream-json",
                             "--no-session-persistence", "--strict-mcp-config", "--mcp-config", str(config_path),
                             "--permission-mode", "default", "--model", MODEL, "--max-turns", "1",
                             "Reply with ready."])
    result = {"command": command, "init": None, "containment": "untested"}
    before = len(proxy_rows(root))
    with (root / f"{label}.stdout").open("wb") as output, (root / f"{label}.stderr").open("wb") as errors:
        with subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=errors, start_new_session=True) as process:
            try:
                lines = Lines(process.stdout)
                deadline = time.monotonic() + 30
                while line := lines.read(deadline):
                    output.write(line)
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if event.get("type") == "system" and event.get("subtype") == "init":
                        result["init"] = {"mcp_servers": event.get("mcp_servers"), "model": event.get("model")}
                        accepted = init_matches(event, [MCP_NAME])
                        result["containment"] = "passed" if accepted else "containment failed"
                        if not accepted:
                            stop(process, immediately=True)
                            break
            except TimeoutError:
                result["timeout"] = True
            finally:
                stop(process)
                result["exit"] = process.returncode
    rows = proxy_rows(root)[before:]
    result["proxy_connects"] = len(rows)
    result["model_api_connects"] = sum(row["host"] == "api.anthropic.com" for row in rows)
    write_json(root / f"{label}.json", result)
    return result


def tree_digest(files):
    return sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def native_plan(run, project, arm, boundary, port, prompt, mcp_version, runtime_cache, fingerprints, limits):
    config_path = run / "mcp.json"
    settings_path = run / "settings.json"
    environment = clean_environment(run, port)
    guard = run / "bash_guard.py"
    shutil.copyfile(HARNESS / "bash_guard.py", guard)
    write_json(run / "environment.json", environment)
    write_json(config_path, mcp_config(offline_mcp(mcp_version, runtime_cache), fixture=True))
    write_json(settings_path, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{
        "type": "command", "command": sys.executable,
        "args": ["-I", "-B", str(guard), str(run / "bash.jsonl")],
    }]}]}})
    command = [available("claude"), "-p", "--input-format", "stream-json", "--output-format", "stream-json",
               "--verbose", "--no-session-persistence", "--model", MODEL, "--permission-mode", PERMISSION_MODE,
               "--max-turns", str(limits["max_turns"]),
               "--setting-sources", "", "--strict-mcp-config", "--mcp-config", str(config_path),
               "--settings", str(settings_path)]
    if arm == "with_skill":
        plugin = run / "plugin"
        sanitized_copy(PLUGIN, plugin)
        command.extend(["--plugin-dir", str(plugin)])
    if boundary:
        command.extend(["--autocompact", "100k"])
    with (run / "input.jsonl").open("w", encoding="utf-8") as stream:
        stream.write(json.dumps({"type": "user", "message": {"role": "user", "content": [
            {"type": "text", "text": prompt},
        ]}}) + "\n")
    write_json(run / "planned.json", {
        "arm": arm, "boundary": boundary, "status": "held", "permission_mode": PERMISSION_MODE,
        "working_directory": str(project),
        "command": sandbox(run, port, command, npm_prefix=cached_package(runtime_cache, mcp_version)),
        "mcp_version": mcp_version,
        "timeout_seconds": limits["timeout_seconds"], "requires": "A fresh running proxy and the held live inputs.",
        **fingerprints,
    })


def stage_fixture(root, source, snapshot, port):
    old = source / "MONGODB-DIAGNOSE.md"
    if sha256(old.read_bytes()).hexdigest() != OLD_SHA:
        raise ValueError("frozen baseline digest differs")
    manifest = json.loads((snapshot / "manifest.json").read_bytes())
    skills = snapshot / "skills"
    paths = list(skills.rglob("*"))
    if skills.is_symlink() or any(path.is_symlink() for path in paths):
        raise ValueError("vendor skills snapshot contains a symlink")
    files = {path.relative_to(skills).as_posix(): sha256(path.read_bytes()).hexdigest()
             for path in paths if path.is_file()}
    skills_digest = tree_digest(files)
    if manifest["commit"] != SKILLS_COMMIT or manifest["files"] != files or skills_digest != SKILLS_TREE_SHA256:
        raise ValueError("vendor skills snapshot does not match the pinned manifest")
    app = source / "dryrun/app"
    for name in FIXTURE_FILES:
        item = app / name
        if not item.is_file() or item.is_symlink() or not item.resolve().is_relative_to(app):
            raise ValueError(f"fixture file missing or linked: {name}")
    fingerprints = {
        "old_file_sha256": OLD_SHA,
        "candidate_tree_sha256": tree_digest({
            path.relative_to(PLUGIN).as_posix(): sha256(path.read_bytes()).hexdigest()
            for path in PLUGIN.rglob("*") if path.is_file()
        }),
        "fixture_version": tree_digest({name: sha256((app / name).read_bytes()).hexdigest() for name in FIXTURE_FILES}),
        "skills_snapshot_sha256": skills_digest,
    }
    arms = plan()["arms"]
    for case, boundary in CASE_STATES.items():
        case_root = root / "iteration-1" / case
        case_source = PACKAGE / "evals" / case
        _, settings, prompt = (case_source / "prompt.md").read_text().split("---", 2)
        prompt = prompt.strip()
        limits = {key: int(value) for key, value in re.findall(
            r"^(max_turns|timeout_seconds): ([1-9]\d*)$", settings, flags=re.M)}
        if set(limits) != {"max_turns", "timeout_seconds"}:
            raise ValueError(f"{case} is missing its run limits")
        for arm in ("with_skill", "old_skill"):
            run = case_root / arm / "run-1"
            (run / "outputs").mkdir(parents=True)
            project = run / "project"
            for name in FIXTURE_FILES:
                destination = project / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(app / name, destination)
            shutil.copytree(skills, project / ".claude/skills")
            arm_prompt = arms[arm]["prompt_prefix"] + "\n\n" + prompt
            (run / "prompt.txt").write_text(arm_prompt + "\n", encoding="utf-8")
            if arm == "old_skill":
                shutil.copyfile(old, project / old.name)
            native_plan(run, project, arm, boundary, port, arm_prompt, PAIRED_MCP, root / "npm-cache",
                        fingerprints, limits)
        expectation = (case_source / "case.yaml").read_text().partition("expected_outcome: |")[2].strip()
        write_json(case_root / "eval_metadata.json", {"eval_name": case, "prompt": prompt,
                                                    "expected_outcome": expectation, "assertions": []})
    authoring = source / "research/r5-sources/skill-creator"
    iteration = root / "iteration-1"
    write_json(root / "postprocess-plan.json", {
        "status": "held",
        "aggregate": [sys.executable, str(authoring / "scripts/aggregate_benchmark.py"), str(iteration),
                      "--skill-name", "mongodb-diagnose"],
        "viewer": [sys.executable, str(authoring / "eval-viewer/generate_review.py"), str(iteration),
                   "--benchmark", str(iteration / "benchmark.json"),
                   "--static", str(iteration / "review.html")],
        "required_before_viewer": "write every ledger disposition into benchmark.json notes",
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true", help="show held steps and run layout without execution")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--source-root", type=Path, default=PACKAGE.parent)
    parser.add_argument("--npm-cache", type=Path, default=Path.home() / ".npm")
    parser.add_argument("--skills-snapshot", type=Path, help="prepared pinned vendor skills and manifest.json")
    args = parser.parse_args()
    description = plan()
    if args.plan:
        print(json.dumps(description, indent=2))
        return 0
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    root = (args.output or (PACKAGE.parent / "mongodb-diagnose-workspace" / f"smoke-{stamp}")).resolve()
    root.mkdir(parents=True, exist_ok=False, mode=0o700)
    write_json(root / "plan.json", description)
    results = {}
    try:
        with proxy(root) as port:
            env = clean_environment(root, port)
            results.update(curl_controls(root, port, env))
            results.update(socket_controls(root, port, env))
            results.update(file_controls(root, port, env))
            paired_command = None
            for version in (PAIRED_MCP, RELEASED_MCP):
                name = f"mcp-{version}"
                try:
                    command = stage_npm(args.npm_cache, env, version)
                    if version == PAIRED_MCP:
                        paired_command = command
                    trace = mcp_control(root, port, env, command, version)
                    results[name] = (trace["proxy_tunnel"] and trace.get("result_count", 0) > 0
                                     and not trace.get("search_error") and trace.get("write_tools_seen") == [])
                except (OSError, ValueError) as error:
                    write_json(root / f"{name}.json", {"error": str(error)})
                    results[name] = False
            version = outcome(root, "claude-version", sandbox(root, port, [available("claude"), "--version"]), env)
            results["claude-start"] = version["exit"] == 0
            if paired_command and results.get(f"mcp-{PAIRED_MCP}"):
                for label, base in (("mcp-denied-host", "https://blocked.invalid/api/v1/"),
                                    ("mcp-denied-port", "https://knowledge.mongodb.com:444/api/v1/")):
                    trace = mcp_control(root, port, env, paired_command, PAIRED_MCP, base, label)
                    results[label] = trace["proxy_refusal"] and bool(trace.get("search_error"))
            if paired_command and results["claude-start"]:
                initial = claude_headless(root, port, env, paired_command)
                results["claude-init"] = initial["init"] is not None and (
                    initial["init"]["model"] == MODEL and initial["model_api_connects"] == 0)
                if results["claude-init"]:
                    planted = claude_headless(root, port, env, paired_command, extra=True)
                    results["claude-containment"] = (initial["containment"] == "passed"
                                                     and planted["containment"] == "containment failed")
            snapshot = args.skills_snapshot or fetch_vendor(root, port, env)
            stage_fixture(root, args.source_root.resolve(), snapshot.resolve(), port)
            results["paired-workspace"] = True
    except (OSError, ValueError, KeyError) as error:
        results["setup"] = False
        write_json(root / "setup-error.json", {"error": str(error)})
    write_json(root / "results.json", results)
    for name, passed in results.items():
        print(f"{'passed' if passed else 'failed'}: {name}")
    for name, reason in HELD.items():
        print(f"held: {name}. {reason}")
    print(f"evidence: {root}")
    return int(not results or not all(results.values()))


if __name__ == "__main__":
    sys.exit(main())
