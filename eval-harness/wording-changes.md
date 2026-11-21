# Slice 2 wording changes

Source lines refer to the frozen [MONGODB-DIAGNOSE.md](../../MONGODB-DIAGNOSE.md). Destination paths start at the shipped skill folder. The accepted [plan](../../plan-5-skill.md) and [build decisions and amendments](../../.team/r5/build-amendments.md) authorize the changes below. The [clause inventory](clauses.md) gives the individual source and destination locators.

## Standing rules

| Rule and source | Destination and change | Reason |
|---|---|---|
| R1, 51–58 | `SKILL.md` 21–29. Keep the four labels. After MEASURED, allow a direct predecessor result with the run, time and target. Use current evidence or a visible `Needs verification:` line for a current-state claim. Name the Citations reference in both places and refer to the skill's own limits. | D5 permits historical evidence because a restart cannot repeat expensive reads. D7 marks a claim about current state that still needs verification. D4 replaces old navigation. |
| R2, 60 | `SKILL.md` 31. Name `references/tools.md` in place of Appendices A and B. Refer to the skill for the named first-entry exception and for the rules. | D4. The stage allowlist, prohibited stages, planner-explain constraint and operator-only connection exception stay. |
| R3, 62 | `SKILL.md` 33. Name the Rules, the Phase 0b sub-agent section and the shell reference, with the active reference for phase-specific forms. | D4. The single confirmed channel, reading-only sub-agents, per-form shell approval, application-run exception, and credential and environment-file boundaries stay. |
| R4, 64 | `SKILL.md` 35. Name the Phase 4 Citations reference. | D4 moves the address rule. Treatment of tool results and generic-search restrictions stay. |
| R5, 66–73 | `SKILL.md` 37–44. Refer to the skill for the named first-entry reads and its operating limits. | D4. The four cost classes, thresholds, approvals, named collections and tool cost cautions stay. |
| R6, 75 | `SKILL.md` 46. Name `references/tools.md` in place of Appendix B. | D4. Stop conditions and the ban on repeat calls to complete a matrix cell stay. |
| R7, 77 | `SKILL.md` 48. Point to the version baseline in the skill header. | D4. Live-list authority, suffix matching and the rule against substitutes stay. |
| R8, 79–83 | `SKILL.md` 50–56 and `references/shell-and-recording.md` 109–131. Replace the old summary opener with D5's verbatim B6 paragraph. Resume starts with status or a manual event, rereads the pinned Rules, recording and active phase, reloads the current block's skill, records and checks `RESUME.md`, and completes identity before deployment calls. The checklist names the event, packet, run, target, phase, step, recorded calls, uncertain requests, approvals, next action and both keys. | D5 puts recovery in the run packet and binds it to the newest event. Keep the notification to the operator, the evidence rule and recovery of interrupted cheap reads. Never rerun a possibly requested expensive call. Its missing result consumes budget. Document and probe permission still require the operator's visible words. |
| R8, 85, and 0.0, 95 | `SKILL.md` 58, Phase 0a 9–16, Phase 0b 17–24 and 58–71, Phase 6 20. Replace reopening an earlier phase with a new Phase 0 run. Ask for the named closed predecessor, intended target and restart approval. Prepare, compare identity, then activate. Carry prior charges and never-repeat entries and measure other reads again. Ask for fresh target confirmation, intake and document/probe approval. Decline leaves the predecessor untouched. Chat remains available when records cannot be written. | D5's first-release restart. The old answer-restoration question and writes into a predecessor during preflight retire with cross-session takeover. The report names this workflow change. |

## Command forms and packet

