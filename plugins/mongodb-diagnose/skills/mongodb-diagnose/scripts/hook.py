#!/usr/bin/env python3
"""Claude command hook: load only the exact runtime shipped with this entry."""

import hashlib
import json
import sys
import types
from pathlib import Path

PACKET_SHA256 = "880f93d5772c61d1bf10cca94e71058afd4f98e920c7dc974fc74d10bc9b1ff4"


def handle(event):
    sys.dont_write_bytecode = True
    loader = Path(__file__).absolute().with_name("packet.py")
    if loader.resolve() != loader or not loader.is_file() or loader.stat().st_nlink != 1:
        raise ValueError("Invalid packet loader")
    data = loader.read_bytes()
    if hashlib.sha256(data).hexdigest() != PACKET_SHA256:
        raise ValueError("Wrong packet loader")
    packet = types.ModuleType("packet")
    sys.modules["packet"] = packet
    exec(compile(data, str(loader), "exec"), vars(packet))
    _, digest = packet.bootstrap(__file__)
    from host import dispatch

    return dispatch(event, digest)


if __name__ == "__main__":
    event = {}
    try:
        event = json.load(sys.stdin)
        answer = handle(event)
    except Exception:
        if not isinstance(event, dict) or event.get("hook_event_name") != "PreToolUse":
            print("Cannot verify diagnostic state; hold deployment work.", file=sys.stderr)
            sys.exit(2)
        answer = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": "Diagnostic policy or packet check failed.",
            }
        }
    if answer:
        print(json.dumps(answer))
