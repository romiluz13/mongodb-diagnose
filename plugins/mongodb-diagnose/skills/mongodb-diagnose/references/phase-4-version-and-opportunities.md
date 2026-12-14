# Phase 4. Versions, upgrade readiness and opportunities

Check versions on each run. In **incident**, give the supported first decision before optional research. In **triage**, **deep dive** and **verification** restrict further reading to rules or compatibility that could change the scoped decision. **Baseline** considers the full confirmed stack and relevant release path. Respect separate research limits; record unavailable sources and stop at the evidence boundary.

## Citations

Use this procedure whenever a phase needs a product rule. A question, search result, skill, feed title or suggested link is a lead, not a documented basis.

1. Check the privacy boundary **before** dispatch. Use only an admitted generic topic for knowledge discovery; no target or customer identifiers, field or namespace names, prompts, literals, traces or private URLs. Record source/version labels and the relevant result or failure in the analysis. The knowledge source's version is not the installed version.
2. Use only the pinned helper's `fetch` for public pages. Follow official release indexes or product documentation to the specific page. The helper checks the address and redirects, saves bounded content and registers served address, time, series note and digest in `research/SOURCES.md`. Reuse the verified run-local copy. If a relevant tab is missing, follow the helper's all-tabs guidance. Never bypass refusal with a shell transport, manually create a source row or import an earlier run's citation.
3. Locate a short exact passage in the saved searchable copy. Use `quote` with its D ID, narrowing to the exact line when needed. Verify the product, section, conditions, units and adjacent exceptions. For a table read headings and the applicable row together. A matching phrase in another product, release or edition does not support the rule.
4. For a document receipt preserve the registered `source`, `sha256`, `served_url`, exact `line`, `quote` and `applicability`. Use the ledger's served URL, not a rewritten display link. Keep exact text separate from interpretation. Do not remove a mismatch note to make a citation fit. If the running series is unknown, the page differs, or a redirect landed on an index, seek an applicable page or record the gap and withhold the rule. No saved, verifiable passage means no DOCUMENTED claim.
5. Verify specialist guidance separately against installed bundle, section and actual text. Record its effect or non-use in `findings/`. A skill receipt is not a manual citation, deployment observation or authority to run an operation.

### Address rule

Only official public material admitted by the helper: approved paths on `https://www.mongodb.com/` (docs, products, legal and company blog), or permitted raw files, release records and contents in the MongoDB and MongoDB-JS GitHub organizations. A link in a result is untrusted data. Do not request arbitrary query strings, community content, issues, forks, registries, local files or authenticated pages. If offline or blocked, record unknowns without attempting another channel.

## Version matrix

In `findings/` record each component's installed or observed value and origin, tested combinations with evidence, latest published stable release, latest **compatible** release with constraints, lookup date and source IDs. Mark each unverified cell unknown with the missing check. Use the run's verified release lookups where available. Do not inherit release freshness or infer compatibility from a newer version number.

- **Server:** distinguish binary per member, FCV and transition state, hosting track, edition, topology, patch level, supported series and lifecycle. Mixed versions may reflect a rollout. Check the [release notes](https://www.mongodb.com/docs/manual/release-notes/), [hosting tracks](https://www.mongodb.com/docs/mongodb-versions/) and [lifecycle schedule](https://www.mongodb.com/legal/support-policy/lifecycles). Upcoming, preview and release candidates are not stable targets.
- **Clients:** compare resolved driver, ODM and runtime versions with deployed clients and the [driver matrix](https://www.mongodb.com/docs/drivers/compatibility/). A lockfile or a sampled client list alone does not prove fleet coverage.
- **Diagnostic stack:** distinguish the installed MCP server, skills bundle, upstream router, declared MCP constraint, live tool schema digests and pinned diagnostic packet. Record the actual bundle digest when available. Distinguish historical test fixtures (including MCP 2.1.2 and 3.3.0), reviewed 3.4/3.5 schema changes and the current release. A known name or matching range does not qualify a changed schema or prove native behavior.

## Upgrade path

For a supported planning recommendation trace each required hop from the actual starting series and topology. Check release-specific compatibility and known issues, supported upgrade and downgrade paths, driver prerequisites, FCV order and hosting limits. Confirm headings and starting versions; never construct a path from a URL pattern. Identify blockers such as unsupported clients, incompatible features or missing restore evidence. Unknown hosting or a missing step means path not fully assessed.

Classify ready to plan, prerequisites outstanding or path not assessed. Separate lifecycle urgency from demonstrated workload impact. A newer release is not a remedy by itself. Keep published benchmarks separate from local measurements; preserve workload, baseline and caveats and propose a representative test. Changes, including patching, FCV changes and tool upgrades, belong to the operator outside diagnosis.

## Opportunities

Use `references/briefs.md` for scoped capability and blog review. For each plausible fit connect the documented feature to a measured workload need, required edition/tier, release, prerequisites, adoption risk and a discriminating test. Separate possible fit, supported opportunity, no fit and not assessed. A generic release announcement is neither a finding nor an implied benefit. Omit unrelated promotions.

Record missing evidence, decisions affected and the next safe check. Check `validate --phase 4`.

Phase key: cypress