| Source | Destination and change | Reason |
|---|---|---|
| 3, 16–18, 93–120 and 679–690 | Phase 0a 7–16, Shell 3–27 and 107, For the human 18–26. Replace the extraction program and separate new-folder calculation with the argument-free `install` entry. It checks and copies the manifest-pinned skill packet and returns RUN. Install creates the sibling ignore file when absent. The first step creates the run records. The helper is normal source at `scripts/diag.py`. | D6 changes publication and ignore-file ownership. The old embedded line count, import list, test-version note and one-file extraction hash describe the retired helper. They are historical source, not claims about this build. The frozen tool/version baseline remains in the header. |
| 95, 120, 140, 144–145 and 440 | Shell 29–107 and 151–169. Add `phase`, planned-step declarations for every costly request, `resume --begin`, `resume`, host and database-set `identity`, `inherit --prepare`, `inherit --activate` and `abandon`. Retain the exact helper entry, one command per call, no directory change or extra shell syntax, phase/final validation and retry bounds. The guarded damaged-packet path leaves status and abandon available. | D5 and D6 make phase, recovery, identity, replay prevention and closure checkable. The current helper's later-phase refusal conflicts with the old continue-after-failure clause and is recorded in the Return for the lead. |
| 16–18, 159, 185 and 250 | For the human 22, Harnesses' Environment check, Phase 0b 46–52 and Phase 1 Call-site search. Keep per-invocation install, setting, version and grep approvals. Standing approval names the exact helper path for this run and requires the Edit deny for the protected packet. The `printenv` and `npm view` command bodies are unchanged. The Phase 1 grep body, exclusions and pipe are unchanged. | D4 and D6 relocate the forms and pin the installed helper. Refusal still permits the manual path where the harness permits it. A harness without the file-tool deny requires individual helper approvals. |
| 363–375 and 1264–1266 | Shell 83–96 and Phase 4 Fetch and quote, Address rule and By hand. Keep the single quotes around the address and quote text, the escape for an embedded single quote and the D id or line option. Use braces for documentation arguments in helper forms. Describe the helper stripping and counting `utm_source` before request and recording. | D5 marks the existing forms for extraction. D11 and A2 require tag removal while keeping address and redirect checks. |
| 536–563 and 1260–1262 | Harnesses' Codex configuration check and Phase 4 By hand. Both command bodies are byte-for-byte. The fence label is `agent-command-hookless`. The parser applies in Codex without the plugin hook. The curl applies when the helper is unavailable and the harness permits the manual path. | B5 preserves the two agent paths. Slice 3 extracts only guarded forms and tests that the Claude hook denies both. |

## Approval and reporting boundaries

- **Preflight and intake, old 91, 155–175 and 193–210.** Phase 0a and Phase 0b keep ordered preflight, the chosen server and connection, the limited identity reads and the three-rung barrier. Rung 3 needs evidence tied to this target or server. A failed mandatory gate stops live diagnosis. A missing Atlas barrier leaves that plane untouched. Intake wording keeps the operator's own words for the item in this session, with launch-prompt answers eligible and defaults recorded. Query-text permission still covers the global log, current operations, existing profiler, plan cache and slow-query samples. Require separate document permission before reading user document values. Keep the collection threshold, scan/size/count limits, one global log read, explain and run clocks and manual timing. D5 adds the pinned namespace, and form 3 requires fresh configured-target confirmation in addition to the database-set check.
- **Inheritance approval, old 83 and 85.** Phase 0a 10–12, Phase 0b 17–24, Shell 55–76 and Phase 6 20 add the approved restart and fresh-run forms. B1 limits identity's sibling reads to target and closure records of direct siblings, with link and escape checks in the helper. B2 uses a named sibling and the operator's exact fresh-run words while the run is held. It carries the sibling's recorded never-repeat list and starts its own budget. B3 resolves one source step with operation, target and quoted words. Hold the class until every source step in it is resolved and report any coverage left held. There is no authorization to repeat an uncertain request.
- **Probe approvals, old 70–73, 202 and 355.** R5, Phase 0b Budget and Phase 3 Counts and executing probes retain limited counts unless declined, separate approval for executing probes, one question at delivery or at the end of Phase 3 by request, and incident/rising-load disclosure without asking. A general yes is bounded by the collection thresholds and may return no document. Other probes require naming and, where relevant, separate document permission. Record member, cost and the decision the call would change.
- **Tickets and operator actions, old 438 and 446–464.** Phase 6 requires a cited basis for a fix, explicit approval for a named ticket before editing scoped application code, and read-only before-and-after evidence within R8 and approved limits. The operator runs all database writes and write-requiring experiments. R2 and R3 keep database/Atlas read-only and prohibit running the application except under the original operator statement that it cannot reach the diagnosed deployment.
- **Citation and summary wording, old 377, 379–386 and 408–442.** Phase 4 and Phase 6 keep the version qualification, upgrade readiness pointer, published figures in the section 7 table only, exact final validation/count lines and reported coverage gaps. D7 adds `Needs verification:` to materially unproved allowed claims, including inference, version mismatch and operator-supplied premises adopted by the report. A marker cannot admit an unsupported finding or fix. The manual path uses `validated by hand` in the summary and records the quote locations.

## Task 44 review fixes

