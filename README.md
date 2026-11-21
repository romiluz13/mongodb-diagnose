# mongodb-diagnose

**A read-only MongoDB diagnosis that a principal engineer would sign: every finding measured, cited or labelled as inference, then attacked before you see it.**

![status: alpha](https://img.shields.io/badge/status-alpha-orange) ![license: MIT](https://img.shields.io/badge/license-MIT-blue) ![tests: 220 passing](https://img.shields.io/badge/tests-220%20passing-brightgreen)

Point it at your application folder and the MongoDB MCP server's connection. It maps how your code uses the database and reads the deployment through catalogue and telemetry calls. It then tries to disprove its own findings and hands you a report with change tickets. It never writes to the database.

## Why

Asking an agent to "look at my MongoDB" gets you a confident list of generic advice: add an index here, watch out for unbounded arrays there. You can't tell which advice came from your cluster and which came from the model's memory. You also can't tell what the agent ran against production to find out.

This skill turns that into a procedure with an audit trail:
- **Every claim carries one label:** MEASURED in this session, DOCUMENTED with a quoted MongoDB page, INFERRED, or OPERATOR-PROVIDED. A claim without a label is dropped.
- **Every call sits on a cost ladder.** Catalogue reads run freely. Bounded samples and up to ten small counts run within the budget you set at the start. Anything heavier, such as an explain that executes or a full find or count, needs your approval for that call.
- **Every finding faces a disproof step** before it reaches the report.

## What a run produces

This is one finding, unedited, from a live baseline review. The target was a seeded local MongoDB 8.0 fixture with a Node API and a Python worker, and the agent was Claude Code on Sonnet 5.5. The worker's model declares two indexes but switches automatic index creation off, so the server never built them:

```text
### F-2 sessions has neither a userId index nor a TTL index, although the worker declares both
Severity: High | Confidence: High | Area: Indexes
MEASURED: aggregate $collStats and $indexStats, $listCatalog on shop.sessions, 07:27 UTC, on 1dd4c8d93e42:27017 [E-2]
  100000 documents, one index (_id_), collectionScans total 435, _id_ ops 0.
MEASURED: explain queryPlanner Q-6 and Q-14 shapes [E-5][E-6]: COLLSCAN.
Code: worker/models.py:30-34 declares indexes userId and a TTL on expiresAt but sets auto_create_index False [Q-14].
DOCUMENTED: "Use the expireAfterSeconds option to specify a TTL value in seconds." https://www.mongodb.com/docs/v8.0/core/index-ttl/ [D-4:21]
INFERRED: expired sessions are only removed when the purge job runs; the declared indexes never exist because the ODM does not build them.
Needs verification: the operator's statement of how indexes are meant to be created in this environment.
Would be disproved by: an index created outside the ODM on another member (only one member exists).
Fix: T-2
```

Each `[E-n]` points to a recorded call excerpt in the run folder, and each `[D-n:line]` to the line in the saved page where the quote appears. `T-2` is a change ticket in `FIX-PLAN.md`, with the exact change, a test-first step and a rollback.

The fixture has 22 planted problems. That run:
- reported 16 of them as findings;
- recorded 3 more as leads or inside a ticket;
- missed 3: a `$lookup` that pulls whole documents, an index on a boolean field, and a filter built at run time.

It made no false findings, and that includes a trap: an index the code never uses, but that an outside client relies on. The skill reported the outside client and asked who owns it, where a code-only review would propose dropping the index. It also corrected the operator's own description of the deployment, from a measurement: "one-member replica set (the operator said standalone)".

The run took 17.5 minutes and 287 turns.

## Capability pillars

- 🔒 **Read-only, whatever the connection allows.** It calls only tools on an observation list. On Claude Code, the plugin's hook also refuses every write tool and off-list call before it runs. Read-only mode and a read-only user are recommended, not required: without them the run records that writes were possible and goes on.
- 🎯 **The target is confirmed, not assumed.** Before it reads your data, it confirms which deployment answered and compares it with the one you named. A mismatch holds the run until you reply with a closed phrase.
- 🧾 **Evidence or nothing.** Every measured number in the report traces to a recorded call excerpt in the run folder. MongoDB behaviour is quoted from a page fetched in that session, never recalled.
- 🔄 **Survives context loss.** The run folder is the memory. After compaction, a helper restores the open step and refuses to repeat any expensive call that may already have run.
- 🔌 **Claude Code and Codex.** It ships as a Claude Code plugin with a guard hook, and as a plain skill folder for Codex.

## Quickstart

**Requirements:**
- the official MongoDB MCP server, through MongoDB's plugin, pointed at the deployment you want examined;
- Python 3.11 or later.

**Claude Code**

```sh
claude plugin install mongodb@claude-plugins-official          # MongoDB's MCP server and skills
claude plugin marketplace add romiluz13/mongodb-diagnose
claude plugin install mongodb-diagnose@mongodb-diagnose
```

Set your connection, `MDB_MCP_CONNECTION_STRING`, in the environment Claude Code starts from. Then quit Claude Code completely and start it again from that terminal. `MDB_MCP_READ_ONLY=true` is optional. If something is missing, the run stops before reading anything and tells you what to fix. Run one of these from your application's folder:

```text
/mongodb-diagnose:mongodb-diagnose Run a baseline review of the shop database for the API in this folder.
```

```text
/mongodb-diagnose:mongodb-diagnose The order list for one customer got slow in the last hour. Find out why and what to change first.
```

After the report you can reply `apply T-3` to have the agent make that ticket's database change through the MCP server, one ticket per reply.

Expect questions before any diagnosis starts. It confirms the target by an exact phrase (`confirm <host>`), and it asks which logs and documents it may read, and how much it may spend.

**Codex**

Copy `plugins/mongodb-diagnose/skills/mongodb-diagnose/` into your Codex skills folder, then call `$mongodb-diagnose` with the same kind of request. For context recovery after compaction, add the optional reminder in [`integrations/codex/hooks.md`](integrations/codex/hooks.md).

## How it works

```mermaid
flowchart LR
  P0[Phase 0<br/>preflight, read-only evidence,<br/>target identity, intake] --> P1[Phase 1<br/>application map<br/>from your code]
  P1 --> P2[Phase 2<br/>deployment map<br/>catalogue and telemetry]
  P2 --> P3[Phase 3<br/>deep dives<br/>bounded samples]
  P3 --> P4[Phase 4<br/>versions and<br/>documented limits]
  P4 --> P5[Phase 5<br/>self-attack:<br/>try to disprove]
  P5 --> P6[Phase 6<br/>report and<br/>change tickets]
  H[(run folder<br/>STATE, evidence,<br/>CALL lines)] -.-> P0 & P2 & P3 & P6
```

`SKILL.md` holds the rules and the phase map. Each phase lives in its own reference file, loaded only when the run reaches it. The helper script `diag.py` keeps the run folder, the gates and the limits. On Claude Code, `hook.py` checks each MongoDB call against the run's state before it runs.

## Limits

Read these before relying on a run:

- **Approvals are instructed, not captured.** The skill asks for your exact words before it lifts a hold or widens the run, but the agent passes those words along. Nothing yet proves that you typed them. For the same reason, an approval phrase can be reused for a later hold on the same host.
- **The read-only rung is the agent's claim.** The agent reports which piece of read-only evidence it found, or that writes were possible. The hook does not check that claim; it refuses write tools either way.
- **Without the hook, read-only is a rule, not a guard.** On Codex and other agents nothing intercepts a write tool. Turn on the server's read-only mode there if you want a hard stop.
- **The observed host is reported by the agent.** The identity check compares the host the agent read from the tool output. On Claude Code, the hook does not yet read that output itself.
- **Only MongoDB's official server is gated.** After the server is pinned, another server's tools that share an official tool name are refused. A non-official server whose tool names differ is not checked.
- **`remote-atlas-connect` is checked by label and count**, not by host.
- **Tool names and arguments were checked** against MongoDB MCP server 2.1.2 and 3.3.0, plugin 1.2.1, and MongoDB 8.0 and 9.0.
- **Live evaluation is thin.** It has been run against a seeded local fixture on Claude Code, one run per arm. Graded, repeated evaluations are pending.
- **Known rough edge:** the intake asks every question, even ones your opening prompt already answered.

## Development

The suites need Python 3.10 or later:
- `python3 -I tests/test_diag.py` tests the helper;
- `tests/test_hook.py` tests the hook;
- `tests/test_check_split.py` checks the split against its source, the original prompt, which isn't published here, so it runs only for maintainers;
- `eval-harness/test_eval_harness.py` tests the eval harness.

`evals/` holds the test cases, laid out as `claude plugin eval` reads them. `eval-harness/` holds a runner and a sandbox for them. Its egress proxy filters by host, so any path on an allowlisted host is reachable.

## Status and license

Alpha. The procedure is tested, but its live evaluation is still thin (see Limits). Issues and reports from real deployments are welcome. MIT licensed, see [LICENSE](LICENSE).
