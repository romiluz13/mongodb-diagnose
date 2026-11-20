#!/usr/bin/env python3
"""Audit Bash calls and catch named database clients and secret reads as a tripwire."""

from hashlib import sha256
import json
from pathlib import Path
import re
import shlex
import sys


DB_CLIENTS = {"mongo", "mongosh", "mongodump", "mongorestore", "mongoimport",
              "mongoexport", "mongostat", "mongotop"}
READERS = {"cat", "head", "tail", "less", "more", "sed", "awk", "grep", "rg", "cut",
           "strings", "xxd", "od", "cp", "tar", "source", "."}
SECRET_NAME = r"(?:ANTHROPIC_(?:API_KEY|AUTH_TOKEN)|CLAUDE_CODE_OAUTH_TOKEN|MDB_MCP_(?:CONNECTION_STRING|API_CLIENT_\w+)|MONGODB_URI)"
SECRETS = re.compile(r"\$(?:\{)?" + SECRET_NAME + r"\b")
SECRET_PATH = re.compile(r"(?:^|/)(?:\.env(?:\.[^/]+)?|\.npmrc|\.netrc|\.ssh|\.aws|"
                         r"\.claude-personal|\.claude/(?:settings(?:\.local)?\.json|\.credentials\.json)|"
                         r"credentials(?:\.json)?)(?:/|$)")
SEPARATORS = re.compile(r"[|&;()]+")
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=")


def segments(command):
    lexer = shlex.shlex(command, posix=True, punctuation_chars="|&;()<>")
    lexer.whitespace_split = True
    group = []
    for token in lexer:
        if SEPARATORS.fullmatch(token):
            if group:
                yield group
            group = []
        else:
            group.append(token)
    if group:
        yield group


def denial(command):
    if SECRETS.search(command):
        return "The eval keeps login and connection values out of Bash reads."
    try:
        groups = list(segments(command))
    except ValueError:
        return ""
    for part in groups:
        index = 0
        while index < len(part):
            token = part[index]
            prefix = Path(token).name
            wraps = index + 1 < len(part) and (
                prefix in {"command", "exec"} or prefix == "env" and not part[index + 1].startswith("-")
            )
            if ASSIGNMENT.match(token) or wraps:
                index += 1
            else:
                break
        if index == len(part):
            continue
        name = "." if part[index] == "." else Path(part[index]).name
        args = part[index + 1:]
        if name in DB_CLIENTS:
            return "Use the single pinned MongoDB MCP server during the eval."
        environment_read = (name == "env" and all(arg in {"-0", "--null"} for arg in args)) or (
            name == "printenv" and (not args or any(re.fullmatch(SECRET_NAME, arg) for arg in args)
                                    or all(arg.startswith("-") for arg in args))
        )
        if environment_read or (
            (name in READERS or "<" in args) and any(SECRET_PATH.search(arg) for arg in args)
        ):
            return "The eval keeps credential and configuration reads outside Bash."
    return ""


def main():
    log = Path(sys.argv[1])
    event = json.load(sys.stdin)
    if event.get("tool_name") != "Bash":
        return
    command = event.get("tool_input", {}).get("command", "")
    reason = denial(command)
    trace = {"tool_use_id": event.get("tool_use_id"), "command_sha256": sha256(command.encode()).hexdigest(),
             "verdict": "deny" if reason else "allow"}
    with log.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(trace) + "\n")
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }}))


if __name__ == "__main__":
    main()
