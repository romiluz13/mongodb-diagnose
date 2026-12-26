"""MongoDB's official MCP server, pinned, read-only, in its own process group."""
import fcntl
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import tempfile
import threading
from pathlib import Path

from basics import Unavailable, digest

SOURCE = Path(__file__).resolve().parent.parent / "server"
ENTRY = "node_modules/mongodb-mcp-server/dist/esm/index.js"
# Defence in depth: the gateway never offers these, and the server would refuse writes anyway.
DISABLED = "create,update,delete,export,atlas-connect-cluster"
TOGETHER = 6   # metadata reads in flight at once, across all members
PASSED = ("PATH", "HOME", "LANG", "TMPDIR", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY",
          "https_proxy", "http_proxy", "no_proxy")


def _environment():
    return {k: os.environ[k] for k in PASSED if k in os.environ}


def _node():
    node = shutil.which("node")
    if not node:
        raise Unavailable("Node.js 20.19 or newer is needed to run MongoDB's official MCP server. Install it and try again.")
    return node


def installed(data):
    """Install the locked dependency tree once, without install scripts and without any secret in reach."""
    lock = (SOURCE / "package-lock.json").read_bytes()
    target = Path(data) / ("server-" + digest(lock)[:12])
    if (target / ENTRY).is_file():
        return target / ENTRY
    npm = shutil.which("npm")
    if not npm:
        raise Unavailable("npm is needed once, to install MongoDB's official MCP server.")
    Path(data).mkdir(parents=True, exist_ok=True)
    with open(Path(data) / ".install-lock", "w") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        if (target / ENTRY).is_file():
            return target / ENTRY
        incoming = Path(tempfile.mkdtemp(prefix=".incoming-", dir=data))
        try:
            for name in ("package.json", "package-lock.json"):
                shutil.copyfile(SOURCE / name, incoming / name)
            done = subprocess.run([npm, "ci", "--ignore-scripts", "--omit=dev", "--no-audit", "--no-fund"], cwd=incoming,
                                  env=_environment(), stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
            if done.returncode or not (incoming / ENTRY).is_file():
                raise Unavailable("Installing MongoDB's official MCP server failed. Check that npm can reach its registry.")
            if target.exists():
                shutil.rmtree(target)
            incoming.rename(target)
        except subprocess.TimeoutExpired:
            raise Unavailable("Installing MongoDB's official MCP server took over five minutes. Check the network.") from None
        finally:
            shutil.rmtree(incoming, ignore_errors=True)
    return target / ENTRY


def primary(uri):
    """Counters must come from one known member, so a read preference in the string is not kept."""
    head, mark, options = uri.partition("?")
    kept = [o for o in options.split("&") if o and not o.lower().startswith(("readpreference", "maxstaleness"))]
    return head + (mark + "&".join(kept) if kept else "")


_SRV = 'require("dns").promises.resolveSrv("_mongodb._tcp."+process.argv[1]).then(r=>console.log(JSON.stringify(r.map(h=>h.name+":"+h.port))))'


def seeds(uri):
    """The addresses this connection string really uses. The replica set's own list can hold names only MongoDB can reach."""
    found = re.fullmatch(r"mongodb(\+srv)?://(?:[^@/]*@)?([^/?]+).*", uri)
    if not found:
        return []
    if not found[1]:
        return found[2].split(",")
    try:   # Python's standard library cannot read SRV records; Node can, and is here already
        done = subprocess.run([_node(), "-e", _SRV, found[2]], capture_output=True, timeout=10, env=_environment(), stdin=subprocess.DEVNULL)
        return [h for h in json.loads(done.stdout) if h.partition(":")[0].endswith("." + found[2].split(".", 1)[1])]
    except (subprocess.TimeoutExpired, ValueError):
        return []


def member_uri(uri, host):
    """The same credentials, pointed at one member."""
    found = re.fullmatch(r"mongodb(\+srv)?://(?:([^@/]*)@)?[^/?]+(?:/([^?]*))?(?:\?(.*))?", uri)
    if not found or not re.fullmatch(r"[\w.-]+(?::\d+)?|\[[0-9a-fA-F:]+\](?::\d+)?", host):
        return None
    srv, user, database, options = found.groups()
    kept = {}
    for option in (options or "").split("&"):
        key, _, value = option.partition("=")
        if key and key.lower() not in ("replicaset", "readpreference", "readpreferencetags", "maxstalenessseconds",
                                       "directconnection", "loadbalanced", "serverselectiontimeoutms", "connecttimeoutms", "srvservicename", "srvmaxhosts"):
            kept[key] = value
    lower = {k.lower() for k in kept}
    if srv and not lower & {"tls", "ssl"}:
        kept["tls"] = "true"
    if user and "authsource" not in lower:       # a database in the path is where the driver signs in
        kept["authSource"] = "admin" if srv or not database else database
    kept.update(directConnection="true", serverSelectionTimeoutMS="5000", connectTimeoutMS="5000")    # one silent member must not cost the others
    return f"mongodb://{user + '@' if user else ''}{host}/?" + "&".join(f"{k}={v}" for k, v in kept.items())


class Upstream:
    """One child process. A call that times out is uncertain: the process is killed and the call is never repeated."""

    def __init__(self, uri, data, atlas=(None, None)):
        self.uri, self.data, self.atlas = uri, data, atlas
        self.process, self.starts = None, 0     # a new process knows none of the old connections
        self.tools = {}
        self.count = 0

    def _start(self):
        env = {**_environment(), "MDB_MCP_READ_ONLY": "true", "MDB_MCP_TELEMETRY": "disabled", "MDB_MCP_LOGGERS": "stderr",
               "MDB_MCP_DISABLED_TOOLS": DISABLED, "MDB_MCP_READ_PREFERENCE": "primary", "MDB_MCP_TIMEOUT_MS": "10000",
               "MDB_MCP_CONNECTION_IDLE_TIMEOUT_MS": "0",     # connections to single members last as long as the case does
               "MDB_MCP_CONNECTION_STRING": primary(self.uri)}
        if all(self.atlas):
            env["MDB_MCP_API_CLIENT_ID"], env["MDB_MCP_API_CLIENT_SECRET"] = self.atlas
        entry = installed(self.data)
        self.process = subprocess.Popen([_node(), str(entry)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, env=env, cwd=self.data, start_new_session=True)
        self.starts += 1
        self.inbox = queue.Queue()
        threading.Thread(target=self._read, args=(self.process.stdout, self.inbox), daemon=True).start()
        self._request("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                     "clientInfo": {"name": "mongodb-diagnose", "version": "2"}}, 45)
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.tools = {t["name"]: t for t in self._request("tools/list", {}, 20).get("tools", [])}

    @staticmethod
    def _read(stream, inbox):
        for line in stream:
            try:
                inbox.put(json.loads(line))
            except ValueError:
                continue
        inbox.put(None)

    def _send(self, message):
        try:
            self.process.stdin.write(json.dumps(message, allow_nan=False).encode() + b"\n")
            self.process.stdin.flush()
        except OSError:
            self.close()
            raise Unavailable("MongoDB's MCP server stopped.") from None

    def _request(self, method, params, seconds):
        return self._requests([(method, params)], seconds)[0]

    def _requests(self, batch, seconds):
        """Send a few requests together and return their results in order. One deadline covers the batch."""
        wanted = {}
        for method, params in batch:
            self.count += 1
            wanted[self.count] = len(wanted)
            self._send({"jsonrpc": "2.0", "id": self.count, "method": method, "params": params})
        token, results = self.count, [None] * len(batch)
        timer = threading.Timer(seconds, self.inbox.put, [("timeout", token)])
        timer.daemon = True
        timer.start()
        try:
            while wanted:
                message = self.inbox.get()
                if isinstance(message, tuple) and message[1] != token:
                    continue
                if message is None or isinstance(message, tuple):
                    self.close()
                    raise TimeoutError if message else Unavailable("MongoDB's MCP server stopped.")
                if message.get("id") in wanted and "method" not in message:
                    results[wanted.pop(message["id"])] = message
        finally:
            timer.cancel()
        if any("error" in m for m in results):
            raise Unavailable("MongoDB's MCP server refused the request.")
        return [m["result"] for m in results]

    def calls(self, batch, seconds=30):
        """For each (tool, arguments): (structured result, None) or (None, short reason). TimeoutError means the outcome is unknown."""
        if self.process is None or self.process.poll() is not None:
            self._start()
        results = [None if tool in self.tools else (None, "this server does not offer the read") for tool, _ in batch]
        sent = [i for i, r in enumerate(results) if r is None]
        for at in range(0, len(sent), TOGETHER):
            part = sent[at:at + TOGETHER]
            answers = self._requests([("tools/call", {"name": batch[i][0], "arguments": batch[i][1]}) for i in part], seconds)
            for i, result in zip(part, answers):
                data = result.get("structuredContent")
                if result.get("isError"):
                    results[i] = None, reason("".join(c.get("text", "") for c in result.get("content", [])))
                else:
                    results[i] = (data, None) if isinstance(data, dict) else (None, "the server returned no structured result")
        return results

    def close(self):
        process, self.process = self.process, None
        if process is None:
            return
        for signum in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(process.pid, signum)
                process.wait(timeout=3)
                break
            except (ProcessLookupError, PermissionError):
                break
            except subprocess.TimeoutExpired:
                continue


REASONS = (
    (r"not authorized|unauthorized|requires authentication|not allowed to do action", "the database user may not do this read"),
    (r"authentication failed|bad auth", "sign-in failed: check the user name and password in the plugin's connection string"),
    (r"ENOTFOUND|ECONNREFUSED|server selection|ETIMEDOUT|EAI_AGAIN|querySrv|could not connect|connection.*(?:closed|timed)",
     "the deployment could not be reached: check the network access list and the connection string"),
    (r"time limit|MaxTimeMS", "the read passed its time limit"),
    (r"Unrecognized pipeline stage|not supported|CommandNotSupported|not allowed in this atlas tier|unsupported", "this deployment does not support the read"),
    (r"does not exist|NamespaceNotFound|ns not found", "the collection does not exist"),
    (r"readOnly mode|read-only", "the server is read-only and refused"),
)


def reason(text):
    """Server errors can quote query values, so only a known category is passed on."""
    for pattern, meaning in REASONS:
        if re.search(pattern, text, re.I):
            return meaning
    return "the server refused the read"
