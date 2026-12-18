# Usage

## Background dispatch

In an interactive session with reliable completion notifications and cancellation, MAW launches delegated work in the background by default. You can ask questions or request a stop while it runs. The next role still waits for the current result to be validated. No need to send a message to wake the orchestrator. A change to the goal is reconciled at a safe boundary, never applied on top of a live writer.

This works with or without adaptive routing. It does not detach a headless session or move the host's own thinking into another model. A host without suitable supervision stays in the foreground. Set `"background_spawns": false` to request foreground dispatch. Closing the host can interrupt work; a pending or partially processed attempt must be reconciled, not restarted on sight.

## Autonomous repair and queues

`/maw-execute-task TASK-003 --autonomous` runs one task. Before relaying a blocker, the orchestrator checks primary evidence. If it can answer within the approved scope, it records the answer or amends the plan and reruns the stage (at most two triage attempts per task). It does not override the verdict or bypass `PREMISE SUSPECT`. `full` and `small-fix` still get at most one extra fixer → QA round for proven, fixable P0/P1 blockers. A missing external prerequisite blocks without spending the repair round. When estimating cost, allow for up to three extra QA runs per task (one after the repair round and up to two via triage, excluding transport retries).

`/maw-execute-task --queue` implies `--autonomous` and proceeds through eligible pending tasks. A positional ID selects only the first task. An unmerged `SHIP` branch does not unblock work that needs its code. The queue stops for operator decisions, permissions, or budget limits, or when no eligible task remains. It reports ready branches together at the end; merge, push, deletion and spend still require their usual approvals.

At the implementation and fixer stages, MAW checks the fresh report for `Completion: COMPLETE` before committing that assignment or starting the next stage. Implementer slices are checked individually. A fixer can complete without changing code after verifying there is nothing to fix. `Completion: INCOMPLETE` preserves the unfinished work for the applicable gate or bounded retry. `PLAN_BLOCKED` still follows the separate plan-blocker flow. Completion records are not release verdicts: reviewers and QA still check the work independently.

Report delivery follows the existing dispatch automatically. A native Claude Code subagent returns the complete stage report in its terminal response; the orchestrator writes it verbatim to the usual artifact path and validates it. External CLI stages still write their reports through the existing runner contract. An incomplete or stale response cannot stand in for a fresh artifact.

## Choosing a mode

