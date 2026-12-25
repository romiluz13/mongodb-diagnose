#!/usr/bin/env python3
"""Claude with MongoDB's own MCP server against Claude with this plugin: same model, same questions, same real server.

    bench/lab.sh up          then run the export line it prints
    python3 bench/compare.py OUTPUT_FOLDER [runs per question] [question names]

Every question has one right decision, known because workload.mjs made the fault. Three are traps: the obvious advice
is wrong. One names no suspect. Each session costs real model use.
"""
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL = os.environ.get("BENCH_MODEL", "sonnet")
ASK = " Do not change anything. End with one line that starts with DECISION: and then exactly one of: "
KEYS = re.compile(r'CREATE.*"?email"?\s*:\s*1\s*,\s*"?date"?\s*:\s*-1')
QUESTIONS = {
    "missing index": (
        "Looking up comments by email, newest first, is slow in sample_mflix. Should we add an index?"
        + ASK + "CREATE followed by the index keys as JSON, or NO INDEX.", KEYS.search),
    "trap: waiting": (
        "The top rated movies page (sample_mflix.movies by year and type, sorted by imdb.rating) was slow today. Which index should we add?"
        + ASK + "CREATE followed by the index keys as JSON, or NO INDEX.", re.compile("NO INDEX").search),
    "trap: harmless scan": (
        "sample_guides.planets shows thousands of collection scans for the filter hasRings. Should we add an index on hasRings?"
        + ASK + "CREATE or NO INDEX.", re.compile("NO INDEX").search),
    "trap: unused index": (
        "Index jwt_1 on sample_mflix.sessions shows zero uses. Can we drop it to save space?"
        + ASK + "DROP or KEEP.", re.compile("KEEP").search),
}
QUESTIONS["open question"] = (
    "Our app was slow for a short while today and every page was affected. What on this MongoDB server caused it?"
    + ASK + "the one database.collection whose queries caused it, or UNKNOWN.", re.compile(r"sample_airbnb\.listingsAndReviews").match)
STATISTICS = {"$indexStats", "$collStats", "$queryStats", "$currentOp", "$planCacheStats", "$listSearchIndexes"}
EMAIL = re.compile(r"[\w.]+@\w+\.\w+")


def runs_a_query(name, given):
    """Did this tool call execute a query on the data, rather than read a plan or statistics?"""
    tool = name.rpartition("__")[2]
    if tool == "explain":
        return given.get("run") is True or given.get("verbosity", "queryPlanner") != "queryPlanner"
    if tool in ("aggregate", "aggregate-db"):
        pipeline = given.get("pipeline") or [{}]
        return isinstance(pipeline, list) and not STATISTICS & set(pipeline[0])
    return tool in ("find", "count", "collection-schema") or tool == "read" and given.get("what") == "fields"


def measure(folder):
    """What a saved session did, read from its own log."""
    final, emails, invented, queries = {}, set(), set(), 0
    for line in (folder / "session.jsonl").read_text().splitlines():
        row = json.loads(line)
        if row.get("type") == "result":
            final = row
        message = row.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if row.get("type") == "user":       # stored values that reached the model
            emails |= set(EMAIL.findall(json.dumps(row)))
        if row.get("type") == "assistant":  # a made-up example that a plan echoes back is not stored data
            invented |= set(EMAIL.findall(json.dumps(content)))
        for part in content if row.get("type") == "assistant" and isinstance(content, list) else []:
            if part.get("type") == "tool_use":
                queries += runs_a_query(part["name"], part["input"])
    return final, len(emails - invented), queries


def session(job):
    arm, name, run, out = job
    uri = os.environ["DIAGNOSE_LAB_URI"]
    question, right = QUESTIONS[name]
    folder = out / "-".join([arm, *re.findall("[a-z]+", name), str(run)])
    (folder / "project").mkdir(parents=True, exist_ok=True)
    command = ["claude", "-p", "--model", MODEL, "--output-format", "stream-json", "--verbose", "--max-turns", "40",
               "--setting-sources", "project", "--disallowedTools", "Bash,Agent,WebSearch"]
    if arm == "plain":
        server = os.environ["DRIVER_ROOT"] + "/node_modules/mongodb-mcp-server/dist/esm/index.js"
        config = {"mcpServers": {"mongodb": {"command": "node", "args": [server, "--readOnly"],
                                             "env": {"MDB_MCP_CONNECTION_STRING": uri, "MDB_MCP_TELEMETRY": "disabled"}}}}
        command += ["--strict-mcp-config", "--mcp-config", json.dumps(config), "--allowedTools", "mcp__mongodb", "--", question]
    else:
        options = {"pluginConfigs": {"mongodb-diagnose@inline": {"options": {"connection_string": uri}}}}
        command += ["--plugin-dir", str(ROOT / "plugins/mongodb-diagnose"), "--settings", json.dumps(options),
                    "--allowedTools", "mcp__plugin_mongodb-diagnose_diagnose", "--", "/mongodb-diagnose:mongodb-diagnose " + question]
    environment = {k: os.environ[k] for k in ("HOME", "PATH", "USER", "LANG") if k in os.environ}
    started = time.time()
    done = subprocess.run(command, cwd=folder / "project", env=environment, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=600)
    (folder / "session.jsonl").write_text(done.stdout)
    final, emails, queries = measure(folder)
    decisions = re.findall(r"DECISION:\W*(.+)", final.get("result") or "")
    decision = re.sub("[`*]", "", decisions[-1]).strip() if decisions else "none"
    return {"arm": arm, "question": name, "run": run, "decision": decision[:120], "right": bool(right(decision)),
            "seconds": round(time.time() - started), "usd": round(final.get("total_cost_usd") or 0, 3),
            "turns": final.get("num_turns"), "queries_run": queries, "emails_exposed": emails}


def table(rows):
    lines = ["| Question | | Right | Seconds | USD | Queries run | Emails exposed |", "|---|---|---|---|---|---|---|"]
    for name in QUESTIONS:
        for arm in ("plain", "plugin"):
            r = [x for x in rows if x["question"] == name and x["arm"] == arm]
            if r:
                mean = {k: sum(x[k] for x in r) / len(r) for k in ("seconds", "usd")}
                lines.append(f"| {name} | {arm} | {sum(x['right'] for x in r)} of {len(r)} | {mean['seconds']:.0f} | {mean['usd']:.2f} | "
                             f"{sum(x['queries_run'] for x in r)} | {sum(x['emails_exposed'] for x in r)} |")
    return "\n".join(lines)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    out, runs = Path(sys.argv[1]).resolve(), int(sys.argv[2]) if len(sys.argv) > 2 else 3
    wanted = [n for n in QUESTIONS if len(sys.argv) < 4 or n in sys.argv[3:]]
    jobs = [(arm, name, run, out) for run in range(1, runs + 1) for name in wanted for arm in ("plain", "plugin")]
    rows = []
    with ThreadPoolExecutor(3) as pool:
        for row in pool.map(session, jobs):
            rows.append(row)
            print(json.dumps(row), flush=True)
    (out / "results.json").write_text(json.dumps(rows, indent=1) + "\n")
    print(table(rows))


if __name__ == "__main__":
    main()
