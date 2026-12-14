# Commands, recording and recovery

Run one literal form at a time from the project directory. Substitute the trusted source folder
before install and the absolute returned run directory afterward. Quote paths containing spaces.
No scripts, shell expansion, pipes or redirection. No operator commands in this list.

## Recovery

After compaction read `status` (the same bounded projection as RECOVERY.md). If clear after a
context break use `resume --begin` first. Run `resume` on a pending generation; follow the
identity-only instruction or return to bounded preflight. Do not manually edit derived views.
If held, preserve state and obtain operator help. The supported decision is in the latest
decision event, not a chat summary. For earlier decisions follow exact event line pointers.
Read only focused slices; never reload entire histories, logs, skill catalogs or pages.

## Recording

Open each phase with its final key. Open a step with a short purpose. Hooks admit and record
individual operations automatically. Optionally pre-plan each group member separately with a
unique ID using `request.json` containing `tool` (unprefixed), `arguments`, `decision` and `cost`.
Use only sanitized, literal-free shapes and aliases. Cancel only a planned request proven unsent.
An executing probe requires an exact scoped one-use terminal decision after the `probe` proposal,
never a shared allowance. If the host cannot prove consent, hand off. No full user records in drafts.

Use `facts` for the latest typed observations. Address older observations through the request ID
in the derived snapshot. Write only sanitized working records in app/, findings/ or deployment/.
Save `decision.json` and run decision after each block. Example:

```json
{"hypothesis":"Planner mismatch","status":"held","reason":"Window missing","contrary":"No matching trace","next":"Request a dated trace","evidence":[]}
```

Use accepted, rejected, pending, held or inconclusive. In `assessment.json` use one key per
phase 1–5, each with `result` (passed, partial, failed, not-applicable) and a specific `basis`.
Run validate --phase for 0–5 before advancing. Do not mark a missing source as healthy.
For exact delivery inputs see `references/phase-6-report.md`. No follow-up work reopens a sealed run.

## Literal forms

For application discovery after approval, use a zero-based application root index, explicit
relative paths and one-based source lines. Page through `next` until null; disclose `incomplete`.
The locator prints only a verified code reference. Add the next receipt ID to it in the draft.

```agent-command
python3 -I RUN/tools/diag.py sources {root}
```

```agent-command
python3 -I RUN/tools/diag.py sources {root} {offset}
```

```agent-command
python3 -I RUN/tools/diag.py location {root} "{path}" {start} {end}
```

```agent-command
python3 -I {skill}/scripts/diag.py install
```

```agent-command
python3 -I RUN/tools/diag.py doctor
```

```agent-command
python3 -I RUN/tools/diag.py status
```

```agent-command
python3 -I RUN/tools/diag.py resume --begin
```

```agent-command
python3 -I RUN/tools/diag.py resume
```

```agent-command
python3 -I RUN/tools/diag.py inspect {run-name}
```

```agent-command
python3 -I RUN/tools/diag.py phase {n} {key}
```

```agent-command
python3 -I RUN/tools/diag.py configure
```

```agent-command
python3 -I RUN/tools/diag.py workflow
```

```agent-command
python3 -I RUN/tools/diag.py versions
```

```agent-command
python3 -I RUN/tools/diag.py identity
```

```agent-command
python3 -I RUN/tools/diag.py step "{title}"
```

```agent-command
python3 -I RUN/tools/diag.py plan {id}
```

```agent-command
python3 -I RUN/tools/diag.py cancel {id}
```

```agent-command
python3 -I RUN/tools/diag.py probe {id}
```

```agent-command
python3 -I RUN/tools/diag.py facts
```

```agent-command
python3 -I RUN/tools/diag.py decision
```

```agent-command
python3 -I RUN/tools/diag.py compare
```

```agent-command
python3 -I RUN/tools/diag.py fetch '{address}'
```

```agent-command
python3 -I RUN/tools/diag.py quote '{words}'
```

```agent-command
python3 -I RUN/tools/diag.py quote {source} '{words}'
```

```agent-command
python3 -I RUN/tools/diag.py validate --phase {n}
```

```agent-command
python3 -I RUN/tools/diag.py validate --partial
```

```agent-command
python3 -I RUN/tools/diag.py validate
```

```agent-command
python3 -I RUN/tools/diag.py verify
```

```agent-command
python3 -I RUN/tools/diag.py abandon
```
