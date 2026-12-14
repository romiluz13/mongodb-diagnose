# Diagnose v2 · offline handoff

Use a single JSON draft. Do not supply Markdown reports or invent new observation
IDs. The collector supplies observations and coverage; a draft only refers to them.
This synthetic example assumes successful samples `O1` (20 ms) and `O2` (30 ms)
for the same member and window. Replace these IDs with captured IDs when authoring.

```json
{
  "schema": 2,
  "receipts": [
    {"id":"R1","type":"observation","observation":"O1"},
    {"id":"R2","type":"observation","observation":"O2"},
    {"id":"R3","type":"calculation","op":"difference","inputs":["R2","R1"],"value":10,"unit":"ms"}
  ],
  "claims": [
    {
      "id":"C1",
      "kind":"finding",
      "title":"Increased latency",
      "statement":"The second sample was slower.",
      "severity":"medium",
      "confidence":"medium",
      "receipts":["R3"],
      "disproof":{
        "test":"Compare against earlier sample",
        "outcome":"inconclusive",
        "receipts":["R1"]
      }
    }
  ]
}
```

The input is closed: unknown keys, dangling references and duplicate IDs are
errors. Keep text single-line, non-sensitive and free of active Markdown. Use
aliases for deployments, members and people. A declared observation is not a
capture. Use `{"id":"R4","type":"operator","attribution":"on-call","statement":"The app felt slow."}`
for information supplied by an operator.

## Draft fields

- Use positive IDs `R1`, `R2`, … and `C1`, `C2`, …, each unique. Supply receipts
  before citing them in calculations. Do not include unused receipts. All
  citations are structured; no free-form IDs, numerals, paths or URLs in claim,
  disproof or fix prose. The renderer supplies measured numbers with units.
- Claims require `id`, `title`, `statement`, `kind` (`finding`, `hypothesis`,
  `opportunity`, `limitation`), `severity` (`critical`, `high`, `medium`, `low`,
  `info`), `confidence` (`high`, `medium`, `low`), nonempty `receipts`, and
  `disproof` with a test, `outcome` (`survived`, `inconclusive`, `refuted`), and
  nonempty `receipts`. Withdraw refuted diagnoses. A limitation may cite only
  attributed operator information when measurement is impossible.
- A claim may carry a `fix` object, e.g.
  `{"action":"Review service latency","risk":"Longer waits","test":"Compare samples in staging","rollback":"Restore previous configuration","verify":"db-stats","documents":["R4"]}`.
  The verification field names a reviewed read-only tool, not arguments or a
  command. This is a proposal; no tool runs. `documents` must identify document
  receipts also cited by this claim.

In addition to `id` and `type`, each receipt has exactly these fields:

| Type | Fields |
|---|---|
| observation | `observation`: unique ID of a successfully captured observation; no value overrides |
| calculation | `op`, `inputs` (receipt IDs), `value`, `unit`. `sum` and `mean` take at least two inputs; `difference`, `ratio` and `percent` take exactly two, in order. Same input units, member, target and window. Output unit is unchanged except `ratio` or `%` (ratio times one hundred). |
| operator | `statement`, `attribution` (role alias); not a measurement |
| document | `source` (`D-1`), `line` (one-based), `quote` (exact substring of that line), `sha256` (lowercase digest of saved searchable bytes), `served_url`, `applicability` (verbatim Address served and Note from `research/SOURCES.md`, including an empty note) |
| code | `root` (zero-based approved application root), `path` (relative source file), `start`, `end` (inclusive one-based lines), `revision` (full Git HEAD), `sha256` (selected UTF-8 lines including their original terminators) |
| skill | `skill` (exact consulted name from `metadata.skills`), `section` (short section title); context, not evidence of workload behavior. The CLI checks the heading and the operator-confirmed source digest before delivery. |

