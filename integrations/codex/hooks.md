# Codex compaction recovery

Enable this optional reminder in a trusted project where you run `$mongodb-diagnose`. Codex delivers it to the next model request after compaction, including mid-turn compaction. The reminder uses instructed recovery. Tool calls still follow Codex’s normal permission flow. [Codex SessionStart](https://developers.openai.com/codex/hooks#sessionstart)

1. Merge this group into the project’s `.codex/hooks.json`. Preserve the project’s existing hooks and register this group once. The example uses a POSIX shell. [Codex hook locations](https://developers.openai.com/codex/hooks#where-codex-looks-for-hooks)

   ```json
   {
     "hooks": {
       "SessionStart": [
         {
           "matcher": "^compact$",
           "hooks": [
             {
               "type": "command",
               "command": "printf '%s\\n' 'If this session is continuing an open mongodb-diagnose run, identify its RUN folder. Before any deployment call, run python3 -I RUN/tools/diag.py status. Read RUN/tools/skill/SKILL.md, RUN/tools/skill/references/shell-and-recording.md, and the active phase reference from status. If no recovery is pending, run python3 -I RUN/tools/diag.py resume --begin. Follow the checklist and finish the target identity check before normal work. Ask the human to identify the run if its path is unclear.'"
             }
           ]
         }
       ]
     }
   }
   ```

2. Open `/hooks` in Codex. Review and trust this exact command. Use the same menu to disable the reminder or review it after an edit. [Codex hook trust](https://developers.openai.com/codex/hooks#review-and-trust-hooks)

Use the pinned recovery instructions after any context break. A new session follows Phase 0 and the skill’s inheritance procedure.
