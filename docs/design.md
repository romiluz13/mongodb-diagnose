# Design

## The shape of it

```mermaid
flowchart LR
  A[Claude] -- "14 fixed tools" --> G[Gateway<br/>Python, no packages]
  G -- "reviewed reads only" --> M["MongoDB's MCP server<br/>3.6.0, --readOnly"]
  M --> D[(Your deployment)]
  G -- "files you point at" --> F[mongod.log<br/>diagnostic.data]
  G --> C[Case folder<br/>facts, decisions, report]
```

The assistant talks to one small server, the gateway. The gateway starts MongoDB's official MCP server as a child, sends it fixed reads, and returns numbers with an ID. Query values, documents, log lines and host names stay behind.

## Decisions

**A gateway, not hooks.** Version 2 alpha guarded MongoDB with hooks that ran on every tool call. On Claude Code 2.1.358 those hooks could not read the real replies, so the first database check always failed, and an unfinished case could block unrelated sessions. A plugin's MCP server exists only where it is called. There are no hooks now.

**The gateway is a guardrail. The database user is the boundary.** The gateway has no tool that writes, and the child runs read-only. Neither helps if somebody uses the same password elsewhere. `open` warns when the user can change data. Use a user with [`clusterMonitor`](https://www.mongodb.com/docs/manual/reference/built-in-roles/#mongodb-authrole-clusterMonitor) and `read`.

**Every member is asked.** Counters belong to one member. An application that reads from secondaries leaves nothing on the primary, so `survey` connects to each member, checks that it belongs to the same replica set, and says which ones it could not reach.

**Waiting is separate from working.** Query statistics hold the time a query took, the time it worked and the time it queued. A query that mostly waits is a victim, and an index cannot help it. The part that nothing explains is shown as unexplained.

**The flight recorder is read directly.** `diagnostic.data` holds the server's own samples, one a second, from before anyone looked. MongoDB describes the format in its [source](https://github.com/mongodb/mongo/blob/master/src/mongo/db/ftdc/README.md) but promises nothing about it. The decoder is tested against the numbers the running server reports about itself. A file that does not fit is named, never guessed.

**Referee never says "safe to drop".** Its best verdict is "looks safe to hide". A [hidden index](https://www.mongodb.com/docs/manual/core/index-hidden/) stays up to date and can come back at once. Index counters miss TTL deletes and start again when the member does, so referee asks how long the rarest job takes to come round.

**Numbers in a report come from facts.** The assistant writes `{F7}` and the gateway fills it in. Any other measurement in the text is refused, with the exact words to change. High confidence needs a test that could have failed, with evidence from a different read.

**A fix predicts a number.** The report stores the counters. `score` stores them again when the fix is applied, and compares later. A restart, another member or too few reads gives "inconclusive". The result says that the number changed after the fix, not that the fix changed it.

**Running a query asks a person, each time.** `explain` plans without running. With `run`, the gateway asks through the app's own question box. An app that cannot ask means no.

## What it cannot do

- Query statistics (`$queryStats`) are [not a supported interface](https://www.mongodb.com/docs/manual/reference/operator/aggregation/queryStats/): fields can change between versions. On MongoDB 9.0 one read in a hundred is counted by default. Rare queries can be missing.
- On Atlas, query statistics need an M10 cluster or larger.
- On a sharded cluster, `survey` and `read` work through `mongos`. `referee` will not clear an index there, and `score` refuses. No test covers sharding.
- The Atlas tools follow the output schemas shipped in MongoDB's MCP server 3.6.0. They have not been run against a real Atlas project.
- The report check shows that the files agree with each other. It cannot show that the diagnosis is true.

## Files

| File | Job |
|---|---|
| `gateway/server.py`, `tools.py` | The protocol, and the list of what may be asked |
| `gateway/upstream.py` | Installs and runs the pinned MCP server |
| `gateway/deployment.py` | Every read that reaches the database |
| `gateway/survey.py`, `referee.py`, `explain.py`, `slowlog.py`, `ftdc.py`, `reads.py` | One question each |
| `gateway/casefile.py` | The case: facts, decisions and limits, each line chained to the one before |
| `gateway/report.py`, `score.py`, `cite.py` | Reports, predictions and sources |
| `bench/` | A real lab, and the comparison with plain Claude |

Limits for one case: 1,500 small reads, 60 plans, 5 queries run, 6 log reads. A costly read with an unknown outcome is never sent again.
