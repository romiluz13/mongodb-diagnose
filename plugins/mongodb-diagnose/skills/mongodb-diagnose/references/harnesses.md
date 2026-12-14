# Host and setup boundaries

Python 3.11+, POSIX file locking and system HTTPS trust for public docs. Use Linux or macOS. Native Windows is
not qualified. Set up MongoDB's official plugin separately. Configure the server read-only and a
least-privilege database principal outside the assistant. Do not inspect credential files or
change environment settings during diagnosis. For setup or version gaps load mongodb-mcp-setup
as reading guidance only. Never ask for secrets.

- Claude Code plugin: explicit `/mongodb-diagnose:mongodb-diagnose`. Requires command hooks with
  argument arrays, failure blocking, stable project/session IDs, and pre/post MCP events. Require
  Claude Code 2.1.295 or later for command-hook failure blocking. Verify actual hooks with a
  synthetic local fixture before relying on enforcement. `observed` means install binding was seen,
  not that the client passed qualification. Use a dedicated session. The plugin permits only the
  pinned helper and scoped draft edits during work. MCP stays held after delivery in that session.
- Codex: install the skill directory and invoke `$mongodb-diagnose` explicitly. The optional compact
  reminder is not a guard. Cursor and other clients: instructed only until their actual events,
  provenance and refusal behavior pass independent qualification.
- Without a verified hook, prefer offline analysis and operator-provided evidence. Only consider
  limited metadata work through an independently confirmed read-only channel. Never claim captured
  evidence without host receipts. No probes or sensitive reads on an instructed-only host.

If setup fails: explain the missing requirement, what remains available, and the smallest operator
step that would restore coverage. No writable fallback. A hidden host needs a stable operator
alias and fresh confirmation; otherwise hold. If the documentation service is unavailable,
record unknown and continue only with supported claims.

Host references: https://code.claude.com/docs/en/hooks and https://developers.openai.com/codex/hooks/
