"""Optional macOS-only unsigned sandbox smoke helpers; unused in portable CI."""

from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import sys
import tempfile
import time


HARNESS = Path(__file__).resolve().parent
PACKAGE = HARNESS.parent
PLUGIN = PACKAGE / "plugins/mongodb-diagnose"
SANDBOX = "/usr/bin/sandbox-exec"


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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