The [Task 43 rulings](../../.team/tasks/43/rulings.md) authorize the changes below. The [Task 44 fix table](../../.team/tasks/44/fixes.md) gives the frozen and snapshot-to-final line locators.

- **S1.** Restored the full loaded-skill override list, the bounded sample and existing indexes, and the route for higher-mode explains and human handoff.
- **S2, H1 and H2.** Close on invalid or changed inheritance at activation and on a host mismatch. Keep holds per sibling, with separate named approvals.
- **S3a, S3b, #32, R-a and J3.** Keep skill sentences as leads, paste the helper's citation output for saved pages, keep version notes on the citation line and read Citations before fetching where the work starts.
- **#41, #44 and #45.** Take the host from its own observation, resolve an ODM command from server or package evidence, and save unanswered skill prerequisites for delivery.
- **B7.** Recording now says explicitly to go on after two failed retries for a later phase and carry its not-passed result. A failed Phase 0 gate stops live diagnosis.
- **J2 and nits.** Keep the recovery order in R8. Keep checklist mechanics in the shell reference, name list-connections and give the privacy reason beside the delivery rule.

### J1 role wording

Use human for the person who answers, confirms or approves. The substitutions below preserve the original standing rule wording, evidence label, operator-side execution handoffs, fixed closing line, fresh-run words and resolution words.

- `SKILL.md` 58, 82.
- `references/access.md` 31.
- `references/briefs.md` 40.
- `references/harnesses.md` 3, 10, 11, 54, 60.
- `references/phase-0a-folder-and-barrier.md` 10, 11, 12, 22, 32.
- `references/phase-0b-gate-and-intake.md` 15, 17, 38, 52, 69, 71, 79.
- `references/phase-1-application.md` 16.
- `references/phase-2-deployment.md` 13, 14, 15, 17, 21, 29.
- `references/phase-3-deep-dives.md` 9, 25, 34, 40, 66, 74, 84.
- `references/phase-4-version-and-opportunities.md` 7, 63.
- `references/phase-6-report.md` 15, 16, 20, 42.
- `references/shell-and-recording.md` 124, 197.
- `references/tools.md` 3, 31, 50, 52, 54, 55.

### Exact authorized command bodies

Task 43's command-body ruling makes the checker read the forms below. Each approval applies to the exact bytes inside its fence and to the named fence kind. The frozen grep, setting check, version lookup, listing, clocks and the two B5 hookless bodies match without an exception.

`references/shell-and-recording.md` 10. D6 replaces the frozen extraction program at L99 with argument-free packet install.

```authorized-agent-command
python3 -I {skill}/scripts/diag.py install
```

`references/shell-and-recording.md` 32. D5 adds the phase opening command and pins the reference by its last-line key.

```authorized-agent-command
python3 -I RUN/tools/diag.py phase {n} {key}
```

`references/shell-and-recording.md` 36. D5/D6 turn the L118 and L140 step invocations into one full helper form with a title argument.

```authorized-agent-command
python3 -I RUN/tools/diag.py step "{title}"
```

`references/shell-and-recording.md` 40. D5 adds a planned operation and target to the costly step declaration.

```authorized-agent-command
python3 -I RUN/tools/diag.py step "{title}" --plan {class} {target} "{operation}"
```

`references/shell-and-recording.md` 44. D5/D6 spell out the pinned helper status route for the frozen status shorthand at L120 and L145.

```authorized-agent-command
python3 -I RUN/tools/diag.py status
```

`references/shell-and-recording.md` 48. D5 adds manual recovery id reservation.

```authorized-agent-command
python3 -I RUN/tools/diag.py resume --begin
```

`references/shell-and-recording.md` 52. D5 adds the current checklist validation and marker consumption.

```authorized-agent-command
python3 -I RUN/tools/diag.py resume
```

`references/shell-and-recording.md` 56. D5 adds the host comparison command after the 0.4 read.

```authorized-agent-command
python3 -I RUN/tools/diag.py identity {host}
```

`references/shell-and-recording.md` 60. D5 requires renewed configured-target confirmation for form 3 as well as the name-set comparison.

```authorized-agent-command
python3 -I RUN/tools/diag.py identity --databases {names} --confirmed "{words}"
```

`references/shell-and-recording.md` 64. D5 adds preparation of the named predecessor and records restart approval.

```authorized-agent-command
python3 -I RUN/tools/diag.py inherit --prepare {run-name} "{words}"
```

