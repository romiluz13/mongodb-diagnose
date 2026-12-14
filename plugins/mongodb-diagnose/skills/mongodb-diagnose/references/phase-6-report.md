# Phase 6. Decision-first report and operator handoff

Open Phase 6 after the disproof gate. Save `dispositions.json` as a map from each unused live
tool name to `Deferred: reason`, `Refused: reason`, `Unavailable: reason`, `Not applicable: reason`
or `Not assessed: reason` with a specific explanation. An intended use is not a reason.
The helper derives actual outcomes, exclusions, drift and absences. In `draft.json`, use schema 2,
ordered unique R receipts and C claims. Example of an honest limitation:

```json
{
  "schema":2,
  "receipts":[{"id":"R1","type":"operator","statement":"No earlier interval retained","attribution":"operator"}],
  "claims":[{"id":"C1","kind":"limitation","title":"Earlier interval unavailable",
    "severity":"info","confidence":"low","statement":"The latency comparison is unavailable.",
    "receipts":["R1"],"disproof":{"test":"Request earlier telemetry","outcome":"inconclusive","receipts":["R1"]}}]
}
```

Claim kinds: finding, hypothesis, opportunity, limitation. Severity: critical, high, medium, low, info.
Confidence: high, medium, low. Prioritize material impact, strength of evidence and reversibility.
Disproof outcomes: survived, inconclusive, refuted. Withdraw refuted findings. Require separate
counterevidence for high confidence or severity. Put numbers in receipts, not author-written prose.
Do not claim causality or recommend a change solely from an exact quote or a single planner result.

Each receipt has `id` and `type`. Use `observation` with `observation` ID from facts, `calculation`
with `op` (sum, mean, difference, ratio or percent), `inputs` of prior receipt IDs, `value`, `unit`;
`document` with `source` D ID, `served_url`, `sha256`, `applicability` exactly as in SOURCES.md,
`line` and exact single-line `quote`; `code` with approved `root` index, relative `path`, `revision`,
`start`, `end` and SHA-256 of those lines including original endings in `sha256`. Skill references
are contextual only, never proof. Label unsupported observations as explicit gaps, not measurements.

Optional `fix` contains `action`, `risk`, `test`, `rollback`, `verify` (reviewed observation name)
and `documents` (supporting document receipt IDs also cited by the claim). Hand over changes for
independent operator review, not execution. Missing evidence cannot be fixed by prose.

Run validate, or validate --partial for an explicitly incomplete assessment. Check verify before
presenting BRIEF.md, REPORT.md, FIX-PLAN.md and the sanitized handoff. Review relevance, scope,
denominators, validity window, counterevidence and every causal conclusion independently.
Never upload operational details. Delivery seals the run. Verification is a new linked invocation
with fresh confirmation. No application edits or deployment changes, including after delivery.

Phase key: hazel
