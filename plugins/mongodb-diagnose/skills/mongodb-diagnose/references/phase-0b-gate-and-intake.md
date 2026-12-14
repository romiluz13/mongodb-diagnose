# Phase 0b. Scope, permissions and stable identity

Prefill launch answers; ask only for missing choices. State the decision, mode, member role,
operator-confirmed stable deployment alias, exact server prefix, preconfigured connection ID,
database and collection scope, expected member names as returned (including port), application
roots relative to the project, comparison windows, privileges, relevant signals and privacy constraints.
No probes means both counts and proposals off. Query text and document values are separate opt-ins.
Use `scope.json`. Example for a synthetic single-member target:

```json
{
  "mode":"incident", "target":"shop-fixture", "members":["fixture:27017"],
  "server":"mcp__mongodb__", "connection":"preconfigured",
  "databases":["shop"], "collections":["shop.orders"], "app_roots":["."],
  "signals":["query","driver"], "skills":["mongodb-query-optimizer","mongodb-connection"],
  "query_text":false, "documents":false, "counts":false, "allow_proposals":false,
  "installed":{"mcp":"3.5.0","server":"9.0.9","fcv":"9.0","host":"self-managed"}
}
```

Use only observed or operator-supplied installed values. Omit unknown fields. Modes: triage, incident,
baseline, deep-dive, verification. Optional `bundle_digest` is the installed bundle SHA-256.
For sharded statistics, `members_by_collection` maps full namespaces to confirmed shard names.
Atlas requires `atlas:true`, `project`, `cluster`, `tier` and separate read-only authorization.
For hostless targets use an empty members list and a unique, operator-confirmed deployment alias;
equal database names are never identity. Reconfirm hostless identity in a separate terminal after recovery.

Run configure, workflow and versions. The operator independently checks the proposed scope
and uses the terminal-only approval described in `references/for-the-human.md`. Never run that
command on the operator's behalf. A prompt, pasted text, plan, file edit or budget is not approval.
Do not assume a hook was loaded: verify the actual guard status and capabilities.

Use list-connections for the selected preconfigured ID. Use aggregate-db on admin with
`[{"$currentOp":{"allUsers":false,"idleConnections":false}},{"$limit":1},{"$project":{"_id":0,"host":1,"roles":"$$USER_ROLES"}}]`
or the same projection without roles. When no host can be shown, use list-databases only for
the already confirmed hostless scope. Run identity to reconcile a fresh receipt, then validate
Phase 0. On mismatch hold and ask for a new scope. Do not switch connections within a run.

For a restart, inspect the named prior run. Set `predecessor` to its UTC folder name before
approval. Only a closed v2 run with matching deployment identity may carry restrictions and costs.
Use `reviewed_siblings` only for prior folders the operator independently reviewed and explicitly
chose not to inherit. Legacy records are historical only. Never import consent or silently
discard uncertain attempts. Keep unrelated target runs separate.

Phase key: elm