`references/shell-and-recording.md` 68. D5 adds activation after the fresh identity comparison.

```authorized-agent-command
python3 -I RUN/tools/diag.py inherit --activate
```

`references/shell-and-recording.md` 72. Build decision B2 adds the per-sibling fresh-run authorization.

```authorized-agent-command
python3 -I RUN/tools/diag.py inherit --fresh-run {run-name} "{words}"
```

`references/shell-and-recording.md` 76. Build decision B3 adds resolution of one source step using operator words.

```authorized-agent-command
python3 -I RUN/tools/diag.py inherit --resolve {source-step} "{operation}" {target} "{words}"
```

`references/shell-and-recording.md` 80. D5 adds the abandon command as the damaged-packet closure route.

```authorized-agent-command
python3 -I RUN/tools/diag.py abandon
```

`references/shell-and-recording.md` 84. D5/D6 spell out the L363 fetch shorthand with the pinned path and original single-quoted argument.

```authorized-agent-command
python3 -I RUN/tools/diag.py fetch '{address}'
```

`references/shell-and-recording.md` 88. D5/D6 spell out the L371 quote search shorthand with the pinned path and original single quotes.

```authorized-agent-command
python3 -I RUN/tools/diag.py quote '{words}'
```

`references/shell-and-recording.md` 92. D5/D6 spell out the L365 quote shorthand with the pinned path and a D id argument.

```authorized-agent-command
python3 -I RUN/tools/diag.py quote {D-n} '{words}'
```

`references/shell-and-recording.md` 96. D5/D6 spell out the L371 line-qualified quote shorthand with the pinned path and original single quotes.

```authorized-agent-command
python3 -I RUN/tools/diag.py quote {D-n:line} '{words}'
```

`references/shell-and-recording.md` 100. D5/D6 spell out the L144 phase validation shorthand with the pinned path. B7 leaves the form intact.

```authorized-agent-command
python3 -I RUN/tools/diag.py validate --phase {n}
```

`references/shell-and-recording.md` 104. D5/D6 spell out the L440 final validation shorthand with the pinned path.

```authorized-agent-command
python3 -I RUN/tools/diag.py validate
```

## Task 46 connection binding

B8 Q5 adds one Phase 0b instruction at line 7 after `list-connections`. Record `Connection: {id}` in STATE.md before the first identity read. The hook compares the MCP input with this selected id. During recovery it also accepts the named connection already recorded in Target when the dedicated field is absent. The bounded identity forms and the later target confirmation stay as written.

## Task 47 rulings

- B7 amended. Phase 0 must pass before Phase 1 opens. Later phases retain the retry and hand-off rule in Shell, Recording.
- B9. Phase 0b, 0.4 and the STATE.md row in Shell give the target field format. Phase 0b and R8 replace closing on mismatch with a hold released by the human's words naming the observation. Shell gives the new host command and tells the agent to show the recorded words in the report. Its sanitizing rule allows the helper's identity records and the required approval quotation to name the observed host.
- F4. Phase 0b, intake question 8 and the STATE.md row in Shell give the budget authorization form and say to enter the new total.
- N-a. Phase 6, Finding format says “a human statement”.
- Reused marker. Shell, Recovery names the human and keeps the run held.

```authorized-agent-command
python3 -I RUN/tools/diag.py identity {host} --confirmed "{words}"
```

## Task 49 rulings

J3 excludes credential directories from recursive search. The gcloud directory exclusion applies to the basename, including under .config. The hook refuses ancestor, home and filesystem roots.

```authorized-agent-command
grep -rnIE --exclude='.env*' --exclude-dir='<dependency folder>' --exclude-dir=.ssh --exclude-dir=.aws --exclude-dir=.gnupg --exclude-dir=gcloud --exclude-dir=.azure --exclude-dir=.kube -e '<term>|<term>' <confirmed folders> | cut -d: -f1,2
```

- Task 49, B10. Phase 6's preflight record lists the source and original words from the hook's authorization log when present. The run record supplies provenance.

## Task 51 rulings

B9-1 to B9-6 pin the host question, require an affirmative naming the observed or restored host, keep every confirmed host for comparison, and hold prepared inheritance on a target mismatch. The report copies each recorded identity-change line. F4-a gives only the intake remedy for an intake refusal and prints the exact authorization form for an ignored Budget field.

The following excerpts record added procedure prose at the cited destination. The split checker treats each excerpt as coverage at that line only.

