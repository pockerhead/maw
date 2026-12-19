---
name: maw-update
description: |
  Update the MAW installation in this project to the latest published version. Use when the user says "update MAW", "upgrade MAW", "reinstall MAW", "обнови maw", or asks for the newest pipeline prompts.
  Reruns the official installer with the same surfaces and options that are installed now. Leaves `maw/` (tasks, settings, project context) unchanged.
---

# MAW Update

You update the MAW files in the current project by rerunning the installer from the README. The installer replaces installed MAW files and manages a short block in each selected project instruction file. It leaves `maw/` alone. Work from the project root (`git rev-parse --show-toplevel`, or the current directory outside git). On Windows, run the shell commands through Git Bash.

## Step 1 — Detect what is installed

The installer only installs what its flags ask for, and it **deletes** `maw-reason` when `--with-reason` is absent. So the flags must reproduce the current install:

| present in the project | flag |
|---|---|
| `.claude/skills/maw-execute-task/SKILL.md` | `--claude` |
| `.agents/skills/maw-execute-task/SKILL.md` | `--codex` |
| `.claude/skills/maw-reason/SKILL.md` | `--with-reason` |
| `.claude/hooks/maw-reason-gate.sh` | `--with-hooks` |
| `.claude/skills/maw-selfreview/SKILL.md` | `--with-selfreview` |
| User requests no changes to project instructions | `--no-instructions` |

If neither surface is present, MAW is not installed here. Say so and stop; installing is the user's call (the README has the command).

Check `AGENTS.md` for Codex and `CLAUDE.md` for Claude Code. The installer manages the region from `<!-- MAW:BEGIN -->` to `<!-- MAW:END -->`. For an already installed surface with neither marker, preserve that choice with `--no-instructions` unless the user asks to add the guidance. If only one of two surfaces opts out, run separate `--codex` and `--claude` installs with their respective flags. Keep the optional Claude flags on the Claude invocation.

If the user asks to add or drop a surface or option during the update, change the flags accordingly and say what changes.

## Step 2 — Protect local edits

The installer overwrites installed files without asking. In a git repository, run `git status --porcelain -- .claude/skills/maw-* .claude/agents/maw-* .claude/hooks/maw-* .agents/skills/maw-*`. If any of those paths has uncommitted changes, list them and ask the user before going on: they may be deliberate local edits that the update would erase.

For each managed instruction file, compare its block to the last committed version when available. Protect local edits inside the block the same way, including in ignored or untracked files if the user has customized it. Never overwrite an ambiguous marker pair. Leave user text outside the block untouched.

If the skill paths are not tracked by git, copy the installed `maw-*` skill directories to a temporary directory first, so you can show a diff in Step 4.

## Step 3 — Run the installer

```bash
curl -fsSL https://raw.githubusercontent.com/pockerhead/maw/main/install.sh | sh -s -- <flags from Step 1>
```

Record the upstream commit for the report: `git ls-remote https://github.com/pockerhead/maw.git HEAD`. GitHub's raw CDN can lag a fresh push by a few minutes. If the user expects a commit that the installed files do not contain yet, wait and rerun rather than editing files by hand.

If the installer exits nonzero, show its last lines and stop. A failed fetch leaves the previous install in place, because the installer downloads everything before it copies. If the installer reports a conflict after copying skills, inspect the installed versions and instruction files before reporting what changed.

## Step 4 — Report

- The upstream commit and the flags you used.
- Report created, updated or skipped instruction blocks and any visibility warnings. Compare installed paths with `git diff --stat` or the Step 2 copy. Summarize changed skills and agent bodies.
- Start a new session to load changed project instructions. After a Codex update, restart Codex before the next pipeline run.

Commit the updated files only at the user's request. In a project that commits `.claude/` or `.agents/`, offer one commit: `chore: update MAW to <short-hash>`.
