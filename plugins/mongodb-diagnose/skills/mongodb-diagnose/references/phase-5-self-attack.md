# Phase 5. Disprove candidate findings

Read `status`, `findings/LEDGER.md` and the evidence pointers for the active decision. Treat the first answer as revisable. Start with the claim whose rejection would most change the operator's action. Do not open new areas to strengthen a weak story.

## Challenge every claim

1. Trace the symptom through caller, shape, workload, plan and impact. Which links are direct observations, which are inferred and which are absent? Recheck field, unit, denominator, member, target, window, sample coverage and source attempt. A successful call or digest alone does not prove a value. Check secondary numbers as carefully as the headline.
2. Name the strongest competing explanation and a result that would favor it. Examples: application pool wait rather than query latency; a cache or traffic change rather than a new plan; a rare job on another member rather than an unused index; mixed legacy types rather than missing data. Look for contrary evidence, not another copy of the original result.
3. Use existing evidence first. A further read must be policy-admitted, within remaining budget and capable of changing the decision. Never retry uncertain work or launch a probe to rescue a claim. If blocked, state what the operator can check and how each outcome changes the verdict.
4. Recheck each quotation against its saved passage, exact product, release, hosting and prerequisites. A lexical match or a specialist rule cannot establish local causality. Reconcile any bounded independent reading per `references/briefs.md` yourself.
5. Record keep, downgrade or drop with the evidence and reason. Resolve each pending Q, I and unmet checklist row to a supported claim ID, scoped negative result, dismissal or explicit gap. Merge duplicates with one demonstrated cause. Preserve rejected alternatives and the strongest contrary evidence for recovery.

## Revisit the decision

- **Incident:** recheck the first mitigation proposal or hold against the latest evidence. Separate detected impact, timing of changes and proof of cause. Without matched windows say comparison unavailable, not regression or recovery. Give the next recheck, escalation trigger and owner.
- **Verification:** compare the linked result and guardrails to criteria fixed before evaluation. Regression on a guardrail matters even if the target improves. Missing provenance or mismatched populations mean inconclusive.
- **Baseline:** retain full coverage and gaps, including unobserved clients and windows. **Triage** names the first safe discriminator. **Deep dive** states whether the original hypothesis survived, was refuted or remains blocked.

## Prepare the supported draft

Write `draft.json` using the current contract: schema, typed receipts and claims. Put the decision first, then rank by measured impact, confidence and reversibility. Cite receipts by ID in structured fields, not narrative. Keep numbers in verified receipts. Keep MEASURED, DOCUMENTED, INFERRED and OPERATOR-PROVIDED distinct. Historical summaries, hand-entered comparisons, plans, estimates and skill excerpts cannot replace current observations.

For each claim include severity, confidence, cited support and `disproof` with a specific test, outcome and receipt IDs. Use `survived` only for a performed challenge, `inconclusive` when evidence is inadequate. High severity or confidence requires separate direct countercheck evidence. Withdraw a refuted diagnosis; retain the reason in the ledger. A plausible but unsupported explanation is at most a hypothesis with its real basis. If no basis exists, record the gap without inventing a receipt.

Only attach a proposed `fix` to a supported finding or opportunity with applicable cited documentation. Include action, owner and prerequisite, risk, representative test, rollback trigger and read-only verification specification using a reviewed observation tool. Keep the finding even if its proposed remedy lacks a basis. No operator change is authorized.

Record the disproof decision and honest phase result as described in `references/shell-and-recording.md`. Check `validate --phase 5`. Only final `validate` generates the brief, report and tickets; never hand-edit generated output.

Phase key: dogwood