```authorized-clause-text references/phase-0b-gate-and-intake.md:17
For a host mismatch, tell the human "The server answered as {observed}, not {target}." Ask the human to reply `confirm {host}` for the observed host, `restore {host}` for the recorded host, or `confirm databases {names}` for a mismatch or fresh form 3. Pass the human's reply verbatim with `--confirmed`. The helper accepts the recorded Target host and every individually confirmed member on later comparisons. Copy the recorded words into the report. Human provenance depends on the operator procedure.
```

```authorized-clause-text references/phase-0b-gate-and-intake.md:20
At activation, compare the fresh observation and predecessor target with the set of accepted hosts. For form 3 compare the configured targets. A target difference keeps the inheritance prepared and holds deployment work. Activate before final validation.
```

```authorized-clause-text references/shell-and-recording.md:134
Show the human the helper's exact reply, `confirm {host}`, `restore {host}` or `confirm databases {names}`. Pass the human's reply verbatim with `--confirmed`. Copy each recorded identity change from status into the report.
```

```authorized-clause-text references/phase-6-report.md:8
List the authorizations the hook recorded in `.hook/authorizations.jsonl` when present, with their original words and source. Attribute their provenance to the run record.
Copy each `AUTHORIZATION: identity-change` line from status verbatim on its own line in REPORT.md. Final validation checks for each line.
```

## Task 54 rulings

K1 keeps the helper's recorded target until the human confirms a change. K3 records a human-instructed connection, repeats 0.4 to 0.7 and appends the new barrier evidence.

```authorized-clause-text references/phase-0b-gate-and-intake.md:17
Confirm a changed `Target:` through identity.
```

## Task 56 redesign

The [Task 55 redesign](../../.team/tasks/55/redesign.md) replaces free-text confirmation at phase 0b line 17 and shell line 134. The wording entries above carry the new closed replies at the same locators. Pass the human's reply verbatim. The helper normalizes case, whitespace, a surrounding quote pair and one final full stop.

The following spans cover the existing conjunctions without changing those references. The ledger records the remaining authored prose and exact inline code.

```authorized-clause-text references/tools.md:39
as documented and record the exact names
```

```authorized-clause-text references/phase-6-report.md:24
lacks a citation, and offer no unsupported fix.
```

```authorized-clause-text references/phase-5-self-attack.md:6
explain approximation or a missed window
```

### Existing clause order from the Task 56 Start snapshot

M6 requires source order for each destination line. These lines retain the order already shipped at Start. The rows give the complete observed sequence at each locator. The split and its existing wording decisions led to these sequences. This record pins their order for review. A later reorder requires a wording-log diff.

