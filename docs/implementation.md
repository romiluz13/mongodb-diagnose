# Diagnose v2 implementation and release record

Status: **alpha, native qualification outstanding**. Baseline: [834bcbd](https://github.com/romiluz13/mongodb-diagnose/tree/834bcbd78edd0c63fcac2e5bbb8405995facad90).
Scope: one explicit invocation, one deployment, no application, database or Atlas edits.
This record tracks testable design decisions; it is not a record of a customer diagnosis.

## Decisions that survive a handoff

1. The [packet](../plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts/packet.py) is a
   verified snapshot, not a trust anchor on its own. Install from a reviewed distribution.
   The launcher checks the loader before using it. The loader checks normalized launcher
   pins, all modules, references, generated policy and command forms before importing.
   Never patch a copied packet; create a new run after updating the distribution.
2. The [journal](../plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts/journal.py) is
   authoritative. Serialized appends validate the prior sequence and hash, flush the
   event and publish replaceable projections. A crash after admission leaves an uncertain
   charge, never a license to retry. The journal has a 128 MiB cap. Replay is linear in
   recorded bytes, with additional checks against past attempts. This is a bounded local
   workflow, not a shared database. A file owner who can replace the entire installation
   is outside the integrity model.
3. A step groups attempts. It does not commit their results. A planning fingerprint
   preserves ordered arguments; a unique attempt is the accounting unit. Recovery
   never relies on a summary, Markdown edits, timestamps of notes, or another agent's
   memory. Only an explicit cancellation can retire an unsent plan. Attempt time is
   wall time observed by the host, not measured server execution time.
4. A separate operator terminal confirms scope and independently configured read-only
   access. A submitted prompt is not proof of human identity. Probe challenges bind
   a decision, cost and argument fingerprint for five minutes and one recovery
   generation. A consumed or interrupted grant cannot be inherited. An interactive
   terminal is an operational separation, not a cryptographic proof of who typed.
5. The adapter can only verify events and fields the host actually supplies. The helper
   never connects directly. A missing post-event holds further work until reconciled.
   Opaque results cannot become measurements. No synthetic test substitutes for an
   observed native compaction, approval or tool outcome.
6. The draft references observations and source passages, not copied measurements.
   Rendering and verification share validation and canonical serialization.
   The reported `ready` status concerns a particular evidence package, never product
   release readiness, customer health or permission to act. Manual relevance review
   remains necessary; no syntax checker proves semantic entailment.

## Finding-to-test checklist

All paths below are relative to [tests/](../tests). Run the full suite from the root
with `python3 -IB -m unittest discover -s tests`. Failure of a mandatory assertion
blocks promotion. See [evaluation.md](evaluation.md) for exact native trial inputs.

| Finding | Acceptance case | Regression files |
|---|---|---|
| 01 | A partial group cannot close. A pending generation cannot pass FINAL. | [Journal](../tests/test_journal.py), [workflow](../tests/test_workflow.py) |
| 02 | Reject the reported count 768543 for the recorded 25; recompute quantities and units. | [Workflow](../tests/test_workflow.py), [claims](../tests/test_claim_contracts.py) |
| 03 | No unnamed deployment inheritance; same names are not identity; hostless recovery requires reconfirmation. | [History](../tests/test_journal_history.py), [workflow](../tests/test_workflow.py) |
| 04 | No write authority during setup, after delivery or after abandonment. | [Invocation](../tests/test_invocation.py), [workflow](../tests/test_workflow.py) |
| 05 | Separate attempts cost separately. Unknown expensive attempts cannot replay. | [Journal](../tests/test_journal.py), [history](../tests/test_journal_history.py) |
| 06 | Bound recovery input, preserve contrary evidence and next steps across repeated compactions. | [Journal](../tests/test_journal.py), [input bound](../tests/test_invocation.py) |
| 07 | Distinguish declared, sampled and merged types. Reject incompatible schema options. | [Policy](../tests/test_policy.py), [schemas](../tests/test_policy_live_shapes.py) |
| 08 | Require all expected shards and per-shard bounds; invalidate truncated statistics. | [Policy](../tests/test_policy.py), [receipts](../tests/test_workflow.py) |
| 09 | Deployment time exhaustion leaves independent research and rendering clocks. | [Journal](../tests/test_journal.py) |
| 10 | Incident first decision and comparison abstention on mismatched or missing windows. | [Modes](../tests/test_diagnostics.py), [grader](../tests/test_eval_grading.py) |
| 11 | A plan or heading is not use. Reject missing coverage, drift and unverified specialist sections. | [Inventory](../tests/test_policy_inventory.py), [workflow](../tests/test_workflow.py) |
| 12 | Reject duplicate IDs, unsupported prose numbers, empty fixes and stale references. Preserve partial gates. | [Contracts](../tests/test_claim_contracts.py), [workflow](../tests/test_workflow.py) |
| 13 | Distinguish installed hooks from instructed recovery. Preserve isolation between sessions. | [Invocation](../tests/test_invocation.py), [packet](../tests/test_packet.py) |
| 14 | No private prerequisite in public checks. Missing or duplicated native trials cannot pass. | [Portable CLI](../tests/test_eval_cli.py), [paired trials](../tests/test_eval_trials.py) |
| 15 | No executing probe by default. One scoped terminal confirmation cannot be reused. | [Policy](../tests/test_policy.py), [workflow](../tests/test_workflow.py) |

## Rebuild and review

After changes to instructions, policy or runtime, run these from the checkout:

```sh
python3 -IB tools/generate_policy.py
python3 -IB tools/forms.py
python3 -IB tools/build_packet.py
python3 -IB eval-harness/check-split.py
python3 -IB -m unittest discover -s tests
python3 -IB eval-harness/test_eval_harness.py
python3 -IB eval-harness/run.py --offline
```

Do not put caches in the shipped skill. Changes to any member invalidate the
packet until resealed. Keep each Python module below 500 lines. The original
historical inventory and prose lock refer to v1; the optional maintainer job
reconstructs that revision, never treating its old procedure as v2 policy.

## Release blockers and next safe step

- Obtain independent, sanitized, paired native captures for each supported host/model.
  Record incomplete or missed boundaries as inconclusive. Inspect the actual post-tool
  envelope, session continuity, operator terminal separation, incidence of false
  refusals, support for restricted roles, and system-specific file handling.
- Repeat with a larger independent fixture before generalizing diagnostic accuracy.
  Review every unsupported claim, incorrect abstention and missed high-impact issue.
  Publish denominators and variance, not just best-case results. Record deployed
  versions, input schema digests and fixture hashes per run.
- Trust only the documented [offline handoff](contracts.md) in a separate consumer
  after compatible schema, replay, privacy and native qualification. The bundle is
  not a dispatch request. No credentials or reusable approval cross that boundary.
- Rollback: stop new invocations, retain sealed packets, and select a previously
  qualified read-only distribution for new runs. If none is qualified, use
  operator-run diagnostics. Never restore automatic ticket execution.