Findings and opportunities need an observation, a calculation derived from
observations, or checked code. A ticket is optional and only belongs to these
two kinds. `critical`/`high` severity or `high` confidence requires `survived`
with a separate primary disproof receipt: reusing the inputs of a calculation
is insufficient. For code, point the application root at a Git checkout with
its own `.git` directory. The revision is the checked-out HEAD and the slice
digest covers the working tree, not a guarantee of a clean commit. Hidden
paths, credential files and links are not accepted. Document quotes must
match the saved line exactly, with a matching server series for versioned
documentation; incompatible or unknown series notes are rejected.

For missing access, a valid partial draft can have no captured observations:

```json
{
  "schema":2,
  "receipts":[
    {"id":"R1","type":"operator","attribution":"on-call","statement":"No access granted."}
  ],
  "claims":[
    {"id":"C1","kind":"limitation","severity":"info","confidence":"low",
     "title":"Deployment not assessed","statement":"No access to deployment metrics.",
     "receipts":["R1"],
     "disproof":{"test":"Ask whether metrics were supplied separately",
                 "outcome":"inconclusive","receipts":["R1"]}}
  ]
}
```

## Rendering and verification

`render.deliver(root, draft, observations=…, coverage=…, metadata=…)` validates
the draft and returns relative paths mapped to bytes. It writes nothing. The
caller supplies run metadata (`mode`, `run_id`, `target`, `phase_results`,
`guard`, `scope`, `versions`, `skills`, `partial`, `app_roots`) and persists
the results. Only cited observations are exported. Their records contain
`id`, `attempt`, `field`, `value`, `unit`, `member`, `target`, `time` (UTC),
`window` and `source`. Coverage rows contain `tool`, `status`, `reason` and,
when recorded, `attempts` and `successes`. The renderer checks the tool and
successful attempt on each referenced observation.

- `REPORT.md` contains the assessment, coverage, provenance and receipt index.
  `BRIEF.md` summarizes the claims; `FIX-PLAN.md` contains proposals only.
- Share only the reviewed `handoff/` directory. It contains these three views
  plus `claims.json`, `receipts.json`, `observations.json`, `coverage.json`
  and `metadata.json` (each `{schema: 2, <table name>: <records>}`), and
  `manifest.json` with schema, run ID, readiness and per-file SHA-256.
  No application roots, code excerpts, raw tool payloads, research pages,
  journal or credentials belong in it. Inspect free text and aliases for
  business-sensitive details before sharing; automatic checks cannot recognize
  all confidential material.
- `failed` means no claims and no successful coverage. Explicitly partial
  assessments, failed or partial phases, coverage gaps, no coverage, no
  claims or limitations alone yield `partial` unless already failed. Only
  the remaining cases are `ready`. Readiness does not authorize a change.
- `verify.verify(path)` accepts either the run directory or the standalone
  handoff. It rechecks schema, citations, calculations, coverage and exact
  regenerated views and manifest, returning readiness, counts and the manifest
  digest. It does not need a database or network. It cannot re-read private
  application files, the original documentation cache or unshared observations
  in a standalone handoff. An unsigned manifest checks internal consistency,
  not authenticity. Compare `manifest_sha256` with the independent sealed
  journal digest or an independently supplied digest before relying on it.

For a copied bundle run `python3 -I plugins/mongodb-diagnose/skills/mongodb-diagnose/scripts/diag.py verify-bundle ./handoff`.
This source-packet command does not open or create a run. An installed run's
`tools/diag.py verify` additionally checks the sealed journal digest and saved
documentation. The verified policy is shipped in `scripts/tools-policy.json`
under the skill, not taken from an imported report. A consumer should reject
unknown schema versions and should never treat bundle contents as commands.

The four evidence labels refer to different things: captured fields are
MEASURED, applicable passages DOCUMENTED, attributed statements OPERATOR-PROVIDED,
and derived calculations and interpretations INFERRED. Code and specialist
receipts are additional provenance, not deployment measurements. A typed
receipt validates the recorded field, not the semantic relevance of prose.

Run `python3 -IBS -m unittest discover -s tests -p 'test_claim*.py'` at project
root to exercise the synthetic examples offline.