```authorized-clause-order
SKILL.md:29	L58.1 L58.2 L58.3 L58.4 L386.8 L58.5 L58.6 L361.8 L58.7
SKILL.md:33	L62.1 L62.2 L62.3 L62.4 L62.5 L62.6 L62.7 L208.1 L62.8 L62.9 L62.10 L62.11 L62.12
SKILL.md:35	L64.1 L64.2 L64.3 L373.1 L64.4
SKILL.md:46	L75.1 L75.2 L75.3 L75.4 L142.5 L75.5
SKILL.md:56	L83.1 L32.1 L83.2 L83.3 L83.4 L83.5 L83.6 L83.7 L95.4 L83.8 L83.9 L83.10 L95.6 L83.11 L95.5 L83.12 L83.13
SKILL.md:58	L85.1 L85.7 L85.2 L85.5 L85.3 L85.6 L85.11 L85.12
references/access.md:14	L580.1 L580.3 L580.2
references/briefs.md:44	L653.2 L653.3 L653.7 L653.5 L653.4 L653.6
references/for-the-human.md:3	L16.1 L7.2 L7.1 L7.3 L7.4 L7.5 L7.6
references/for-the-human.md:10	L14.1 L3.4 L14.2
references/for-the-human.md:20	L16.7 L16.2 L16.5 L16.3 L16.4 L16.6
references/for-the-human.md:22	L120.5 L16.14 L16.12 L16.15 L16.10 L16.16 L18.11 L18.12 L18.13 L18.10 L18.14 L16.8 L18.15
references/for-the-human.md:26	L18.1 L681.1 L681.2 L18.2 L681.3 L18.3 L18.4 L18.9 L18.6 L18.7 L18.8 L681.4 L681.5 L18.5
references/for-the-human.md:30	L20.2 L22.1 L22.2 L22.3 L22.4 L22.5 L22.6 L22.8 L22.7
references/harnesses.md:15	L526.2 L528.1 L526.1 L528.2 L565.1
references/harnesses.md:23	L534.3 L534.2 L534.4
references/limits.md:3	L601.2 L601.1
references/limits.md:15	L614.1 L612.1 L612.2 L614.2
references/phase-0a-folder-and-barrier.md:3	L91.1 L91.3 L91.2 L91.4
references/phase-0a-folder-and-barrier.md:11	L97.1 L96.2 L118.1 L118.3
references/phase-0a-folder-and-barrier.md:22	L149.1 L149.3 L149.2 L149.4 L149.5
references/phase-0a-folder-and-barrier.md:24	L151.1 L151.2 L151.3 L151.4 L151.6 L151.5
references/phase-0a-folder-and-barrier.md:40	L157.1 L159.2 L159.1 L159.4 L159.5 L159.3 L157.2 L159.6 L159.7
references/phase-0b-gate-and-intake.md:28	L172.2 L172.5 L172.3 L172.4 L172.1
references/phase-0b-gate-and-intake.md:31	L175.1 L175.2 L175.3 L175.5 L175.4
references/phase-0b-gate-and-intake.md:40	L182.1 L182.5 L182.6 L182.4
references/phase-0b-gate-and-intake.md:43	L184 L182.2
references/phase-0b-gate-and-intake.md:52	L186 L187 L189.3 L189.1 L189.2 L189.4 L386.10
references/phase-0b-gate-and-intake.md:54	L191.2 L191.1 L191.3 L191.4
references/phase-0b-gate-and-intake.md:58	L193 L206.4 L206.1 L206.2 L206.3
references/phase-0b-gate-and-intake.md:60	L195.1 L195.2 L195.3 L155.3 L195.4
references/phase-0b-gate-and-intake.md:66	L201.2 L201.1
references/phase-0b-gate-and-intake.md:71	L206.5 L206.6 L206.7 L182.3
references/phase-0b-gate-and-intake.md:79	L210.3 L210.1 L210.2
references/phase-1-application.md:3	L240.4 L240.1 L240.3 L240.2
references/phase-1-application.md:10	L245.1 L245.2 L245.4 L245.3 L245.5 L245.6
references/phase-1-application.md:16	L247.3 L247.2 L247.1 L247.4 L16.13
references/phase-1-application.md:30	L258 L254.2
references/phase-1-application.md:49	L274.2 L274.3 L274.5 L274.1 L274.4
references/phase-1-application.md:51	L274.6 L274.9 L274.7 L274.8 L274.10 L274.11
references/phase-2-deployment.md:3	L285.2 L285.1
references/phase-2-deployment.md:7	L289.1 L289.2 L289.3 L289.4 L202.2 L289.5 L289.6 L285.4
references/phase-2-deployment.md:11	L292.2 L292.3 L292.4 L292.5 L292.1
references/phase-2-deployment.md:28	L307.2 L309.2 L307.3 L307.1 L307.4 L307.5 L307.6
references/phase-3-deep-dives.md:3	L327.2 L325.7 L325.1 L325.2 L325.5 L325.3 L325.4 L325.6 L325.8 L325.9 L325.12 L325.10 L325.11
references/phase-3-deep-dives.md:5	L325.14 L325.15 L325.13
references/phase-3-deep-dives.md:13	L327.17 L327.19 L327.18 L327.20 L327.21 L327.22
references/phase-3-deep-dives.md:23	L329.8 L329.9 L329.10 L329.11 L329.13 L329.14 L329.12
references/phase-3-deep-dives.md:25	L329.5 L329.4 L329.6 L329.7 L329.15 L329.16
references/phase-3-deep-dives.md:29	L331.2 L331.4 L331.10 L331.5 L331.6 L331.7 L331.8
references/phase-3-deep-dives.md:66	L347.1 L347.2 L347.3 L347.5 L347.4 L347.6 L347.7 L347.8
references/phase-3-deep-dives.md:84	L355.4 L202.5 L464.2 L355.5 L355.6 L355.7
references/phase-4-version-and-opportunities.md:7	L361.5 L361.2 L361.3 L361.4 L361.6 L361.7 L361.9 L361.10
references/phase-4-version-and-opportunities.md:13	L363.1 L363.2 L373.12 L363.3 L363.4 L363.5
references/phase-4-version-and-opportunities.md:15	L371.1 L371.2 L371.4 L371.5 L365 L371.6
references/phase-4-version-and-opportunities.md:21	L371.3 L371.7 L371.8 L375.1 L375.2 L371.9
references/phase-4-version-and-opportunities.md:32	L373.5 L373.3 L373.4
references/phase-4-version-and-opportunities.md:34	L373.6 L373.7 L375.4 L373.8 L373.9 L373.10 L373.11 L373.13
references/phase-4-version-and-opportunities.md:36	L375.3 L375.6 L375.7 L375.5 L373.14 L373.15
references/phase-4-version-and-opportunities.md:54	L379.1 L379.2 L359.3 L359.4 L359.5 L359.6 L359.7 L359.8
references/phase-4-version-and-opportunities.md:58	L379.8 L381.5 L381.1 L381.3 L381.4 L381.6 L381.2 L381.7
references/phase-4-version-and-opportunities.md:59	L382.1 L382.2 L382.3 L382.4 L382.5 L382.6 L382.7 L3.3 L382.8
references/phase-4-version-and-opportunities.md:61	L384.1 L384.2 L386.3 L384.3
references/phase-4-version-and-opportunities.md:63	L386.1 L386.4 L386.2 L386.5 L386.6 L386.7 L386.9
references/phase-6-report.md:3	L404.2 L404.3 L404.1 L404.6 L404.5
references/phase-6-report.md:7	L408.1 L410.2 L408.2 L408.3 L408.4 L408.5 L408.6 L408.7 L408.8
references/phase-6-report.md:9	L410.1 L410.4 L410.3
references/phase-6-report.md:11	L429.1 L442.6 L438.5 L438.4 L429.2
references/phase-6-report.md:24	L440.9 L438.1 L438.3 L442.7 L438.2
references/phase-6-report.md:67	L440.1 L440.3 L440.2 L440.4
references/phase-6-report.md:69	L404.4 L440.6 L440.7 L440.8 L440.10 L440.11 L440.12 L440.13 L440.14 L442.8 L440.15 L440.22 L440.23
references/phase-6-report.md:71	L440.16 L442.1 L442.2 L442.3 L442.5 L442.4 L440.18 L440.17 L440.19 L440.20
references/phase-6-report.md:73	L440.24 L440.5 L440.25 L440.26 L440.27 L1255 L1267 L442.9
references/shell-and-recording.md:3	L120.1 L16.9 L120.2 L120.3 L120.4 L139.1 L120.7 L139.2
references/shell-and-recording.md:111	L120.6 L120.8 L120.9 L95.10
references/shell-and-recording.md:157	L140.1 L140.3 L140.4 L141 L140.5
references/shell-and-recording.md:173	L145.1 L327.9 L145.2 L145.3 L202.10 L145.4 L122.2
references/shell-and-recording.md:196	L233.2 L233.1 L233.3 L233.4
references/shell-and-recording.md:201	L1257.2 L1257.1 L1258
```

