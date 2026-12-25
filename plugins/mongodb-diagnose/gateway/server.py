"""MCP over stdio, one request at a time, standard library only."""
import json
import queue
import re
import sys
import threading
from pathlib import Path

import tools
from basics import Refused, Unavailable

VERSION = json.loads((Path(__file__).resolve().parent.parent / ".claude-plugin/plugin.json").read_text("utf-8"))["version"]
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


class Server:
    def __init__(self, source, sink):
        self.source, self.sink = source, sink
        self.inbox, self.lock = queue.Queue(), threading.Lock()
        self.elicits, self.asked = False, 0
        self.desk = tools.Desk(self.ask)

    def send(self, message):
        with self.lock:
            self.sink.write(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False).encode() + b"\n")
            self.sink.flush()

    def _read(self):
        for line in self.source:
            try:
                message = json.loads(line)
            except ValueError:
                self.send({"id": None, "error": {"code": -32700, "message": "Invalid JSON"}})
                continue
            if isinstance(message, dict):
                if message.get("method") == "ping" and "id" in message:
                    self.send({"id": message["id"], "result": {}})
                else:
                    self.inbox.put(message)
        self.inbox.put(None)

    def serve(self):
        threading.Thread(target=self._read, daemon=True).start()
        try:
            while (message := self.inbox.get()) is not None:
                if "method" in message and "id" in message:
                    self.send({"id": message["id"], **self.answer(message["method"], message.get("params") or {})})
        except (BrokenPipeError, KeyboardInterrupt):
            pass
        finally:
            self.desk.close()

    def answer(self, method, params):
        if method == "initialize":
            self.elicits = "elicitation" in (params.get("capabilities") or {})
            asked = params.get("protocolVersion")
            return {"result": {"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0], "capabilities": {"tools": {}},
                               "serverInfo": {"name": "mongodb-diagnose", "version": VERSION}, "instructions": tools.INSTRUCTIONS}}
        if method == "tools/list":
            return {"result": {"tools": tools.LISTED}}
        if method == "tools/call":
            return {"result": self.call(params.get("name"), params.get("arguments") or {})}
        return {"error": {"code": -32601, "message": "Method not found"}}

    def call(self, name, arguments):
        try:
            result = self.desk.call(name, arguments)
        except (Refused, Unavailable) as error:
            return {"content": [{"type": "text", "text": str(error)}], "isError": True}
        except TimeoutError:
            return _failed("No answer in time. The outcome is unknown, so this read will not be repeated.")
        except Exception as error:   # the type is useful, the text could quote a value
            print(f"diagnose: {type(error).__name__} in {name}", file=sys.stderr)
            return _failed(f"Diagnose failed inside {re.sub(r'[^a-z_]', '', str(name))} ({type(error).__name__}). The case file is intact.")
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "structuredContent": result}

    def ask(self, message, title):
        """Put one yes-or-no question to the person at the keyboard: "yes", "no", "no answer" or "cannot ask"."""
        if not self.elicits:
            return "cannot ask"
        self.asked += 1
        wanted = f"ask-{self.asked}"
        self.send({"id": wanted, "method": "elicitation/create", "params": {
            "message": message, "requestedSchema": {"type": "object", "required": ["run"],
                                                    "properties": {"run": {"type": "boolean", "title": title, "default": False}}}}})
        held = []
        try:
            while (reply := self.inbox.get()) is not None:
                if reply.get("id") == wanted and "method" not in reply:
                    answer = reply.get("result") or {}
                    if answer.get("action") not in ("accept", "decline"):     # closed, or nobody was there
                        return "no answer"
                    return "yes" if answer["action"] == "accept" and (answer.get("content") or {}).get("run") is True else "no"
                held.append(reply)
            held.append(None)
            return "no answer"
        finally:
            for item in held:
                self.inbox.put(item)


def _failed(text):
    return {"content": [{"type": "text", "text": text}], "isError": True}
