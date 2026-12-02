# Antigravity adaptation

The shared editable source is https://github.com/lopatuxin/anton-toolkit, under `plugins/`. Antigravity packages under `antigravity/plugins/` are generated; do not edit them or installed copies. Personal rules and memory remain in Obsidian.

## Paths and tools

`PLUGIN_ROOT` means the installed plugin directory containing this document (`$env:USERPROFILE\.gemini\config\plugins\<plugin>`), and `SKILL_DIR` means the directory containing the active `SKILL.md`. Resolve these placeholders to actual absolute paths before reading files or running commands.

Tool names in shared procedures map to native Antigravity tools:
- `Read`, `Glob`, `Grep` -> `read_file` (and `run_command` with PowerShell when searching or globbing across files)
- `Edit`, `MultiEdit` -> `edit_file`
- `Write` -> `write_file`
- `Bash`, `PowerShell` -> `run_command` (Windows PowerShell; `BypassSandbox: true` only when network, local non-Docker server reachability, or paths outside the workspace require it)
- `WebSearch`, `WebFetch` -> `search_web`
- `Agent`, `Task` -> `invoke_subagent`
- `Workflow` -> `run_workflow` (or follow workflow steps directly in the main session)

Commands given to the owner to run manually must be valid Windows PowerShell. For image generation, use Antigravity's built-in `image-generator` subagent (or Codex CLI without API keys when specifically needed).

## Agents and workflows

Source agent roles are packaged as native Antigravity subagents under `agents/<role>.md` (`subagent: true`, `mainAgent: false`). Invoke them with `invoke_subagent` using their bare registered `name` (without plugin prefix, e.g. `code-reviewer`, `kotlin-dev`) and `Model: "inherit"` (or `flash` for UI checks via the built-in `browser` subagent). Claude model and effort frontmatter does not apply.

`qa-engineer` delegates UI checks to Antigravity's built-in `browser` subagent (`Model: "flash"`). On Windows, non-Docker servers started inside `run_command` sandbox are only reachable from that same command, so `devops` starts local non-Docker stands with `BypassSandbox: true` (or via host Docker/Podman).

`task-build` runs its native Python workflow (`workflows/task-build-pipeline.py`) through `run_workflow`: it keeps the `code-reviewer` context across fix rounds, runs adversarial blocker verification on `model="flash"`, and skips the extra final delta review when nothing changed after review. For other plugins that still ship Claude `.js` workflow specs, read the script for ordering and conditions without running it as a standalone Node program.

## Rules and conventions

Language convention skills (`*-conventions`) are emitted as glob-triggered plugin rules under `rules/<name>.md` so Antigravity loads them automatically when matching files are touched.

## Hooks

The `anton-toolkit` plugin ships the owner's review-gate hooks at the plugin root (`hooks.json`):
- `PostToolUse` (`edit_file|write_file|...`) runs in-process: exits immediately outside review-gate repos for non-Go files, updates the touched-files ledger inside review-gate repos, and runs `gofmt` on Go files.
- `PreToolUse` (`run_command`) blocks unreviewed `git commit` in repositories with `.claude/review-gate` or `.codex/review-gate` and passes all other commands with `{"decision":"allow"}` per Antigravity's PreToolUse contract.
- `Stop` blocks finishing a turn when code files edited in the current conversation are unreviewed, fast-exits outside review-gate repos, and caps continuation loops via `continuationActive` + `executionNum`.

Antigravity has no `SubagentStop` event, so `code-reviewer` and `mr-spec-reviewer` run `$env:USERPROFILE\.gemini\config\plugins\anton-toolkit\hooks\review-mark.ps1 -Path "<repo root>"` with `BypassSandbox: true` as their final step. Never bypass a gate or use `ANTON_SKIP_REVIEW=1` unless the owner asks.

## Editing and publishing

Edit shared behavior in `plugins/`, Antigravity-only behavior in `adapters/antigravity/`, and packaging in `scripts/`. Run `npm ci --ignore-scripts`, `npm test`, `npm run build`, and `npm run check` before publishing. Commit generated `antigravity/` alongside source edits. Update Antigravity plugins with `scripts/sync-marketplace.ps1 -Client Antigravity`.
