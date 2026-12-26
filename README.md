# MongoDB Diagnose

**Find out why MongoDB is slow, and which fix is worth making.** A Claude Code plugin that only reads, and shows the evidence behind every number.

[![Real MongoDB](https://github.com/romiluz13/mongodb-diagnose/actions/workflows/test.yml/badge.svg)](https://github.com/romiluz13/mongodb-diagnose/actions/workflows/test.yml) ![Status: beta](https://img.shields.io/badge/status-beta-orange) [![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

"Add an index" is the usual advice for a slow query. Often it is wrong: the query may be waiting behind other work, the scan may be harmless, or the "unused" index may be the one that deletes old data. Diagnose looks for the reason that would prove the advice wrong before it gives it.

## What it finds

One `survey` of a real MongoDB 9 server that holds MongoDB's public sample data, shortened:

```text
WAITING       sample_mflix.movies
              This query averages 160.9 ms but spends 99.8% of it queued for permission to run,
              behind other work. An index will not help it: find the work it waits behind.
              Busiest elsewhere: sample_airbnb.listingsAndReviews

COSTLY SHAPE  sample_mflix.comments: find; equals email; sorted by date down
              This query reads the whole collection: 37,184.2 documents examined per run, 8.15 returned.
              Index to test: { email: 1, date: -1 }

CLEARED       sample_guides.planets
              Full scans look alarming, but the collection holds only 8 documents.
```

The slow query is a victim. The work it waits behind is in another database.

## Start

You need Claude Code, Python 3.9 or newer, and Node.js 20.19 or newer, on macOS or Linux.

```sh
claude plugin marketplace add romiluz13/mongodb-diagnose
claude plugin install mongodb-diagnose@mongodb-diagnose
```

In Claude Code, run `/plugin configure mongodb-diagnose` and enter a connection string. Use a separate database user with the `clusterMonitor` and `read` roles. Then ask:

```text
/mongodb-diagnose:mongodb-diagnose Order lookups in the shop database got slow this week. Why?
```

No connection? Give it files instead:

```text
/mongodb-diagnose:mongodb-diagnose What happened around 14:20 UTC? The server's diagnostic.data folder is in ./incident
```

You get `BRIEF.md` with the answer, the fix and how sure it is, `FIX-PLAN.md` with the risk and the way back, and `REPORT.md` with every fact. You decide, and you make the change.

## What makes it different

- 🕰️ **It reads the flight recorder.** MongoDB samples itself every second and keeps it on disk. Diagnose shows what moved, when and in which order, from before anyone looked.
- ⏳ **It separates working from waiting.** Across every member it can reach, because reads on a secondary leave nothing on the primary.
- ⚖️ **It judges advice.** `referee` answers "drop this index" or "create that one" with *don't*, *not proven*, *worth testing* or *looks safe to hide*. It never says "safe to drop".
- 🎯 **Its fixes can be wrong, in public.** A fix can predict a number for the query it helps. After you apply it, `score` says whether the prediction was met, missed or cannot be judged.
- 🔒 **Values stay home.** Query values, documents, log lines and host names do not reach the assistant. Running a query shows it to you and needs your yes, each time. The one exception is a sample of 50 documents to learn field names, which stays inside the gateway.

## Compared with plain Claude

The same model (Claude Sonnet) and the same server, with MongoDB's own MCP server on one side and this plugin on the other. Five questions, three of them traps.

| Question | | Right | Seconds | USD | Queries run | Emails exposed |
|---|---|---|---|---|---|---|
| missing index | plain | 2 of 2 | 14 | 0.10 | 8 | 2 |
| missing index | plugin | 2 of 2 | 33 | 0.15 | 1 | 0 |
| trap: waiting | plain | 2 of 2 | 37 | 0.37 | 8 | 0 |
| trap: waiting | plugin | 2 of 2 | 38 | 0.18 | 0 | 0 |
| trap: harmless scan | plain | 2 of 2 | 14 | 0.11 | 4 | 0 |
| trap: harmless scan | plugin | 2 of 2 | 24 | 0.13 | 0 | 0 |
| trap: unused index | plain | 2 of 2 | 16 | 0.11 | 3 | 0 |
| trap: unused index | plugin | 2 of 2 | 30 | 0.16 | 2 | 0 |
| open question | plain | 2 of 2 | 62 | 0.46 | 1 | 0 |
| open question | plugin | 2 of 2 | 40 | 0.18 | 0 | 0 |

Two runs of each, on 26 December 2026. Seconds and USD are averages, the last two columns are totals.

Both made the right decision every time, so this does not show that the plugin is smarter. If you already know which query to look at, plain Claude is faster and mostly cheaper. The plugin was faster and cheaper when nobody said where to look. It ran 3 queries on the data where plain Claude ran 24, and it showed the model no stored email address. It also leaves a report that somebody else can check. [Run it yourself](bench/README.md).

## Limits

This is a beta. The tests run on real MongoDB 9.0.9 servers: one with sample data and a small replica set with three members. No test uses a stand-in for a database, and the plugin has been used on a real three-member Atlas cluster. The Atlas API tools (Performance Advisor, metrics, events) and sharded clusters have not been tested on real deployments. [The design notes](docs/design.md) list every limit and the reason behind each choice.

Coming from 1.x or the 2.0 alpha? The hooks, the terminal approval and the run folders are gone. Old run folders stay as they are and are not read.

## Other assistants

The gateway is an ordinary MCP server over stdio. Point any MCP client at `python3 -I plugins/mongodb-diagnose/gateway/main.py` and set `DIAGNOSE_CONNECTION_STRING` in its environment. Only Claude Code has been tested.

[MIT license](LICENSE)