The mode table with costs is in the [README](../README.md#modes).

When you create a task, MAW analyzes the description and suggests a mode:

```
> /maw-tasks "fix 404 on the profile page"

This looks like a focused bug fix with clear scope.
Suggested mode: small-fix (Implementer → Code Review → Fixer → QA)

[full] [small-fix] [brainstorm] [deep-research]
```

You confirm or override. The mode is saved in `task.md`:

```markdown
# TASK-001: Fix 404 on the profile page

Type: bugfix
Mode: small-fix
Priority: high
Branch: bugfix/fix-profile-404
```

`Type` is the semantic category (feature, bugfix, refactor, chore). `Mode` selects the default chain. You can set mode explicitly with `/maw-tasks --mode deep-research` or change it in task.md before running `/maw-execute-task`.

## Adaptive sequential routing

Enable [adaptive_sequential](CONFIGURATION.md) in the target project. No new task or board migration is needed. The orchestrator rechecks one selected task before start and after each attempt. The saved mode stays intact. A header `Routing: fixed` pins the normal chain; with the setting enabled, intake records it for `--mode` or an explicit override. A pinned shortcut that conflicts with a required check stops rather than silently expanding or proceeding unsafely.

- A proven local, reversible code change can use the small-fix path even on a previously filed full task. Code review and QA remain separate. Only a genuinely empty review allows skipping the initial fixer. A finding in the absence table still needs a disposition, even on PASS.
- An uncertain cause needs premise verification and planning. An ordinary unchanged, independently verified plan can proceed from R1 using `PLAN_V2.md`. A new external reader, migration or other high-impact boundary requires both plan reviews **before** the change. Plan-only modes still stop at `PLAN_FINAL.md`.
- `/maw-execute-task --resume TASK-003` explicitly reattaches to one paused `in_progress/` checkout. In Codex ask to run maw-execute-task with `--resume TASK-003`. Do not combine with queue or worktree flags. Stop the old run cleanly first. MAW checks ownership, actual files and evidence, not just the branch name. For example, with accepted implementation and a clean review on the same inputs, only independent QA may remain. An unknown live writer, conflicting checkout or unresolved effect blocks reattachment. Never remove a lock merely because it looks old.

The lists below describe fixed runs. Adaptive runs add an orchestrator-only `route.jsonl` even with shared memory off. It records why stages ran, were reused or were omitted. Skips create no placeholder reports or metrics rows: a single plan review produces no `PLAN_FINAL.md`, and QA can receive `Fixer: not_required` instead of `FIX_SUMMARY.md`. The next assignment can change as new evidence arrives. There is no measured saving yet.

### Host engineering

With both [engineering settings](CONFIGURATION.md) enabled, the active session can do real work instead of spawning an author. No change to the invocation or existing task folders. The preview names the expected executor and any reason for delegation for each author stage; a pinned configuration may yield zero host assignments. The following are examples, not mandatory routes:

- **Exact copy edit:** the host verifies the consumer, changes one approved literal and checks the result. A fresh code reviewer and QA still inspect the change. A rename with unknown readers is not a copy edit.
- **Bounded defect:** independent premise check → host writes `PLAN.md` → independent plan review (second review unless the normal exemption applies) → host implements → independent code review → host handles assigned findings → fresh QA. If QA calls for an authorized repair, a fresh fixer and fresh QA take it. No self-approval.
- **Critical change:** the host records its candidate and a check privately before seeing the independent planner's solution. Compare the two against primary evidence. Both plan reviews and separate workers remain mandatory before the relevant code can ship. A later discovery of a critical boundary also prevents host writes on resume.

Before taking any author role, the host reads the installed engineering instructions, raw role and applicable [project context](PROJECT_CONTEXT.md) one page at a time. It checks all page confirmations before starting and repeats the check before editing product files. A truncated page must be read again. A new role or resume requires a fresh read. The confirmations concern delivery. They cannot establish that the model understood every rule.

The host can choose a fresh worker when the context is too large; long sliced implementations remain delegated. Before a host write, the route helper checks a snapshot of the task, accepted inputs and named product paths. On drift the host must stop and reconcile. This check is not a filesystem sandbox or proof that the author found all consumers. `route.jsonl` records who did what. `metrics.md` marks host attempts separately, with unavailable usage as `n/a`. The parent transcript is never copied into the task folder.

### When one operation cannot run

A blocked measurement does not automatically block investigation. The host can inspect evidence, and in engineer mode may run a bounded probe or restore approved conditions in an isolated disposable environment. These are not stages, product changes or acceptance evidence. The task retains its critical history. Changing a threshold, reference, measurement method or mandatory check requires the normal gates.

For example, verify the physical window size separately from the rendered viewport before starting an expensive worker. A stale CPU counter can invalidate admission without proving load during a measurement. If the check refuses, keep the refusal. Do not silently relax the check or repeat the workload. When only waiting remains, use a real readiness event or pause with the exact prerequisite; do not have a model poll.

## Commands

Create tasks:
```
/maw-tasks                                          # interactive intake
/maw-tasks "description here"                       # one-shot, mode is suggested
/maw-tasks --mode small-fix "fix 404 on profile"    # explicit mode, skips suggestion
/maw-tasks --mode deep-research "rate limiting options"
```

Flags:
- `--mode <full|small-fix|brainstorm|deep-research>` — set the MAW mode directly and skip the suggestion step. Without this flag, the skill analyzes the description and proposes a mode you can confirm or override.

Run the pipeline:
```
/maw-execute-task                 # pick the highest-priority pending task
/maw-execute-task 3               # run TASK-003 specifically (jump the queue)
/maw-execute-task TASK-003        # same, explicit form
/maw-execute-task --worktree      # force worktree mode for this run
/maw-execute-task --no-worktree   # force branch-only mode for this run
/maw-execute-task 3 --worktree    # combine: run TASK-003 in a worktree
```

Flags:
- `--worktree` — isolate the task in a git worktree (overrides saved setting for this run)
- `--no-worktree` — work on a feature branch directly, no worktree (overrides saved setting for this run)
- `--resume TASK-NNN` — [adaptive only](#adaptive-sequential-routing), continue a verified paused checkout without creating a branch

Positional arg (task number or `TASK-NNN`): skip priority selection and run a specific task. Useful for urgent work that needs to jump the queue, or retrying a blocked task. Without `--resume` the task must exist in `pending/` or `blocked/`.

Update MAW itself:
```
/maw-update                       # or just say "update MAW"
```

It reruns the installer with the surfaces and options already installed (so `maw-reason` and `maw-selfreview` stay), asks first if installed MAW files have uncommitted local edits, and reports the upstream commit and what changed. `maw/` is never touched. Restart Codex afterwards; Claude Code picks up the change in the running session.

## What gets produced

Every run leaves a full audit trail in the task folder. Artifacts depend on mode:

**full mode:**
```
maw/tasks/done/TASK-001/
├── task.md           ← original task
├── TASK_FINAL.md     ← clarified requirements
├── PREMISE_CHALLENGE.md ← isolated premise audit (holds / suspect, primary-source cited)
├── PLAN.md           ← initial plan
├── PLAN_V2.md        ← reviewed plan
├── PLAN_FINAL.md     ← final plan after two review passes
├── IMPL_SUMMARY.md   ← what was implemented
├── IMPL_REVIEW.md    ← code review findings
├── FIX_SUMMARY.md    ← what was fixed after review
├── QA_REPORT.md      ← test results
├── transcripts/      ← ignored, lossless harness-written spawn logs
├── scratch/          ← persistent scripts, probes, measurements, and text evidence
├── log.jsonl         ← append-only decisions/dead ends (pointers, not facts)
└── metrics.md        ← per-agent tokens / tool uses / duration + task total
```

`metrics.md` is written by the orchestrator (not by agents — they never see it). One row per attempt, including retries, continuations, and re-spawns, with provider/model/effort columns; delegated usage comes from the attempt's native subagent transcript or external CLI capture. `Fresh-in` includes newly cached tokens; `Cache-read` counts only cache hits. The local Python 3 helper returns JSON numbers or `null`, never message text. For example:

```sh
python3 -I .claude/skills/maw-execute-task/scripts/stage-metrics.py claude-native path/to/agent-transcript.jsonl
```

For Claude-compatible wrappers use `claude-stream` ([Claude usage and message IDs](https://code.claude.com/docs/en/agent-sdk/cost-tracking)); for a fresh `codex exec --json` capture use `codex-exec` ([events](https://github.com/openai/codex/blob/main/sdk/typescript/src/events.ts), [items](https://github.com/openai/codex/blob/main/sdk/typescript/src/items.ts)). Persisted native usage is deduplicated per response; live Claude stream output tokens come from the terminal result, not intermediate placeholders. Codex exposes action items, not a universal tool counter, and does not provide stage wall time in this stream. Use `--runner-clock` with MAW's original external capture or pass measured `--duration-ms`. Without it a native event span is approximate, not launch-to-exit time. Wrap-up appends per-provider `SUBTOTAL` rows plus a `TOTAL` row (spawn count, tool uses, duration — token counts are never summed across providers). Present in every mode.

**small-fix:** task.md + IMPL_SUMMARY.md + IMPL_REVIEW.md + FIX_SUMMARY.md + QA_REPORT.md + transcripts/ + scratch/ + log.jsonl + metrics.md

**brainstorm:** task.md + TASK_FINAL.md + PREMISE_CHALLENGE.md + PLAN.md + PLAN_V2.md + PLAN_FINAL.md + transcripts/ + scratch/ + log.jsonl + metrics.md

**deep-research:** task.md + TASK_FINAL.md (orchestrator-written copy of task.md) + PREMISE_CHALLENGE.md + PLAN.md (research report) + PLAN_V2.md + PLAN_FINAL.md + transcripts/ + scratch/ + log.jsonl + metrics.md

Transcripts are complete harness/provider captures and are never pasted into prompts; later stages receive paths and search selectively. Their `.gitignore` keeps payloads out of ordinary commits because prompts, PCTX, excerpts, and secrets may appear there. This does not protect against local disclosure, backups, or `git add -f`. Retention is unlimited in v1, so `done/` grows. Scratch persists with the task as executable coverage evidence; fixer and QA inspect it but must verify independently. `log.jsonl` accepts only `decision` and `dead_end`; entries point to evidence and are never trusted without checking refs. Premise challenge and both plan reviewers receive scratch plus append-only log access, but no transcript path and no log read. All three are absent when `shared_memory` is `false` in `maw/settings.json` (see [CONFIGURATION.md](CONFIGURATION.md)).

Plus `PCTX_PROPOSALS.md` in any task where an agent proposed a project-context change (see [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md)).

Plus `OPEN_DECISIONS.md` in any task where the orchestrator hit a judgement call that blocked nothing — a scope edge, an adjacent defect, a defensible choice between two options. Rather than stopping to ask and leaving the pipeline parked, it takes the defensible option and records the call, the alternative, and what would flip it. The whole file is surfaced at wrap-up, which is where you overrule it. Present in every mode; absent when the run had no such calls.

## Roadmap graph

`maw/ROADMAP.md` is an auto-maintained dependency view of the pending task board, derived from the `## Dependencies` section of each `task.md` (`task.md` is the source of truth — the graph is never authoritative). `/maw-tasks` regenerates it on every task create/edit; `/maw-execute-task` reconciles it against the task files before starting and drops the started task out of the pending graph. It is a short tree of hard blockers plus a list of soft orderings and unblocks — structure only, no narrative. Optional: absence is not an error, and projects that never declare dependencies never get one.

## Cost

MAW trades tokens for reliability. Token consumption depends on mode; the per-mode table is in the [README](../README.md#modes).

Each agent consumes 40–70k tokens on a medium-sized codebase. Implementer and Code Review can exceed 100k on complex tasks. At Opus pricing, multiply accordingly.

Every spawn also carries a fixed shared-memory path/access block (larger for the six full-access roles). Its real token impact is measured from per-run metrics rather than estimated here.

On long tasks most of the cost is prompt-cache reads: a stage costs about its calls times its context, and a wait longer than the cache lifetime rewrites the whole context. Three things matter most. Set `"subagentPromptCacheTtl": "1h"` in `~/.claude/settings.json`. Let the orchestrator slice a long plan into fresh implementers. Leave the full and slow test suites to QA. The orchestrator's Cost discipline section has the measured numbers.

Codex-provider stages are billed per your Codex auth mode (ChatGPT plan quota or API-key tokens) — the table above prices Claude tokens only; `metrics.md` keeps per-provider subtotals and never sums tokens across providers.

The tradeoff: if the cost of shipping a bug exceeds the cost of running the pipeline, use MAW. Modes let you pick the right level of rigor per task instead of paying for the full pipeline every time.

Back to the [README](../README.md).
