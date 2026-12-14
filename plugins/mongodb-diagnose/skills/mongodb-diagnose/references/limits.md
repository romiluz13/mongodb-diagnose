# Interpreting diagnostic limits

The items below are checks and official source leads, not evidence from this run. Before asserting product behavior, use `references/phase-4-version-and-opportunities.md` to verify the exact rule, running series, edition and hosting. The pinned policy and live schema may be narrower than the product. An available operation is not authorization.

## Population, clock and unit

- Identify the deployment, member, role, namespace, shape, workload, cohort, source, selection policy, interval and denominator. State coverage over **which population**. A slow-only log, current-operation snapshot, sample or top list does not describe all traffic. Do not add overlapping sources, average percentiles or extrapolate a sample without a supported sampling model.
- Distinguish application wall time, tool elapsed time, server execution time, time waiting for locks or checkout, and cumulative counters. A single snapshot does not show a growth rate. For a rate use valid interval deltas from the same member and counter epoch, divided by measured elapsed time. Check restarts, elections, evictions, rollovers, configuration changes and clock uncertainty. An unknown reset invalidates the comparison.
- For [collection statistics](https://www.mongodb.com/docs/manual/reference/operator/aggregation/collstats/) check unit scaling, count accuracy, scope and counter origin. A latency total divided by matching operations is a mean, not a percentile. Never divide by zero. A scan counter alone does not identify a shape.
- For [index statistics](https://www.mongodb.com/docs/manual/reference/operator/aggregation/indexstats/) check member, `accesses.since`, counted operation classes and reset conditions, including rebuilds and [visibility changes](https://www.mongodb.com/docs/manual/core/index-hidden/). Account for TTL, uniqueness, migrations, replication and clients absent from code before reasoning about redundancy.

## Sampling and counts

Check [sample behavior](https://www.mongodb.com/docs/manual/reference/operator/aggregation/sample/) for first-stage, population and shard constraints. The skill adds a conservative margin: for each expected plain shard, positive unscaled size and count, `floor(9 × count / 10) > 100`, and `20 × N` strictly below that lower count. Require integer N from 1 through 200 for **both** empirical `collection-schema` and approved `$sample` summaries. For 1,500 documents on the smallest shard the skill allows at most 67, not 75. Never use a cluster total to qualify a small shard.

Missing, duplicate, stale or truncated shard rows, uncertain source semantics, views and time series are reasons to defer. Never compensate with repeated samples or a scan. Record actual n, selection bias and whether data-bearing field names would be exposed. A small minority or large-document tail can be absent from a valid sample. Compare [validator rules](https://www.mongodb.com/docs/manual/core/schema-validation/) separately from sampled and merged output. For mixed types verify [sum behavior](https://www.mongodb.com/docs/manual/reference/operator/aggregation/sum/) and [comparison order](https://www.mongodb.com/docs/manual/reference/bson-type-comparison-order/) against the actual expression.

Counts require independent authority; no probes excludes counts. Even for a scoped presence or type test, policy requires complete plain-collection statistics, at most 100,000 documents total and strictly less than 32 MiB total. These are operating ceilings, never approval. Defer sensitive checks to the operator. A result limit or byte cap is not a scan limit. Count every attempt, including unknown outcomes. Do not retry an uncertain expensive request.

## Telemetry and planner limits

- [Query statistics](https://www.mongodb.com/docs/manual/reference/operator/aggregation/querystats/): verify enablement, retention, sampling rate, field layout and hash semantics for the actual version. Report collected operations, not total requests. A cache entry can disappear without the workload disappearing.
- [Logs](https://www.mongodb.com/docs/manual/reference/command/getlog/) and [profiler](https://www.mongodb.com/docs/manual/tutorial/manage-the-database-profiler/): check thresholds, sampling, truncation and retention. No repeat global reads or profiling changes. A quiet interval can be a collection gap.
- [Explain](https://www.mongodb.com/docs/manual/reference/method/cursor.explain/): distinguish optimizer choice from execution. An executing verbosity is a probe. An approximate shape, missing option, different member or single run cannot prove production latency.
- [Hosting limits](https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/): verify tier and supported sources. Refusal or absence is not a healthy measurement.

## Focused design checks

For index hypotheses verify [selectivity](https://www.mongodb.com/docs/manual/tutorial/create-queries-that-ensure-selectivity/), [equality, sort and range](https://www.mongodb.com/docs/manual/tutorial/equality-sort-range-guideline/), [sort order](https://www.mongodb.com/docs/manual/tutorial/sort-results-with-indexes/) and [TTL](https://www.mongodb.com/docs/manual/core/index-ttl/). For client hypotheses check [pool behavior](https://www.mongodb.com/docs/manual/administration/connection-pool-overview/) and the specific installed driver documentation. For baseline use the applicable checklists in `references/briefs.md`.
