# Install

```bash
curl -fsSL https://raw.githubusercontent.com/pockerhead/maw/main/install.sh | sh
```

Once the installer is running, each GitHub file download gets up to two retries for transient connection errors, including a failed TLS handshake. An invalid certificate still fails immediately. The installer downloads all files before replacing the installed skills.

With no flags the installer detects which harnesses are present (`claude`, `codex`) and installs a surface for each. Explicit targets: `sh install.sh --claude`, `--codex`, or `--all`; add `--with-reason` for the experimental deliberation surface and `--with-hooks` for its gate. On Windows run it through Git Bash (`sh install.sh`); a native `install.ps1` twin is planned but not shipped yet.

Both surfaces also ship the raw `agents/explorer.md` lookup role. The Claude surface generates `maw-explorer.md` with `Read`, `Grep`, and `Glob`; Codex can use the raw role via the runner with a verified read-only profile. The nine pipeline stages are unchanged.

Both surfaces include `maw-execute-task/scripts/runner.sh` for external CLI stages, `stage-system.py` for system instructions, `engineering_character.md` with the `<engineering_character>` block, `stage-completion.sh` for implementer/fixer report validation, `pctx-sleep.sh` for project-context consolidation, and `discover-providers.py` for optional local launcher inventory. Task stages require Python 3 and use the installed nonempty `<engineering_character>` block shipped with the skill, including when the host is Codex; the operator's global config is not read. In Git checkouts, keep the generated native stage agent files under `.claude/agents/` untracked and ignored; otherwise the installer does not copy the block into those files and native preflight refuses them. Reinstall and restart Claude Code after changing the block file before running native stages. External stages validate the installed block at run preflight and at every spawn; their system inputs are kept in private attempt directories. Completion validation still requires POSIX `sh` and `awk` in `full` and `small-fix`. From PowerShell, launch shell scripts through Git's `bin/sh.exe -lc` so its Unix utilities are on PATH.

When upgrading an existing installation, rerun the installer to deliver the helpers and prompts together. Restart Codex; Claude Code normally picks up the changes in the running session (see the `--add-dir` exception below). Or ask the agent to "update MAW": the `maw-update` skill detects which surfaces and options are installed, reruns the installer with the same flags, and reports what changed. Copying only the new SKILL.md leaves preflight unable to find the required helpers.

- **Claude Code surface**: `.claude/skills/{maw-execute-task,maw-tasks,maw-context,maw-update}/` (+ raw agent bodies) and 45 named subagents in `.claude/agents/`; `--with-reason` adds the `maw-reason` skill, 6 role bodies, and 30 more subagents.
- **Codex CLI surface**: `.agents/skills/{maw-execute-task,maw-tasks,maw-context,maw-update}/` (+ raw agent bodies) — repository-scoped skills, committable, so teammates on the other harness get a working install from git without re-running the installer. `maw-reason` is Claude-only in v1.

For Claude Code, add to your project's `CLAUDE.md`:

```markdown
# Skills
@.claude/skills/maw-execute-task/SKILL.md
@.claude/skills/maw-tasks/SKILL.md
@.claude/skills/maw-context/SKILL.md
@.claude/skills/maw-update/SKILL.md
```

**Restart Codex after installing (or reinstalling).** Codex discovers repository skills only at startup. Claude Code watches `.claude/agents/` and `.claude/skills/` and picks up changes within the running session, so no restart is needed there. The exception is a `.claude/` under a directory added with `--add-dir`: its subagents load only after a restart. If a new skill does not appear, run `/reload-skills`.

**Invocation per harness:** in Claude Code, type the slash commands (`/maw-tasks`, `/maw-execute-task`). In Codex there are no custom slash commands — ask in words ("create a task with the maw-tasks skill", "run maw-execute-task for task 3") and the repository skill is picked up. **Codex hosting on Windows** additionally requires launching the orchestrator with the sandbox disabled (nested provider CLIs cannot reach your credentials from inside the codex sandbox, and `.git` is write-protected there); — see the Hosting section of the orchestrator skill. Note that a Codex host always loads your own `~/.codex/AGENTS.md` (an interactive session has no way to suppress it) — that is accepted: the orchestrator treats its skill contract as outranking ambient instructions, and pipeline agents never inherit them.

Back to the [README](../README.md).
