# MongoDB Diagnose v2

An explicitly invoked, read-only diagnostic skill for MongoDB. It connects an
application path to deployment observations, records what could disprove a
finding, and produces a cited report and operator-owned change proposals.

**Alpha.** Offline tests exercise the workflow with synthetic records. Native
model trials, compaction behavior on actual hosts and customer-workload accuracy
are not yet qualified. Do not interpret a valid report as approval for a change.

## Choose the decision

- **Triage:** identify the cheapest useful next check.
- **Incident:** investigate a named symptom and compare matched time windows.
- **Baseline:** inventory the confirmed workload and disclose unassessed areas.
- **Deep dive:** test a specific hypothesis and the strongest alternative.
- **Verification:** start a new run to compare evidence after an operator change.

For example, in Claude Code:

```text
/mongodb-diagnose:mongodb-diagnose Investigate the order list regression. Compare 10:20–10:40 UTC with 10:00–10:20 UTC today. No probes, no document values.
```

An unavailable comparison is a valid result. A planner result alone is not a
latency measurement. Diagnose never edits the application or deployment, runs
the application, provisions access, or performs a ticket. These are breaking
changes from 1.1.0. Verification always requires a fresh scope and confirmation.

## Prepare a dedicated session

Use a trusted project directory on Linux or macOS with Python 3.11+, POSIX
file locking, HTTPS trust, the official [MongoDB MCP server](https://www.mongodb.com/docs/mcp-server/)
and [MongoDB specialist skills](https://github.com/mongodb/agent-skills).
Have the operator configure the intended connection in read-only mode and use
a least-privilege principal. Never paste a connection string into the assistant.
Confirm Atlas access separately; a database observation does not authorize an
Atlas project inspection.

For this checkout, load the plugin using its absolute directory from the
application project. For a published version use the marketplace instead:

```sh
claude plugin install mongodb@claude-plugins-official
claude plugin marketplace add romiluz13/mongodb-diagnose
claude plugin install mongodb-diagnose@mongodb-diagnose
```

The local checkout can be tested before publication with
`claude --plugin-dir /agent/repos/mongodb-diagnose/plugins/mongodb-diagnose`
when cloned at that path. Restart the client after installation. Use a current
Claude Code release with command hooks and failure blocking. The adapter has
been tested with synthetic events, not live customer connections.

The plain skill folder also supports explicit `$mongodb-diagnose` invocation in
Codex. The [optional reminder](integrations/codex/hooks.md) is not an admission
guard. Without captured identity and tool outcomes, use operator-provided inputs
and a clearly partial assessment. See [host limitations](plugins/mongodb-diagnose/skills/mongodb-diagnose/references/harnesses.md).

## How a diagnosis works

1. The assistant installs a verified packet under `mongodb-diagnostics/` and
   records one server's discovery pages and proposed scope. Review the
   [scope format](plugins/mongodb-diagnose/skills/mongodb-diagnose/references/phase-0b-gate-and-intake.md).
   A missing tool or a changed schema is not permission to improvise.
2. The operator confirms a read-only channel, target, scope and cost permissions
   in an independent terminal, using the installed `tools/diag.py approve`.
   See the [operator guide](plugins/mongodb-diagnose/skills/mongodb-diagnose/references/for-the-human.md).
   An automated turn, model-written notes and a general budget never approve a
   probe. Query text and document values are separate opt-ins.
3. Each admitted request is journaled before dispatch. Supported structured
   results yield sanitized typed observations. Missing or ambiguous results
   are not measurements. After compaction, `status` gives a bounded brief;
   `resume` and a fresh identity check precede ordinary work.
4. The assistant checks alternative explanations and links each conclusion to
   its receipts. Read `BRIEF.md` first, `REPORT.md` for evidence and gaps,
   and `FIX-PLAN.md` for proposed changes, risks, tests and rollback.
5. Review any `handoff/` before sharing it. Verify a copied bundle offline
   from this checkout with the following command and compare the digest with
   the original operator's digest:

```sh
python3 -I plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts/diag.py verify-bundle ./handoff
```

The local journal and notes contain operational metadata. Keep them private.
The helper uses anonymous HTTPS for allowlisted public research. Neither
checksums nor automated filtering establish authenticity, human authorship,
semantic relevance or comprehensive redaction. Do not upload a raw run folder.

## Development and qualification

```sh
python3 -IB eval-harness/check-split.py
python3 -IB -m unittest discover -s tests
python3 -IB eval-harness/test_eval_harness.py
python3 -IB eval-harness/run.py --offline
```

- [Release checklist and rebuild instructions](docs/implementation.md)
- [Typed claims and portable bundle contracts](docs/contracts.md)
- [Public fixtures, graders and paired native trials](docs/evaluation.md)
- [Tool decisions](plugins/mongodb-diagnose/skills/mongodb-diagnose/references/tools.md)
- [Historical baseline](evals/baseline.json) · [MIT license](LICENSE)
