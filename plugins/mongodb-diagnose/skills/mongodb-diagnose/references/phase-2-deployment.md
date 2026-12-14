# Phase 2. Map deployment and workload

Use the active `workflow`, `status`, relevant Q rows and confirmed scope. Check the applicable `references/tools.md` entry and live schema before each read. A named source below is a lead, not permission. Stop affected work on target drift, recovery hold, uncertain prior dispatch, rising load, timeout or exhausted budget. Use `references/access.md` for operator handoffs.

**Incident:** begin with the affected path and window. Give a supported mitigation proposal or hold with owner, blast radius, rollback condition, recovery signal and unknowns before optional research or inventory. Revisit only if evidence changes it. **Triage** takes the cheapest discriminating read. **Deep dive** follows the chosen hypothesis and alternative. **Verification** checks the linked before/after criteria and guardrails. **Baseline** covers the full confirmed inventory, peak and ordinary windows, retaining unread rows and denominators. Never broaden access to fill a table.

## A. Identify what the evidence covers

Record target alias, member aliases and roles, connection generation, time, window, source, attempt and observation IDs in `deployment/DEPLOYMENT.md`. A member is not a deployment. Missing hosts, database-name matches and configured topology do not establish member continuity. Keep refused, missing, truncated, filtered, stale and unsupported results distinct from measured zero.

1. Reconcile confirmed databases and collections with visibility, `db-stats` and `list-collections`. Record visible versus authorized versus inspected counts; an unknown total stays unknown. Keep out-of-scope names private. For large baselines prioritize named and busy namespaces, then remaining confirmed collections within budget. Do not assume name order implies size.
2. In `deployment/COLLECTIONS.md` record collection kind and options, validator, validation action/level, capped, time-series and retention settings where available. Distinguish views, time series and bucket namespaces from plain collections. A missing option or failing stage does not prove a plain collection. Check `$listCatalog` only where supported and permitted.
3. For authorized `$collStats`, preserve host, shard, namespace, local time, count, unscaled logical bytes, average object bytes, storage/free bytes and index footprint. For sample eligibility use the complete, unfiltered single-stage storage statistics result. Require each expected shard exactly once, checked against confirmed membership. A projection, truncated batch, unknown type, ambiguous unit or missing shard cannot establish the bound. Cross-check `collection-storage-size` in like units. Separate latency and scan counters from elapsed tool time.
4. In `deployment/INDEXES.md` assign I IDs to ordered keys and options (unique, TTL, partial, sparse, collation, hidden), sizes, build state and per-member `$indexStats` accesses and start times. Reconcile `collection-indexes`, Search and Vector Search definitions with code. A declared index need not exist; an inventory discrepancy is not a drop recommendation.
5. Record observed server binary separately from hosting configuration, FCV and driver. Use an already admitted planner result if present. For scoped system metadata use only reviewed inclusion fields, exclude identifiers, and bound results. Distinguish replica configuration, member state, read routing and oplog window. The oldest available oplog timestamp and local time bound that member only. For sharding record shard keys, membership and settings; get lag, elections, distribution and missing details from the operator.
6. With independent Atlas approval confirm project, cluster and tier before inspection. Separate configured from running topology. Local deployment listings require confirmed local scope; omit other deployments. Never switch connections or enumerate unrelated projects. Startup warnings, if allowed, are separate from a global log read.

## B. Rank observed workload

Use the least sensitive, policy-admitted source that can answer the question. Record actual field coverage and sampling, not what the tool was expected to return. See `references/limits.md`.

- Separate grouped client metadata (driver, version, application alias and connection counts) from active operations and request rates. Keep external clients, background jobs, shells and diagnosis traffic distinct. A single snapshot misses intermittent clients.
- Query text is a separate gate, including restricted telemetry. With permission use bounded reviewed projections for `$queryStats` shape/key hashes, execution count, total execution time, first/last seen and as-of time where returned. A limited prefix is not the global top list. Rank only within the observed set, separately by frequency, cumulative cost and per-operation impact. Counters cover collected traffic only.
- A permitted global log is a single bounded read. Record truncation, actual interval and slow threshold or unknown. Keep raw logs and values out of notes. For existing profiler records use the approved inclusion fields, newest first, at most 100; never enable or alter profiling. Active operations describe current waits, not history. Distinguish lock waits, examined/returned counts and plan summaries from end-to-end latency.
- On an approved M10+ Atlas target, select only relevant advisor operations explicitly: index suggestions, drop suggestions or schema suggestions. Slow logs also require query-text authority. Record alert status, time span and page coverage. Neither a suggestion nor an alert establishes causality.

## C. Reconcile paths and compare windows

Match Q rows by namespace, operation, filter structure, ordering, projection, bounds and pipeline. A hash alone cannot identify a caller. Preserve many-to-many and ambiguous matches; tag server-only shapes and seek the owner before attribution. Reconcile models, index declarations and deployments. Show matched versus ranked shapes, unknown clients and member/database/collection/index coverage. Keep failed attempts out of measurement totals.

For incident or linked verification use `compare` only with actual summaries in run-local `comparison.json`. Its `current` and `previous` objects each contain:

- Equal, known `target`, `member`, `role`, `namespace`, `shape`, `workload`, `population`, `source` and `sampling` labels. If present, `deployment` must also match. Use stable aliases. Population identifies the cohort and selection criteria, not merely a sample count.
- `window_start` in UTC ISO format and positive integer `window_seconds`; equal durations, earlier window ending no later than the current start. Align load mix, seasonality, change boundaries and clock quality independently. Exclude rollout overlap and reset intervals.
- Explicit `complete: true`, `coverage: 1` for the defined cohort, `counter_reset: false`, positive integer `samples`, and `metrics` keyed by statistic and unit, such as `p95_ms`. Use comparable interval summaries, never cumulative snapshots. Require trustworthy denominators; normalize unequal exposure before comparing rates. Do not assume a sample represents all requests.

Keep a source pointer per value in the analysis. With missing or incompatible evidence say **comparison unavailable** and identify the gap; never supply defaults to make a match. A partial comparison supports only listed series. Change is current minus previous; percent uses the absolute prior value and is undefined at zero. These calculations are not receipts. Keep historical or operator data labeled; never relabel distinct windows for a claim. Verification without a linked baseline, threshold or guardrail is inconclusive.

Record remaining gaps and the next discriminating action. Check `validate --phase 2` before advancing.

Phase key: cedar