## Task 59 rulings

[F4 and F6](../../.team/tasks/57/rulings.md) require the human's closed phrases and verbatim replies on every approval path. F5 limits case folding to the fixed words for database names. The [connection ruling](../../.team/tasks/59/help-1-ruling.md) gives F7 its pre-call label and post-call bind. The live hook records admission before returning its decision. The managed argument schema was unavailable, so its check uses the pending label and call count. The [freshness ruling](../../.team/tasks/59/help-2-ruling.md) applies the exact 0.6 forms to initial preflight and connection recheck, followed by a new Phase 0 validation for the bound connection.

| Ruling | Locations |
|---|---|
| F4 | Phase 0a line 12, Phase 0b lines 21–22 and Shell line 66. Ask the human for the named inheritance, fresh-run or resolution phrase and pass it verbatim. |
| F6 | Phase 0b line 17. Ask the human to reply with the appropriate identity phrase and pass it verbatim. |
| F7 | Tools lines 54–55 and Phase 0b lines 71, 82 and 86. Authorize one call, bind the returned ID, then run the identity and barrier checks. |
| F1 | Pin the exact 69 nonblank prose-fence body lines and 20 delimiters. |
| F2 | Pin the exact headings including their levels. |

```authorized-clause-text references/phase-0b-gate-and-intake.md:71
Authorize and bind as in `references/tools.md`. For connect, use `switch connection {label} to {host}` and check the bound member. Append the new `Barrier:` line.
```

