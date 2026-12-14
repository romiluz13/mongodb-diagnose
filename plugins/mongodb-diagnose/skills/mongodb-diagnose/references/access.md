# Read-only access and operator handoffs

Use one confirmed deployment and its approved observation channel. A tool listing, role name, successful identity read, connection alias or unverified read-only assertion is not proof of safe access. Require the preflight evidence and host guarantees in `references/harnesses.md`. If unavailable, stay with setup guidance or an offline assessment. Never test permission by attempting a write.

## Separate the boundaries

- **Database:** confirm stable target, selected connection and approved databases, collections and members. A visible database set cannot identify a deployment. Recheck identity after interruption; hold on mismatch. Never switch to another connection or use a URI found in code.
- **Atlas:** separate authorization for the confirmed project, cluster and tier. Neither plane unlocks the other. Project-level metadata may include unrelated resources; avoid an overbroad read and request a scoped summary. Organization discovery, provisioning and access changes belong to the operator.
- **Sensitive data:** query text, document values, counts, executing probes and connection changes are separate decisions. No probes also excludes counts. A budget increase, broad assent, prior session, written note or successful role check is not a grant. Hand sensitive or unverifiable operations to the operator; do not solicit credentials.

Ask for the least privilege that can answer the named question. Verify role behavior against applicable documentation and actual admission results. For self-managed discussions, distinguish monitoring privileges such as `clusterMonitor` from `read` on a named database, which can expose user data. Do not assume either grants all metadata or recommend broader cross-database access to fill gaps. Record only role categories, scope and refusal reason. An empty or redacted role list is not a finding by itself.

## Request the smallest useful summary

State the missing observation, affected decision, approved alias, time window, unit, acceptable aggregation and fields to omit. Request existing sanitized evidence first, not raw command output. The operator controls any sensitive action outside diagnosis. Never instruct the operator to bypass a refusal or repeat an uncertain costly request.

| Decision | Minimum useful operator evidence |
|---|---|
| Client versus server delay | End-to-end, pool checkout, server selection and server execution distributions for the same path and cohort; request counts, errors and timeouts. |
| Cache, CPU or disk pressure | Matched member charts for CPU, disk latency, available space, cache, queue depth and traffic, with counter start/reset times. |
| Resilience | Member roles, elections, replication lag, read routing, write concern, oplog retention and incidents in the relevant window. |
| Upgrade readiness | Binary per member, FCV including transition state, topology, hosting track, driver and operational constraints. |
| Sampling and workload | Namespace kind, shard membership, count and unscaled bytes per shard; existing sampling settings, profiler threshold and observation coverage. |
| Shard imbalance | Per-shard data and request distribution, targeting and migration overlap, without keys or document values. |
| Index usage | Ordered specification and accesses since a known time on every read-serving member, restarts and infrequent workload schedule. |
| Access and transport | Effective role categories, database scope, access restrictions, TLS and audit status without usernames, addresses or keys. |
| Recovery | Backup retention and coverage, last successful restore exercise, measured recovery time and recovery point against objectives. |
| Search or streaming | Index readiness and relevance evaluation, or per-stage throughput, errors, lag and backpressure without queries, vectors or stream payloads. |

Record returned summaries as **OPERATOR-PROVIDED** with attribution, member, time, population and limitations; never convert them to current MEASURED observations. Missing evidence remains a gap. A handoff, ticket or closed run grants no change authority.
