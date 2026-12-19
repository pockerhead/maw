# Install

```bash
curl -fsSL https://raw.githubusercontent.com/pockerhead/maw/main/install.sh | sh
```

Once the installer is running, each GitHub file download gets up to two retries for transient connection errors, including a failed TLS handshake. An invalid certificate still fails immediately. The installer downloads all files before replacing the installed skills.

With no flags the installer detects which harnesses are present (`claude`, `codex`) and installs a surface for each. Explicit targets: `sh install.sh --claude`, `--codex`, or `--all`; add `--with-reason` for the experimental deliberation surface and `--with-hooks` for its gate. On Windows run it through Git Bash (`sh install.sh`); a native `install.ps1` twin is planned but not shipped yet.

Both surfaces also ship the raw `agents/explorer.md` lookup role. The Claude surface generates `maw-explorer.md` with `Read`, `Grep`, and `Glob`; Codex can use the raw role via the runner with a verified read-only profile. The nine pipeline stages are unchanged.

Both surfaces include `maw-execute-task/scripts/runner.sh` for external CLI stages, `stage-system.py` for system instructions, `engineering_character.md` with the `<engineering_character>` block, `stage-completion.sh` for implementer/fixer report validation, `adaptive-route.py` for opt-in routing checks, `spawn-ticket.py` for single-flight background completion, `pctx-sleep.sh` for project-context consolidation, and `discover-providers.py` for optional local launcher inventory. Task stages require Python 3 and use the installed nonempty `<engineering_character>` block shipped with the skill, including when the host is Codex; the operator's global config is not read. Reinstall and restart Claude Code after changing the block file before running native stages. External stages validate the installed block at run preflight and at every spawn; their system inputs are kept in private attempt directories. Completion validation still requires POSIX `sh` and `awk` in `full` and `small-fix`. From PowerShell, launch shell scripts through Git's `bin/sh.exe -lc` so its Unix utilities are on PATH.

When upgrading an existing installation, rerun the installer to deliver the helpers and prompts together. Start a new session after updating project instructions. Or ask the agent to "update MAW": the `maw-update` skill detects which surfaces and options are installed, reruns the installer with the same flags, and reports what changed. Copying only the new SKILL.md leaves preflight unable to find the required helpers.

- **Claude Code surface**: `.claude/skills/{maw-execute-task,maw-tasks,maw-context,maw-update}/` (+ raw agent bodies) and 45 named subagents in `.claude/agents/`; `--with-reason` adds the `maw-reason` skill, 6 role bodies, and 30 more subagents.
- **Codex CLI surface**: `.agents/skills/{maw-execute-task,maw-tasks,maw-context,maw-update}/` (+ raw agent bodies) — repository-scoped skills, committable, so teammates on the other harness get a working install from git without re-running the installer. `maw-reason` is Claude-only in v1.

## Project instructions

Run the installer at the project root. With Python 3, it creates or updates a short, visible block between `<!-- MAW:BEGIN -->` and `<!-- MAW:END -->` near the top of each selected file, after any YAML front matter. Codex uses `AGENTS.md` and Claude Code uses `CLAUDE.md`. Each block names its own lead session and skill directory, so an existing Claude import of `@AGENTS.md` can stay. Review any older manual imports of whole skills. They are preserved and can consume context at startup.

For nontrivial changes the lead reads the execution skill even without an explicit MAW request. It follows `auto_invoke_guard` and uses [host engineering](USAGE.md#host-engineering) when configured and eligible. Installation does not start a task, change `maw/settings.json` or grant approval.

To install the skills without creating or changing project instructions, pass `--no-instructions`. This applies to the current installer invocation and leaves any existing blocks in place.

```bash
sh /path/to/maw/install.sh --all --no-instructions
```

Keep your own rules outside the markers. The installer preserves surrounding UTF-8 bytes and checks both selected files before replacing skills. Ambiguous markers, links and invalid encodings stop installation. If a file changed during installation, inspect the changes before rerunning. The skills may already have been copied.

[Codex project instructions](https://learn.chatgpt.com/docs/agent-configuration/agents-md) have a default combined budget of 32 KiB. The installer warns if the root file alone exceeds that size or if an `AGENTS.override.md` exists. It leaves the override and Codex configuration untouched. If your project relied on [Claude's AGENTS.md fallback](https://code.claude.com/docs/en/memory), review the effect of introducing `CLAUDE.md` and import `@AGENTS.md` there if needed.

**Start a new session** to load the updated project instructions and skills.

**Invocation per harness:** in Claude Code, type the slash commands (`/maw-tasks`, `/maw-execute-task`). In Codex there are no custom slash commands — ask in words ("create a task with the maw-tasks skill", "run maw-execute-task for task 3") and the repository skill is picked up. **Codex hosting on Windows** additionally requires launching the orchestrator with the sandbox disabled (nested provider CLIs cannot reach your credentials from inside the codex sandbox, and `.git` is write-protected there); — see the Hosting section of the orchestrator skill. Note that a Codex host always loads your own `~/.codex/AGENTS.md` (an interactive session has no way to suppress it) — that is accepted: the orchestrator treats its skill contract as outranking ambient instructions, and pipeline agents never inherit them.

Back to the [README](../README.md).