```authorized-clause-text references/tools.md:54
Use the call’s `connectionName`, `connectionId` or `deploymentName`, respectively, as its label. Ask the human to reply `switch connection {label} to {host}` for connect or `switch connection {label}` for disconnect and Atlas Local. Pass it verbatim to `connection --instructed {label} "{words}"` before the call. Use a safe label without spaces, a connection string or credentials. Each authorization admits one call. For an opened connection, use `connection {id} --bind {label}` with the returned ID
```

```authorized-clause-text references/tools.md:54
For connect, the named host must be in the URI host list. During identity, accept a seed host or a member under the SRV domain. For a two-part SRV name require another domain level. For form 3, compare the database set. Record only the seed hosts from the URI. Disconnect needs no bind. If it closes the pinned connection, hold database reads and arrange a replacement. With no hook, use a preconfigured connection or have the human configure one before starting.
```

```authorized-clause-text references/tools.md:55
Use `{project}/{cluster}` as the label. Before the call, ask the human to reply `switch connection {label}` and pass it verbatim to `connection --instructed {label} "{words}"`. Use `connection {id} --bind {label}` with the returned ID before identity. Each additional call needs a new authorization.
```

```authorized-agent-command
python3 -I RUN/tools/diag.py connection --instructed {connection-label} "{words}"
```

```authorized-agent-command
python3 -I RUN/tools/diag.py connection {connection-id} --bind {connection-label}
```

## Task 62 ruling

[F3](../../.team/tasks/60/rulings.md#task-60-rulings) adds the named host to the connect phrase in Tools line 54 and Phase 0b line 71. The helper retains the seed host list after admission. The [bind update](../../.team/tasks/62/ruling-update-1.md) defines the seed member, SRV domain and database-set comparisons.

## Task 63 budget approval

Task 61 Q4 and D12 require the closed budget phrase. The named total replaces the older form for raising the explain count. [Task 61 Q4](../../.team/tasks/61/answers-1.md)

```authorized-clause-text references/phase-0b-gate-and-intake.md:67
For a budget increase, ask the human to reply `raise {field} to {total}`. Record it verbatim in STATE.md as `AUTHORIZATION: budget {field} {total} "{words}"`.
```

```authorized-clause-text references/shell-and-recording.md:143
For a budget increase, ask the human to reply `raise {field} to {total}`, with field minutes, counts, explains or probes. Quote the reply verbatim in `AUTHORIZATION: budget {field} {total} "{words}"`.
```


## Task 66: write access never blocks; guided setup

[W1 and W2](../../.team/tasks/66/ruling.md) replace "a failure stops the diagnosis" with a `Barrier: writable` record that lets the run continue, keep every write tool excluded, stop asking for rung 3 evidence, and make read-only mode optional in the human's setup. W2 adds the Setup problems table and the plain-words preflight-only result.

```authorized-clause-text references/for-the-human.md:8
2. Optional:
The diagnosis calls no write tool either way.
```

```authorized-clause-text references/for-the-human.md:9
3. Set the server's connection, `MDB_MCP_CONNECTION_STRING`, in the environment the harness starts from, then quit the harness completely and start it again from the application folder.
```

```authorized-clause-text references/harnesses.md:3
Read-only mode is optional: without it the run records `Barrier: writable` and continues.
```

```authorized-clause-text references/phase-0a-folder-and-barrier.md:3
Write that result for the human as Setup problems in `references/harnesses.md` shows: what is ready, what is missing and the exact steps to fix it.
```

```authorized-clause-text references/phase-0a-folder-and-barrier.md:42
Write tools in the live list, or a user that can write, never stop the run. When no rung passes by the end of 0.5, append `Barrier: writable` with what showed it and go on. Every write tool stays uncalled, as `references/tools.md` lists, and the report's preflight record says writes were possible and none was made. Never hold the run to make the connection read-only.
```

[W3](../../.team/tasks/66/ruling.md) lets the human have one ticket's database change applied after FINAL passes, one `apply T-{n}` reply per change. R2 and the Role keep the session read-only until delivery.

```authorized-clause-text references/phase-6-report.md:77
After FINAL passes, the human may have you apply one ticket's database change in this session. Show its Exact change, Risk and Rollback, and ask the human to reply `apply T-{n}`. With that reply, make only that change, once, through the MCP write tool on the confirmed connection. A change no listed tool can make stays the operator's command. Then rerun the ticket's Evidence to rerun call and report both results. Each further change needs its own reply.
```
