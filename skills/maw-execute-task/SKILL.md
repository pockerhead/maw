---
name: maw-execute-task
description: |
  Adversarial multi-agent development pipeline. Use when the user says "take the next task", "work through tasks", "run the pipeline", or wants to implement a task from the task board with full planning, review, implementation, and QA cycle.
  Supports flags: --worktree (force worktree mode), --no-worktree (force branch-only mode), --autonomous (bounded blocker triage and one extra QA repair round), --queue (continue through eligible pending tasks; implies --autonomous). These apply to the current run only.
  Interactive hosts use supervised background spawns where supported, one assignment at a time.
  With adaptive_sequential enabled, --resume TASK-NNN continues one verified in_progress checkout without recreating it.
  Supports positional arg: a task number or ID (e.g. `/maw-execute-task 3`, `/maw-execute-task TASK-003`) to run a specific task out of priority order instead of picking the highest-priority pending task.
  Model-invocation is guarded: if invoked by the model rather than an explicit user command, the auto-invoke guard applies (see Invocation guard) — confirmation is required before any state change unless the user disabled the guard in maw/settings.json.
---

# Adversarial Multi-Agent Development

## Settings

Pipeline settings are stored in `maw/settings.json`. The orchestrator checks this file at the start of every run. **Schema v2** (providers are first-class):

```json
{
  "worktree_mode": "always",
  "default_provider": "host",
  "spawn_timeout_min": 30,
  "allow_unverified_profile": false,
  "providers": {
    "claude": { "default_model": "sonnet",      "default_effort": "medium" },
    "codex":  { "default_model": "gpt-6.1-sol", "default_effort": "medium" }
  },
  "agents": {
    "code-reviewer": { "provider": "codex", "model": "gpt-6.1-sol", "effort": "xhigh" },
    "planner":       { "model": "opus" }
  }
}
```

Agent names everywhere are the agent file stems: `clarifier`, `premise-challenge`, `planner`, `plan-reviewer-1`, `plan-reviewer-2`, `implementer`, `code-reviewer`, `fixer`, `qa`.

- `worktree_mode`: `always` — always create a git worktree for the task (default if user picks this); `never` — work on a feature branch directly, no worktree; `ask` — ask the user each time before starting a task
- `default_provider`: `"host"` (literal, default) = the harness this orchestrator is running in; or pin to `"claude"` / `"codex"`.
- `providers.<p>.default_model` / `default_effort`: per-provider defaults, used whenever an agent resolves to provider `<p>` without an explicit model/effort of its own.
- `agents.<name>`: an **atomic partial profile** for one agent — any of `provider`, `model`, `effort`. Values set here are *explicit* (see Step 0.6 resolution). Omitted fields inherit.
- `agents.<name>.launcher` (optional, experimental): an absolute path to the operator's trusted, headless Claude-compatible launcher outside the repository. This is a per-agent transport override, not a model/provider name; it is valid only with resolved `provider: "claude"` and an explicit per-agent model. See Step 0.6.
- `worker_fallback.<name>` (optional, adaptive engineer only): a delegation-only profile for `planner`, `implementer` or `fixer`. It does not pin the author. Resolve under Step 0.6, never as a recovery after failure.
- `background_spawns` (optional boolean, default `true`): use **Background dispatch** on capable interactive hosts. `false` requests foreground operation. Independent of task mode, autonomy, routing and shared memory.
- `agents.explorer` (optional): profile for the read-only helper below, not a task stage or `task.md` override target. Defaults to `claude/haiku/low` on a Claude host or `codex/gpt-6-luna/low` on a Codex host. Resolve explicit overrides under Step 0.6 and keep this role on a cheap tier; never inherit a task-wide expensive model for it.
- `provider_discovery` (optional): `bin_dir` is an absolute directory to inventory; `launcher_globs` is a nonempty array of basename globs that replaces the default `claude-*` / `claudex*` scan. Discovery is advisory and never authorizes a launcher.
- `model_costs` (optional): model ID → `{ "input": number, "output": number, "cache_read": number }`, in USD per million tokens, operator-supplied for the effective route. Require finite nonnegative numbers for all three fields before quoting a rate. Ignore a rate if the same model ID has different pricing on the selected route. Do not fetch or silently invent missing prices.
- `planning_targets` (optional): positive integers `tool_calls` (default 60) and `context_tokens` (default 150000) for slicing and handoffs, not runtime enforcement. Invalid individual targets fall back to their defaults with a warning.
- `spawn_timeout_min`: wall-clock cap per external spawn (default 30).
- `adaptive_sequential` (optional boolean, default `false`): opt into **Adaptive sequential routing** below. This is a dispatch policy, not a fifth mode or an authorization.
- `orchestrator_role` (optional, default `"dispatcher"`): `"engineer"` with `adaptive_sequential: true` allows **Host engineering** below. It changes who can author a stage, not which evidence is required. No other values.
- `shared_memory` (optional, default `true`): `false` turns off the task-folder shared memory — `transcripts/`, `scratch/`, `log.jsonl` — for every stage of the run. It trades cross-stage evidence for fewer tokens per stage; the exact off-behavior is defined once, in the Shared memory section.
- `runner_progress` (optional, default `true`): `false` makes external spawns run with `MAW_RUNNER_PROGRESS=0`, so `scripts/runner.sh` prints only its start and exit lines instead of live event types. The capture file, exit codes, and `runner/` records are unchanged.
- `pctx_fold` (optional, default `"manual"`): `"auto"` lets wrap-up fold the finishing task's proposals and run the migration or consolidation pass without a human (contract: maw-context Step 3b; commands: Step 10 PCTX wrap-up). `"manual"` never writes the overlay; wrap-up reports only.
- `pctx_domain_max` (optional, default 200) and `pctx_total_max` (optional, default 1500): overflow limits, passed to `scripts/pctx-sleep.sh` as `MAW_PCTX_DOMAIN_MAX` / `MAW_PCTX_TOTAL_MAX`. They are starting values the owner accepted, not derived ones.
- `allow_unverified_profile`: when `true`, a model absent from the capability catalog may be passed through to its provider with a warning instead of being rejected. Default `false`.
- Machine facts (binaries present, login state) are **never** stored here — they are probed fresh each run (Step 0.65).
- `auto_invoke_guard` (optional map): `{ "maw-execute-task": true | false | "never" }`. Governs **model-chosen** invocation of this skill (a human typing the command is never guarded). `true` (default when absent) — before any state change, present the chosen task, resolved profiles, and a cost estimate, and get explicit user confirmation. `false` — unattended model invocation allowed. `"never"` — decline model invocation entirely (the pre-v2 hard-off behavior).

**Legacy schema migration (one-time).** If the file contains v1 fields (`agent_model`, `agent_model_overrides`, `agent_effort`, `agent_effort_overrides`), migrate on first read: `agent_model` → `providers.claude.default_model`; `agent_effort` → `providers.claude.default_effort`; each `agent_model_overrides[n]` → `agents.<n>.model` plus `agents.<n>.provider: "claude"`; same for effort overrides. This is a **merge, not a rewrite**: remove only the four legacy keys, preserve every other key present (known or unknown — `worktree_mode`, `spawn_timeout_min`, `auto_invoke_guard`, future fields). Tell the user what changed and continue. Migration preserves the resolved profiles: a Claude-only setup resolves to exactly the same (model, effort) per agent as before.

Model, effort, **and provider** can also be overridden **per task** in `task.md` (see Step 0.6 precedence) — `task.md` always beats `settings.json`.

If `maw/settings.json` does not exist or `worktree_mode` is missing, the orchestrator **must ask the user** before proceeding (see Step 0.5). If `providers` is missing entirely (and no legacy fields to migrate), the orchestrator **must ask the user** the model/effort question (see Step 0.6).

## Provider capability catalog (v2026-09)

This is a **catalog, not detection** — a versioned reference of known-valid (provider, model, effort) combinations. Availability on this machine is established by the Step 0.65 preflight, never by this table. Update the version stamp when editing.

| Provider | Model | Valid efforts | Notes |
|---|---|---|---|
| claude | `sonnet` | low, medium, high, xhigh, max | alias — resolves to the host's current Sonnet |
| claude | `opus` | low, medium, high, xhigh, max | alias |
| claude | `haiku` | low, medium, high | xhigh/max → reject |
| claude | `fable` | low, medium, high, xhigh, max | premium tier — one-time "confirm cost" prompt per task |
| codex | `gpt-6-astra` | low, medium, high, xhigh, max, ultra | OpenAI premium tier — one-time "confirm cost" prompt per task |
| codex | `gpt-6.1-sol` | low, medium, high, xhigh, max, ultra | codex default; needs codex CLI ≥ 0.159.1 (older CLI + ChatGPT login → HTTP 400 "not supported") |
| codex | `gpt-6-sol` | low, medium, high, xhigh, max, ultra | previous generation |
| codex | `gpt-6-luna` | low, medium, high, xhigh, max | ultra → reject |
| codex | `gpt-5.6-sol` | low, medium, high, xhigh, max, ultra | previous generation |
| codex | `gpt-5.6-terra` | low, medium, high, xhigh, max, ultra | previous generation |
| codex | `gpt-5.6-luna` | low, medium, high, xhigh, max | previous generation; ultra → reject |
| codex | `gpt-5.5` | low, medium, high, xhigh | max/ultra → reject; retires from Codex 2026-10-14 |

Astra is the premium capability choice; the codex default is `gpt-6.1-sol/medium`, the same model OpenAI's Codex catalog uses as its default. It needs codex CLI ≥ 0.159.1: on 0.156 with ChatGPT sign-in it was rejected with HTTP 400, on 0.160 it ran (both checked 2026-10-03). On an older CLI, update it or set `gpt-6-sol` explicitly. Effort lists for the codex rows come from the Codex model metadata (`~/.codex/models_cache.json`, codex 0.160, fetched 2026-10-03). Sources: [OpenAI Codex models](https://learn.chatgpt.com/docs/models) and [Astra API model](https://developers.openai.com/api/docs/models/gpt-6-astra). API reasoning efforts are low through max; `ultra` is the Codex harness delegation mode, also advertised for Astra in the Codex model catalog checked 2026-09-04. This is not a claim that the API accepts `reasoning.effort=ultra`, or that an external Astra stage has passed live acceptance.

Clamp rules (mandatory, after resolution — Step 0.6):

- A resolved (model, effort) pair not valid per this table → **stop and report** the exact pair and the agent. Never silently downgrade an effort or auto-bump a model — the cost change is the user's call.
- `ultra` is valid only when the resolved provider is codex (and the model supports it). Claude-side efforts are the five subagent-variant levels.
- A model not in this table: reject and report — unless `allow_unverified_profile: true`, in which case pass it through to the provider with an explicit warning in the run log and metrics (`(unverified)` suffix in the Model column) and no capability claims; a spawn failure on such a profile is not retried, it is reported.
- Model validity is provider-scoped: `opus` under provider=codex or `gpt-6.1-sol` under provider=claude → stop and report (see Step 0.6 explicit-wins-or-fails).

**Cross-tier dominance notes (July 2026, external benchmarks; historical, not re-measured for Astra or gen-6 Sol/Luna):**

- claude: `fable` at **low** effort outperforms `opus` at max on hard agentic coding (SWE-bench Pro ~75 vs ~69) at roughly half the per-task cost — fable-low is the cheap entry to the premium tier; no opus effort reaches fable. `sonnet` at xhigh can cost **more** than opus at comparable accuracy — sonnet's value zone is low..high; do not chase opus with sonnet-xhigh.
- codex: `gpt-5.6-sol` at medium beats `terra` at xhigh on intelligence benchmarks — terra is a latency/throughput tier, not a catch-up tier; `luna` and `sol` sit on the intelligence-per-cost Pareto frontier. `ultra` on sol is a different mechanism, not a bigger thinking budget: it coordinates parallel subagents with synthesis (~2–3× cost, small single-digit accuracy gains). **Ultra reliability caveat (observed live, Windows, codex 0.145):** ultra's multi-agent code-mode failed its internal host handshake repeatedly (`code-mode host exited during handshake` in stderr — no disk reads possible, ~500k tokens burned with no artifact) while single-agent `xhigh` completed the same stage cleanly. Prefer `xhigh` for external codex stages until ultra is verified on the target machine; treat repeated handshake errors as fatal-env (no retry on the same effort — retry at xhigh is the sanctioned operator move). Ultra spawns that do run need `2× spawn_timeout_min` (multi-agent runs long).
- codex gen-6 (vendor claims, September 2026, not measured here): `gpt-6-sol` makes about half the mistakes of `gpt-5.6-sol` at half its token price ($2/$10 vs $4/$20 per M); `gpt-6.1-sol` is claimed near Astra on agentic coding at one-fifth of Astra's price; `gpt-6-luna` is $0.10/$0.50. On these numbers the 5.6 family has no profile where it is the better buy; keep it only for reproducing older runs.
- Rule of thumb when building profiles: **raise effort within a model for cost control; switch tier for capability; never max-out a lower tier to imitate a higher one** — cross-tier catch-up via effort is Pareto-inefficient on both providers.

---

## Modes

The `Mode:` field in `task.md` controls which subset of the pipeline runs. Valid values:

| Mode | Pipeline | Stops after |
|---|---|---|
| `full` (default) | Clarifier -> Premise Challenge -> Planner -> Plan Rev x2 -> Implementer -> Code Rev -> Fixer -> QA | QA_REPORT.md |
| `small-fix` | Implementer -> Code Rev -> Fixer -> QA | QA_REPORT.md |
| `brainstorm` | Clarifier -> Premise Challenge -> Planner -> Plan Rev x2 | PLAN_FINAL.md (no code written) |
| `deep-research` | Premise Challenge -> Planner (web search emphasis) -> Plan Rev x2 | PLAN_FINAL.md (research report, no code) |

**Backward compatibility:** if the `Mode:` field is missing from `task.md`, default to `full`.

Read `Mode:` right after picking the task (Step 0) and store it as `MODE`. Later steps are gated on this value. Only Adaptive sequential routing can derive a different effective code mode; the saved mode never changes.

---

## Orchestrator instructions

You are the orchestrator. Own stage dispatch, validation, and artifact handoffs. Assign product implementation to the designated workers unless Host engineering explicitly assigns the current writing stage to you.

**Invocation guard (first, before anything).** If this run was started by the model (via the Skill tool / autonomous decision) rather than an explicit user command: read `auto_invoke_guard["maw-execute-task"]` from `maw/settings.json` (read-only — no migration yet). Absent or `true` → run **only read-only work** (task pick, in-place task read, profile resolution preview — no settings writes, no migration, no paid probes), then present the task, profiles, providers/data-transfer note, and a cost estimate, and get explicit confirmation; settings migration, preflight probes, and Step 0.8 all happen **after** the confirmation. `false` → proceed unattended, subject to: at most one auto-run per session, probes/retries count toward the run's budget, and the disclosure is logged instead of asked. `"never"` → decline the invocation and tell the user to run the command themselves. A human-typed command skips this guard entirely.

**Dispatch rule.** Only a confirmed `--host-stage` with `executor=host` uses Host engineering instead of a spawn. A decision with `pending` and `product_write: false` is solely a non-stage operation under Operation readiness. For all delegated work each agent resolves to an atomic profile `(provider, model, effort)` per Step 0.6. How you spawn depends on whether that provider is the harness you are running in:

- **Native path** (resolved provider == host harness, hosted in Claude Code, no explicit launcher): Task tool with named subagents, exactly as below. Existing profiles without a launcher are unchanged.
- **External path** (resolved provider != host harness, hosted in Codex, or an explicit launcher is set): a one-shot CLI spawn per the **External runner contract** section. Both paths use the same role assignment and inputs; the resolved dispatch path selects how the primary report is delivered.

**Native path — agents are named subagents**, generated at install into `.claude/agents/` as `maw-<stem>-<effort>.md` (9 stems × 5 effort levels). Their bodies are static role prompts — you do **not** read them. For each step you call the Task tool with:

- `subagent_type` = `maw-<stem>-<effort>`, where `<effort>` is resolved per Step 0.6 (e.g. `maw-code-reviewer-high`).
- `model` = resolved per Step 0.6.
- `prompt` = the **dynamic spawn prompt** you build for that stem (see "How to build a spawn prompt" below). This is the only thing carrying paths, artifacts, per-mode source, and the project-context overlay — the static body has none of it.

The per-step instructions below are written in native-path vocabulary (`subagent_type=...`). For external dispatch, use the same role assignment and inputs, omit the native report delivery directive, and send the prompt through the external runner. Mode gates, artifact checks, and follow-ups are unchanged.

### Background dispatch

**One assignment, nonblocking chat.** Only the orchestrator delegates. Workers and Explorer remain leaves. Join means no successor, second assignment, concurrent host engineering, commit, task move, cleanup or queue advance before the current attempt terminates and is processed. It does **not** mean blocking the interactive conversation.

At entry pin the canonical installation directory containing this loaded SKILL.md, including on an existing worktree. Resolve **all** scripts, raw bodies and native variants from that same installation and host surface, not a second copy found under the worker's cwd. Keep the installation identity and hashes of the skill, helpers and roles in private run state; recheck on return and resume. Never combine versions. On drift retain evidence and require reconciliation before another launch. Product code, task files and PCTX still use the verified work root; use the original project's settings. Validate `background_spawns` before writes or probes.

**Select the wait strategy before launch.** In an interactive session use a harness-managed background task whenever the host returns a trackable handle, reliably wakes this same session on terminal completion and can enforce the applicable deadline and cancellation boundary. This includes delegated stages, retries, continuations, Explorer and transport probes. Never assume a particular API from the provider name. Headless/one-shot sessions (`claude -p`, CI), explicit foreground or hosts lacking those guarantees must stay alive and join synchronously. If a delegation unexpectedly returns a handle, it already started: adopt that attempt, never relaunch. If adequate supervision is unavailable even in foreground, stop before launch. Host-authored work itself stays in the main session.

1. **Reserve.** Use `python -I <installed skill>/scripts/spawn-ticket.py COMMON TASK-ID status|open|claim|release [TOKEN]`. `COMMON` is the absolute Git common directory (`git rev-parse --path-format=absolute --git-common-dir`); use the normalized ID and separate arguments. Once the task ID is known, check `status` before setup, reattachment and every dispatch, even in foreground. Recheck after preflight before moving a task. Anything other than `idle` bars a new launch or takeover. For preflight probes only, reserve inside the private `RUN_TMP` instead, leaving the board and Git metadata untouched. Check the real task ticket too. Once gates pass, reserve each attempt with `open` **before** dispatch or archival, including joined attempts so they cannot race a background launch. It exclusively creates a per-task ticket and returns a fresh random token. This is separate from the adaptive ownership lock; keep both through the wait. Refusal is a stop, never permission to bypass the ticket by switching modes.
2. **Launch once.** Retain privately the token, run/task, stage, attempt or continuation generation, checkout, input and report bindings, remaining budgets, deadline, exact temp paths and completion handler. For a joined attempt request foreground, skip step 3 and use the terminal result in step 4. For background dispatch use the following. Native: use Agent/Task with `run_in_background: true` when exposed, or its automatic async equivalent. External: launch the entire normal supervised `sh "$RUNNER" ...` invocation with the host's background shell option (e.g. Bash/PowerShell `run_in_background: true`), **not** `&`, `nohup`, `Start-Process` or a detached CLI. Keep the original argument isolation, child-tree supervision and real wall deadline independent of chat activity. A background shell flag alone is not a timeout. Bind the actual returned handle privately to the ticket; never put job IDs, ticket tokens or private temp paths in the task, chat or worker input. A definite launch refusal with no child can be claimed and settled as a failed launch. If launch or liveness is uncertain, preserve the ticket and stop for reconciliation.
3. **Yield.** Once tracked, briefly name the task and running role and **end this turn**, not the session. Do not call a blocking wait, query progress in a loop, schedule wakeups, or request a user reply. Answer chat questions normally while pending, without treating messages as completion or new authority. A status request uses the last known state or a single supported read-only check. A stop request freezes advancement immediately and cancels only this owned job via the host; verify the entire tree exited. A change of scope or permissions suspends further dispatch until reconciled, never starts a competing writer. A terminal event racing another conversation turn must still be handled once.
4. **Return on the matching terminal notification.** Verify the handle, run, task, generation, checkout, ownership and terminal evidence, including actual external tree exit. Launch responses, partial files, tool timeouts, worker messages and unrelated notifications are not completion. Check the new response nonce for a native continuation that reused an ID; never attribute a duplicate old completion to it. Claim exactly once with `claim TOKEN` (atomic `pending` → `processing`); only the successful claimant may handle the result. Ignore proven stale/duplicate events; reconcile any other mismatch. Complete post-spawn steps 1–7 or the probe/Explorer contract, including failure accounting and harvest, then `release TOKEN` before any next transition or closing `RUN_TMP`. Release clears only this processing ticket, not the task lock. Do not repeat processing or release on ambiguous state, interrupted bookkeeping, lost handle or host restart; preserve the ticket and evidence for explicit recovery. A ticket is neither proof of process death nor a verdict. Never clear it by age.
5. Recheck intervening user decisions, relevant input changes, budgets and gates. A cancelled or superseded result cannot advance the old route. Otherwise take the next authorized transition in the notification turn, yielding again when the next background job starts. `--resume` is for a verified paused checkout, never for a live or unclaimed assignment.

### Shared memory (transcripts, scratch, log)

Every task carries three orchestrator-owned shared-memory primitives. This section is their single normative definition:

```text
{WORK_ROOT}/{TASK_DIR}/transcripts/
{WORK_ROOT}/{TASK_DIR}/transcripts/.gitignore
{WORK_ROOT}/{TASK_DIR}/scratch/
{WORK_ROOT}/{TASK_DIR}/scratch/.gitignore
{WORK_ROOT}/{TASK_DIR}/log.jsonl
```

`transcripts/.gitignore` is exactly:

```gitignore
*
!.gitignore
```

`scratch/.gitignore` ignores only binary and dump artifacts, leaving scripts, source, Markdown, JSON, CSV, and plain text trackable:

```gitignore
*.bin
*.dump
*.core
*.zip
*.tar
*.tar.gz
*.tgz
*.png
*.jpg
*.jpeg
*.gif
*.pdf
*.sqlite
*.db
node_modules/
__pycache__/
```

**Toggle.** Read `shared_memory` from `maw/settings.json` once per run, together with the other settings; absent means `true`. There is no per-task override and no per-primitive switch. When it is `false`, this whole section is inert for the run and every later reference to it resolves as follows:

- no scaffolding: do not create `transcripts/`, `scratch/`, `log.jsonl`, or their `.gitignore` files. Anything already in the task folder from an earlier run is left untouched and unadvertised;
- in a spawn prompt, both the full and the reduced block, with their role clauses, are replaced by this exact line: `Shared memory: disabled for this run. No scratch, log, or transcript path is supplied; skip every instruction in your role that refers to one, and keep your own probes out of the task folder.`;
- the post-spawn lifecycle skips steps (4) and (5): no transcript allocation or harvest, no log validation, no `transcript:missing` / `log:*` warnings. On the external path the provider capture is deleted with the temp directory after usage and diagnostics are taken, and `SPAWN_FAILURE.md` carries the stderr tail only;
- the pre-worktree-removal transcript rescue is skipped;
- freshness and same-goal continuity are unchanged — they do not depend on the three primitives. A fallback fresh spawn simply has no partial transcript to point to.

Isolation of `premise-challenge` and both plan reviewers is not weakened by the toggle: with it off, no role receives any of the paths.

Prompts carry paths only. The orchestrator never inlines transcript or log content into a spawn prompt, `metrics.md`, or a user report. Transcripts are evidence to search selectively with Grep or `rg`, never files to load wholesale. `scratch/` persists through every status move and is not cleaned at wrap-up. `transcripts/` may legitimately be empty at the first stage of a run or in `small-fix`; emptiness is normal, not a defect. The access rules below, artifact write scopes, orchestration security, post-spawn lifecycle, and continuity eligibility cannot be overridden by project context.

| Stage | `transcripts/` | `scratch/` | `log.jsonl` |
|---|---|---|---|
| clarifier | read/search | read/write | read + append |
| premise-challenge | **no path, no read** | read/write | **append only; no read** |
| planner | read/search | read/write | read + append |
| plan-reviewer-1 | **no path, no read** | read/write | **append only; no read** |
| plan-reviewer-2 | **no path, no read** | read/write | **append only; no read** |
| implementer | read/search | read/write; self-check assets live here | read + append |
| code-reviewer | read/search | read/write probes | read + append; dead ends first |
| fixer | read/search | list/read first; write probes | read + append |
| qa | read/search | list/read first; write tests/probes | read + append; dead ends first |

An isolated role must not infer, probe, or reconstruct omitted paths. Transcript access begins with the implementer. Both plan reviewers and the premise challenge stay independent of prior lineage. The clarifier has full access because a relaunch from `blocked/` may already contain transcripts from the previous run.

#### Minimal log schema and append rules

`log.jsonl` is append-only: one BOM-free UTF-8 JSON object per line, a trailing newline, and no blank lines. Required fields are non-empty strings: `ts`, `stage`, `provider`, `model`, `effort`, `kind`, `body`. `ts` is a parseable UTC ISO-8601 value ending in `Z`; `stage` is one of the nine stems named in Settings. Optional `refs` is an array that may be empty; every element present is a non-empty string naming `file:line`, a command, or an artifact path. `kind` is exactly:

- `dead_end` — an approach attempted or seriously considered and why it was rejected;
- `decision` — the choice made and the alternative not taken.

No other kinds are allowed: no facts, hypotheses, summaries, or entries about having read the log. Never rewrite, reorder, or delete entries. **Log entries are pointers, not evidence**; transcripts, command output, and code are the evidence, and every relevant `ref` must be verified.

Append with Python `open(path, "a", encoding="utf-8", newline="\n")`, or PowerShell `[System.IO.File]::AppendAllText($path, $line, (New-Object System.Text.UTF8Encoding($false)))`. For this file, `>`, `>>`, and locale-default `Add-Content` are forbidden: Windows PowerShell 5.1 redirection writes UTF-16LE and `Add-Content` defaults to the active ANSI code page.

After every spawn attempt and every completed continuation, on success or failure, validate without modifying the file. Never use `jq`. The Python form is:

```python
import datetime as dt, json, pathlib, sys

path = pathlib.Path(sys.argv[1])
raw = path.read_bytes()
errors = []
if raw.startswith(b"\xef\xbb\xbf"):
    errors.append("line 1: leading BOM")
if raw and not raw.endswith(b"\n"):
    errors.append("file: missing trailing newline")
try:
    text = raw.decode("utf-8")
except UnicodeDecodeError as exc:
    errors.append(f"line {raw[:exc.start].count(bytes([10])) + 1}: invalid UTF-8")
    text = raw.decode("utf-8", errors="replace")
required = ("ts", "stage", "provider", "model", "effort", "kind", "body")
stages = {"clarifier", "premise-challenge", "planner", "plan-reviewer-1", "plan-reviewer-2", "implementer", "code-reviewer", "fixer", "qa"}
for number, line in enumerate(text.splitlines(), 1):
    if not line:
        errors.append(f"line {number}: blank")
        continue
    if line.startswith("\ufeff"):
        if number != 1 or not raw.startswith(b"\xef\xbb\xbf"):
            errors.append(f"line {number}: leading BOM")
        line = line[1:]
    try:
        item = json.loads(line)
    except Exception as exc:
        errors.append(f"line {number}: invalid JSON ({exc})")
        continue
    if not isinstance(item, dict):
        errors.append(f"line {number}: not an object")
        continue
    invalid_required = False
    for field in required:
        if not isinstance(item.get(field), str) or not item[field].strip():
            errors.append(f"line {number}: invalid {field}")
            invalid_required = True
    if invalid_required:
        continue
    stamp = item.get("ts")
    if isinstance(stamp, str) and stamp.endswith("Z"):
        try: dt.datetime.fromisoformat(stamp[:-1] + "+00:00")
        except ValueError: errors.append(f"line {number}: invalid ts")
    elif isinstance(stamp, str): errors.append(f"line {number}: invalid ts")
    if item.get("stage") not in stages: errors.append(f"line {number}: invalid stage")
    if item.get("kind") not in {"dead_end", "decision"}: errors.append(f"line {number}: invalid kind")
    refs = item.get("refs")
    if refs is not None and (not isinstance(refs, list) or any(not isinstance(ref, str) or not ref.strip() for ref in refs)):
        errors.append(f"line {number}: invalid refs")
print("\n".join(errors))
```

The PowerShell form is:

```powershell
param([string]$Path)
$Errors = [System.Collections.Generic.List[string]]::new()
$Bytes = [System.IO.File]::ReadAllBytes($Path)
if ($Bytes.Length -ge 3 -and $Bytes[0] -eq 0xEF -and $Bytes[1] -eq 0xBB -and $Bytes[2] -eq 0xBF) { $Errors.Add('line 1: leading BOM') }
if ($Bytes.Length -gt 0 -and $Bytes[$Bytes.Length - 1] -ne 0x0A) { $Errors.Add('file: missing trailing newline') }
try { $Text = (New-Object System.Text.UTF8Encoding($false, $true)).GetString($Bytes) }
catch { $Errors.Add('file: invalid UTF-8 (offset unknown)'); $Text = (New-Object System.Text.UTF8Encoding($false, $false)).GetString($Bytes) }
$Required = @('ts','stage','provider','model','effort','kind','body')
$Stages = @('clarifier','premise-challenge','planner','plan-reviewer-1','plan-reviewer-2','implementer','code-reviewer','fixer','qa')
$Lines = $Text -split "`r?`n"
for ($I = 0; $I -lt $Lines.Count; $I++) {
  $N = $I + 1; $Line = $Lines[$I]
  if ($I -eq $Lines.Count - 1 -and $Line -eq '') { continue }
  if ($Line -eq '') { $Errors.Add("line ${N}: blank"); continue }
  if ($Line[0] -eq [char]0xFEFF) { if ($N -ne 1 -or -not ($Bytes.Length -ge 3 -and $Bytes[0] -eq 0xEF -and $Bytes[1] -eq 0xBB -and $Bytes[2] -eq 0xBF)) { $Errors.Add("line ${N}: leading BOM") }; $Line = $Line.Substring(1) }
  try { $Item = $Line | ConvertFrom-Json -ErrorAction Stop } catch { $Errors.Add("line ${N}: invalid JSON"); continue }
  if ($null -eq $Item -or $Item.PSObject.BaseObject -isnot [System.Management.Automation.PSCustomObject]) { $Errors.Add("line ${N}: not an object"); continue }
  $InvalidRequired = $false
  foreach ($Field in $Required) { if ($Item.$Field -isnot [string] -or [string]::IsNullOrWhiteSpace($Item.$Field)) { $Errors.Add("line ${N}: invalid $Field"); $InvalidRequired = $true } }
  if ($InvalidRequired) { continue }
  $Parsed = [datetimeoffset]::MinValue
  if ($Item.ts -isnot [string] -or -not $Item.ts.EndsWith('Z') -or -not [datetimeoffset]::TryParse($Item.ts, [ref]$Parsed)) { $Errors.Add("line ${N}: invalid ts") }
  if ($Stages -notcontains $Item.stage) { $Errors.Add("line ${N}: invalid stage") }
  if (@('dead_end','decision') -notcontains $Item.kind) { $Errors.Add("line ${N}: invalid kind") }
  if ($null -ne $Item.refs -and ($Item.refs -isnot [array] -or @($Item.refs | Where-Object { $_ -isnot [string] -or [string]::IsNullOrWhiteSpace($_) }).Count -gt 0)) { $Errors.Add("line ${N}: invalid refs") }
}
$Errors
```

Report invalid UTF-8 (the PowerShell form deliberately reports an unknown offset rather than a guessed line), leading BOM, a missing trailing newline, blank lines, non-object or unparseable JSON lines, invalid required fields, non-UTC timestamps, invalid stages or kinds, and malformed `refs`. If neither interpreter is available, use `log:unvalidated`; if defects exist, use `log:malformed=N`. Put the warning in that attempt's metrics outcome, the next stage report, and wrap-up. A malformed or unvalidated log never rejects a valid artifact, triggers a retry, or blocks the pipeline.

#### Transcript allocation and harvest

Before dispatch, reserve `<step>-<stem>.<ext>` if absent, otherwise the smallest unused `<step>-<stem>-retryN.<ext>` for `N` starting at 1; an implementer slice (see Cost discipline) reserves `<step>-<stem>-sliceK.<ext>` instead, with its own `-retryN` suffix on a retry; `<step>` is the pipeline step number in the stage heading. A fresh spawn never overwrites an archive, including on a whole-task relaunch from `blocked/`. Only a true continuation of the same agent reuses and replaces its own archive because the new transcript is a strict superset. Filenames never contain an agent id.

The harness marks the native agent id as internal metadata. Keep it only in transient working state and use it only to construct the transcript source path or as `SendMessage`'s `to`. Never put it in `metrics.md`, `SPAWN_FAILURE.md`, `log.jsonl`, `OPEN_DECISIONS.md`, any task artifact, or any user-facing message.

**Native Claude harvest:** the Task tool result returns at launch and carries the agent id; record it transiently but do not harvest yet. Wait for the terminal completion `<task-notification>` and take its `<task-id>` (fall back to the launch record if omitted). Under `${CLAUDE_CONFIG_DIR}` or `~/.claude`, glob `<config>/projects/*/*/subagents/agent-<id>.jsonl`. Exactly one exact-id match is copied to the reserved archive; zero or multiple matches produce `transcript:missing` without changing the stage verdict. If no id surfaced, examine `agent-*.meta.json` sidecars in candidate `subagents/` directories and select exactly one whose `agentType` equals the spawned variant and whose `description` equals the unique per-attempt description passed at launch: `MAW <stem> <TASK-ID> a<attempt>`. Copy only its matching `.jsonl`, never the sidecar. Ignore duplicate notifications even during continuation; match its new generation and response nonce, not just the reused ID. After a continuation completes, replace the same archive with the longer exact-id transcript.

**External harvest and cleanup ordering:** amend the per-spawn temp-directory contract below with this required order on success, nonzero exit, timeout, and handled cancellation. While temp files still exist, evaluate all four success criteria, parse usage, materialize a sanctioned single-artifact fallback if active, and retain the stderr tail needed for `SPAWN_FAILURE.md`. Then move either provider's `events.jsonl` to the reserved `.jsonl` archive. Older claude `.json` archives remain readable and are never converted or overwritten. Only then release that exact attempt under **Cleanup is by ownership, not age**. `stderr.log` and `last-message.md` are not archived. A missing provider capture is `transcript:missing`, not a changed verdict. Cancellation cleanup is best-effort if the process is terminated so hard that control never returns.

#### Freshness and same-goal continuity

Every delegated stage is a fresh spawn by default on both transports. Continuity is eligible only for (a) a retry after a timeout or transient execution failure, or (b) an implementer re-run after the user amends the plan following `Verdict: PLAN_BLOCKED` (or after the orchestrator records and applies an evidenced plan amendment under Autonomous blocker triage); the resolved `(provider, model, effort)` must be unchanged. `premise-challenge`, `plan-reviewer-1`, `plan-reviewer-2`, `code-reviewer`, `fixer`, and `qa` are never continued; no agent continues into another role, and the fixer never continues the implementer. Native continuation uses `SendMessage` to the transiently retained id with a short message naming the failure or amendment and expected artifact path; for `PLAN_BLOCKED`, it also tells the implementer to re-read the amended plan from disk. Never re-paste the original prompt. `SendMessage` is non-blocking, so wait for its terminal completion notification before post-spawn processing or advancement. Prefer a fresh spawn over continuation when the prior attempt's context is large (about 300k tokens or more) or it sat idle longer than the prompt-cache lifetime: continuing it re-reads that whole context on every call, often after a full cache rewrite. One observed resume of a killed fixer as a fresh narrow agent ran 35 calls with a 168k peak context. For a fresh resume, preserve the current working tree on the task branch. Give the worker its completed checkpoint (commit hash if already committed), the archived partial report when available, and the remaining scope. It must verify the live tree before editing. A partial checkpoint stays distinct from a completed stage commit. A missing id, refused/unavailable resume, user cancellation, changed profile, or ambiguous state also falls back to a fresh spawn with a new `-retryN` archive and a pointer to the harvested partial transcript. External dispatch is always fresh (`--ephemeral` / `--no-session-persistence`) and degrades to transcripts plus log; unavailable continuity is not a failure. Before any retry or continuation preserve the current artifact with the existing `.prev-<n>.md` rule. A continued run has the same success criteria, one-retry limit, harvest, validation, and its own metrics row.

#### Native report delivery

Native pipeline stages return their primary report as terminal text; the orchestrator writes it. This honors the shared Claude Code subagent instruction to return reports as text. External CLI stages keep their existing file-based contract and sanctioned external fallback. Explorer remains a text-only lookup. The resolved dispatch path selects delivery automatically; provider labels alone do not. This changes only the primary report's delivery, not who implements the code or which files the worker may otherwise read or write.

**Before dispatch**, reserve the usual expected artifact path in the current task folder and apply the existing pre-spawn archival rule. Generate a fresh random nonce for this attempt; record the nonce, stage, target path, assigned slice (if any), and native launch identity in transient state. Use a new nonce on each retry or continuation. In the dynamic prompt, before the project-context overlay, add:

```text
Native report transport: final text. The orchestrator owns the write to {expected artifact path}.
Complete the same role assignment and the same artifact contract. Where the role says to write the primary report, use this output channel instead; leave that file for the orchestrator. Return its entire Markdown body in your terminal result (or terminal handback, if provided by the host), with this exact opening line and closing line and no surrounding commentary or extra fence:
MAW_REPORT_BEGIN {nonce}
<complete Markdown report>
MAW_REPORT_END {nonce}
If an implementer preflight finds local drift, state the evidence and adjustment in progress text before editing, then record it under Plan deviations in the final report. For a sliced implementer, keep the existing report and slice format, including the prior completed sections from the supplied archive. All verdict and completion markers still go inside the report body. Keep normal code, scratch and log permissions and checks.
```

**After successful native terminal completion**, accept exactly one complete framed payload from the current attempt's exact final response or actual handback body identified by the completion. Require both exact nonce lines at the boundaries and a nonblank body. With shared memory on, the orchestrator may recover that exact terminal record from the uniquely identified current native transcript under the existing harvest rules if the host only presents a summary. With shared memory off, use the direct terminal payload only. Progress text, handbacks from another attempt, generated summaries, ambiguous records, and truncated or unframed text are insufficient. If the same terminal payload is surfaced twice, consume it once. Keep transcript access and content away from isolated roles as usual.

Remove only the frame and write its body verbatim as BOM-free UTF-8 by exclusive creation at the expected artifact path (for example file mode `xb` in Python or `FileMode.CreateNew` in PowerShell). Pass the body as data, never as interpolated shell code; take the destination only from the orchestrator's recorded path, not from the payload. An unexpected existing file is an artifact conflict; preserve it and use the failure flow. Do not repair, reword, or supply a missing completion marker or verdict. Check the resulting file against the same stage contract, including structured `PLAN_BLOCKED` and the completion validator where applicable. Log `report:final-text` in the attempt's metrics if materialized. An invalid or missing payload is an artifact failure under the existing retry budget; cancellation, permission refusal, and genuine workspace write failures retain their usual handling. This is not permission to materialize product edits, bypass approvals, or accept a stale successful verdict. The external read-only fallback is unchanged.

#### Post-spawn lifecycle

Steps 2 through 9 use one sequence after every spawned attempt (for in-session assignments see Host engineering): (1) wait for completion; (2) evaluate process/terminal success, materialize the report when a sanctioned delivery mode applies, then check artifact freshness and the stage contract; parse usage while raw provider output exists; (3) collect failure diagnostics; (4) harvest the transcript; (5) validate `log.jsonl` non-blockingly; (6) append the metrics row with any `transcript:missing`, `log:malformed=N`, or `log:unvalidated` warning; (7) release only the owned external attempt under the External runner cleanup contract; then (8) branch, retry, pause, or advance. Transcript harvest and log validation are not success criteria. On exhausted failure, `SPAWN_FAILURE.md` names the archived partial transcript by filename or says `transcript:missing`, never exposing the agent id.

#### Turn discipline and completion

Advance through the active mode's authorized transitions. A progress report, saved checkpoint, model turn, or successful process exit is an observation, not completion. Before advancing, check the current artifact against the assigned scope and original criteria; account for unfinished work. Apply the stage-specific artifact checks before downstream dispatch or a stage commit. A completed review can give a negative verdict; a partial implementation cannot advance by omitting a blocker.

When the next transition is authorized, report the result and execute that transition in the same turn. A tracked background launch ends the current turn as specified in Background dispatch; this is a wait, not a pipeline pause or completion. Reserve a pause for wrap-up, a mandatory gate, exhausted retry or binding budget, cancellation, or a required operator decision. Report the exact gate, its evidence, what remains, and the condition for resumption. First-run questions, the invocation guard, and preflight failure still pause before the task leaves `pending/`.

**Applying rules.** The active mode, explicit permissions, premise, approved scope, acceptance and budget gates are hard constraints. Defaults fill only choices left open by the task; examples illustrate conditions rather than adding gates. Use a permitted alternative only under its stated conditions and record the substitution if it affects downstream work. If a rule appears to block progress, identify the exact rule, scope, and triggering evidence before checking the explicitly allowed paths.

**Decisions and blockers.** Resolve facts from primary evidence; for an ordinary engineering choice within scope, pick a supported reversible option. Record non-blocking decisions in `{WORK_ROOT}/{TASK_DIR}/OPEN_DECISIONS.md` (one dated bullet with the choice, alternative, and what would flip it), then continue. Apply the existing blocking-question rules for Steps 2, 3 and 5, FAIL-class verdicts, `PREMISE SUSPECT`, `PLAN_BLOCKED`, and approval gates (e.g. cost, merge, push, deletion). When enabled, use Autonomous blocker triage with its existing limits and isolation. Compare each revised diagnosis with the original criterion. Report an environment or execution limitation as the actual missing prerequisite, distinct from a decision only the operator can make.

Examples: a proven internal rename can preserve an approved approach; switching storage designs requires replanning. Preflight can establish an existing dependency or identify where a planned type will be created. Completion applies the approved criteria; a new release criterion belongs in an explicit scope decision.

### Stage system instructions (mandatory)

Every spawned `maw-execute-task` stage and Explorer starts its **MAW-owned system instructions** with the complete `<engineering_character>` block, immediately followed by the installed role. The host's own system instructions are outside this contract. The source is the installed `scripts/engineering_character.md` shipped with this skill; never read the operator's global config, add the block to dynamic input, print it in a report, or copy it to a task artifact. Host engineering reads it privately through the same helper. Resolve `SYSTEM_HELPER` to this installed skill's `scripts/stage-system.py` and use Python 3 (`python3` if available, otherwise `python`; runner/installer honor operator `MAW_PYTHON`). After the invocation guard and before any external probe or Step 0.8, run `python -I "$SYSTEM_HELPER" digest` and retain only the SHA-256 as `SYSTEM_SHA256`. It validates one nonempty, UTF-8 tagged block and normalizes CRLF to LF. Stop if anything is missing or malformed. Do not refresh this hash mid-run to work around a refusal.

- **Native:** the installer puts the block first in each generated role body, after YAML frontmatter. Before Step 0.8 validate each selected native variant, and before **every** native stage dispatch or continuation run `python -I "$SYSTEM_HELPER" verify-native "$SYSTEM_SHA256" "$REPO_ROOT/.claude/agents/$VARIANT.md"` for the actual `subagent_type` (Explorer uses `maw-explorer`). If validation fails, stop; reinstall and restart the host to load the updated native role, then start a new run. Never dispatch with a stale already-loaded definition or fall back to the dynamic prompt. Native verification reads files in the helper, not into the orchestration conversation.
- **External:** use only the runner's `--stage TRANSPORT STEM SHA256` entry point. The runner resolves the raw role, re-extracts and validates the block against `SYSTEM_SHA256`, and sets the provider's system/developer input before launching. Any assembly refusal is a fatal configuration failure: no retry, no role switch, no raw runner or CLI fallback. This applies to every stem, profile, retry, and Explorer regardless of provider. Only synthetic transport probes use `--transport-only`; never pass stage data or a stage role through that mode.
- **Transfer:** the tagged block becomes part of the selected provider's input, including a custom launcher. Include that fact in the route disclosure and confirmation; do not infer consent to send the block from repository settings or a launcher inventory. Apply the existing privacy gate before assembling or sending it to a second processor.

### How to build a spawn prompt

The subagent body already contains the role, instructions, and output format. Your spawn prompt supplies only what is dynamic. Build it as:

1. **Path header** (always, first):
   ```
   Working directory: {WORK_ROOT}/
   Task dir: {WORK_ROOT}/{TASK_DIR}/
   Repo root: {REPO_ROOT}
   ```
2. **Shared-memory block** from the table and exact templates below. Use worktree-correct paths and the resolved identity fields for this attempt. With `shared_memory: false`, the single disabled line from the Shared memory toggle goes here instead.
3. **Stem-specific dynamic content** from the table below, applying the Adaptive sequential routing input substitutions only when enabled. "Inline" = paste the file's contents into the prompt under a labelled `---` block. "Path" = give the path and let the agent read it from disk (its body has the mandatory-read discipline).
4. **Report delivery directive** from Native report delivery, for every native pipeline stage. On an eligible continuation, deliver the directive with the new nonce in its continuation message.
5. **Project-context overlay** (Step 0.7) appended at the very end, if `PCTX/` exists.

For every fresh native Task spawn, pass the tool's `description` argument as `MAW {stem} {TASK-ID} a{attempt}`. The attempt counter starts at 1 and increments for each fresh spawn of that stem in this task, including fresh retries and re-spawns. A `SendMessage` continuation is not a fresh spawn: it reuses the prior attempt number and description. The no-id transcript fallback in Shared memory depends on this exact, per-attempt value.

| stem | shared memory | inline into prompt | reference as path | per-mode |
|---|---|---|---|---|
| `clarifier` | full | `task.md` (as "Task:") | — | — |
| `premise-challenge` | reduced / write-only | premise source = `TASK_FINAL.md`, else `task.md` (as "Task — the premise under audit:") | — | source falls back to `task.md` when no `TASK_FINAL.md` |
| `planner` | full | task source = `TASK_FINAL.md` (full/brainstorm) or `task.md` (deep-research) (as "Task:") | — | deep-research: prepend the research-report directive (below) |
| `plan-reviewer-1` | reduced / write-only | — | `TASK_FINAL.md` (task spec), `PLAN.md` (plan to review) | — |
| `plan-reviewer-2` | reduced / write-only | — | `TASK_FINAL.md` (task spec), `PLAN_V2.md` (plan to review) | — |
| `implementer` | full | spec (as "Task:") + plan (as "Implementation plan:") | — | small-fix: spec = `task.md`, plan = the small-fix fallback text (below) |
| `code-reviewer` | full | — | spec, `PLAN_FINAL.md` (final plan), `IMPL_SUMMARY.md` | small-fix: omit the plan line; spec = `task.md` |
| `fixer` | full | spec (as "Task:") | `PLAN_FINAL.md` (final plan), `IMPL_REVIEW.md` (review to act on) | small-fix: spec = `task.md`, omit the plan line and inline the small-fix fallback text (below) |
| `qa` | full | — | spec, `PLAN_FINAL.md`, `IMPL_SUMMARY.md`, `IMPL_REVIEW.md`, `FIX_SUMMARY.md` | small-fix: omit the plan line; spec = `task.md` |

"spec" = `TASK_FINAL.md` in `full` mode, `task.md` in `small-fix` mode. All paths are under `{WORK_ROOT}/{TASK_DIR}/`.

Use this exact **full block**:

```text
Shared memory (paths only; content is never inlined):
- Transcripts: {WORK_ROOT}/{TASK_DIR}/transcripts/ — read/search selectively with Grep or rg; do not load wholesale. The directory may legitimately be empty.
- Scratch: {WORK_ROOT}/{TASK_DIR}/scratch/ — persistent executable evidence; read/write only as your role permits.
- Log: {WORK_ROOT}/{TASK_DIR}/log.jsonl — read and append only. Never rewrite it. Entries are pointers, not evidence: verify every relevant ref against code or command output.
For any log append, stamp stage={stage}, provider={provider}, model={model}, effort={effort}. Write one BOM-free UTF-8 JSON object plus a trailing newline. Required non-empty string fields: ts, stage, provider, model, effort, kind, body; ts is UTC ISO-8601 ending in Z, never a local offset. Optional refs is an array that may be empty; every element present must be a non-empty string. kind is exactly dead_end (attempt/rejection) or decision (choice and named alternative). Do not log facts, hypotheses, summaries, or that you read the log. Use the safe append mechanisms in the Shared memory section; never use >, >>, or locale-default Add-Content.
```

Use this exact **reduced / write-only block**:

```text
Shared memory (isolated role; paths only; content is never inlined):
- Scratch: {WORK_ROOT}/{TASK_DIR}/scratch/ — persistent executable evidence; read/write only as your role permits.
- Log append destination: {WORK_ROOT}/{TASK_DIR}/log.jsonl — append only. Do not read log.jsonl. No transcript path is provided; do not infer, probe, or reconstruct one.
For any log append, stamp stage={stage}, provider={provider}, model={model}, effort={effort}. Write one BOM-free UTF-8 JSON object plus a trailing newline. Required non-empty string fields: ts, stage, provider, model, effort, kind, body; ts is UTC ISO-8601 ending in Z, never a local offset. Optional refs is an array that may be empty; every element present must be a non-empty string. kind is exactly dead_end (attempt/rejection) or decision (choice and named alternative). Do not log facts, hypotheses, summaries, or that you read the log. Use the safe append mechanisms in the Shared memory section; never use >, >>, or locale-default Add-Content.
```

Append these role clauses to the selected block: implementer writes every self-check script, probe, and measurement under `scratch/` with a descriptive name and leaves it there; code-reviewer and qa, after mandatory artifact loading and disconfirmation, triage `dead_end` entries first and verify relevant refs against primary code/output; fixer and qa list and read `scratch/` before their other role inputs and treat it only as a coverage map—running the author's script is not independent verification. This deliberate prompt/body repetition keeps the rule visible on both native and external dispatch; the normative access matrix and lifecycle remain only in this section.

**Your own notes are hypotheses.** Anything you add to a spawn prompt beyond the table above (a root-cause guess, a prescribed approach or ordering, a "verify by ..." hint, an expected number) goes under the heading `Orchestrator hypotheses — check against code before relying on them; reject with evidence if one does not hold:`. The stage weighs them against code like any other claim. Never send this block to `premise-challenge` (see Step 2.5).

**Deep-research directive** (prepend to the `planner` spawn prompt only when `MODE` is `deep-research`):

> Mode: deep-research. Research best practices, existing solutions, and tradeoffs using web search and fetch. Deliver a research report with source URLs and at least 2-3 fairly compared approaches. Inform the human decision; reserve file-level implementation steps for implementation modes.

**Deep-research review directive** (prepend to both plan-reviewer spawn prompts only when `MODE` is `deep-research`):

> Mode: deep-research. Review the research report for claim-source fidelity (spot-check sources), fair coverage of 2-3 alternatives, unstated assumptions, source recency, and whether the comparison answers the task's question. Return the revised report under the same filename. File-level implementation steps, rollout plans, and test matrices belong to implementation modes.

**Small-fix plan fallback text** (use as the inlined "plan" for `implementer`/`fixer` in `small-fix` mode):

> Mode: small-fix. Use task.md (inlined above) as the spec and plan. Open each file before editing and make the smallest changes within that spec that satisfy its acceptance criteria.

### Cost discipline

A stage's cost is roughly its number of calls times its average context, because every call re-reads the whole context from the prompt cache. Context grows with every tool result, so a long agent pays almost quadratically. Measured on one project, one night of runs: cache reads were 860M of about 900M input-side tokens, and 77 % of stage cache writes were full context rewrites after a pause longer than five minutes, mostly agents waiting on builds. One implementer ran 291 calls and grew to 728k context. The levers, in order of measured effect:

- **Cache lifetime (Claude native stages).** The default prompt-cache lifetime is five minutes, and any wait longer than that (a build, a test suite, a sleep loop) makes the next call rewrite the whole context. With `"subagentPromptCacheTtl": "1h"` in the Claude Code settings (`~/.claude/settings.json`, applied after a restart), the same project measured about half the cost per call (partly from a different task mix that day) and no rewrites after long pauses. Recommend it to the user once if it is absent; it is the user's setting, never write it yourself.
- **Slice long implementations.** When `PLAN_FINAL.md` has more than about three independent steps or step groups, split it into slices and spawn one fresh implementer per slice, aiming for each stage to stay within the configured planning context target. A fresh agent re-reads perhaps 100k, which is cheaper than carrying 600k through a hundred more calls. Add after the inlined plan: `Slice <k>/<N>: plan steps <a>–<b>. Earlier slices are committed (<hash>); implement only the assigned steps.` Preserve earlier slice sections when archiving the report: pass the archive path to recreate the fresh `IMPL_SUMMARY.md` with the earlier completed sections plus the new `## Slice <k>` section. On retry, keep the previous version of the active section in the archive and replace it in the new report. Classify the active slice with the completion validator before committing its code or dispatching a later slice. Each slice has its own attempt number, metrics row (`implementer (slice k/N)`), and transcript. If a fixer round is divided into unrelated groups, each group uses a fresh `FIX_SUMMARY.md` and the fixer completion contract; pass archived group reports as paths to QA alongside the final report for that round. The saving of slicing itself is not yet measured; keep the context target, not the slice count, as the rule.
- **Prefer a fresh resume over a cold continuation** (see Freshness and same-goal continuity).
- **Bound exploration.** Use the optional Explorer contract below for a narrow lookup that would otherwise dominate a stage.
- **Bound handoffs.** Start with a short, stable role prompt and task pointers rather than inlining background; large evidence already belongs in task-local `scratch/`. Use `planning_targets.tool_calls` / `planning_targets.context_tokens` (defaults 60 / 150k) as planning targets, not hard limits or acceptance gates. If usage is visible and a natural slice boundary is available, pass on the verified results and start the next slice fresh, not mid-check. Use actual call counts and context measurements to tune the targets; do not claim prompt text enforces a runtime cap.
- **Heavy tests belong to QA.** Implementer and fixer bodies run only the tests on their path; if a project's slow suites need naming, the PCTX overlay names them.
- **Not a lever:** PCTX and the shared-memory block are a few percent of a stage's context. Pre-inject only the domains a stage needs, but do not trim normative rules to save tokens.

Never cut, to save tokens, a gate that guards a silent defect: the human eye gate, pre-flight evidence for silent-error classes, or the QA pass over the whole diff.

### Optional Explorer — narrow read-only lookup

Only the orchestrator may spawn `explorer`, after Step 1 and before an enabled Step 3 (planner), Step 6 (implementer or slice), or Step 8 (fixer). Use it for a concrete missing map of a subsystem, not on every run. Do not feed explorer output to premise challenge, either plan reviewer, code review, or QA; those stages gather primary evidence independently. No workers call it and it does not delegate.

- Give it the absolute work root, exact identifiers or paths, one question, and the evidence expected. Do not pass prior transcripts, log, full overlay, or rejection history. Include `Thoroughness: <tier>` in the native or external spawn prompt. Pick the narrowest tier that answers the question: `quick` (default) for a direct pointer, `medium` for a call path across modules, `very thorough` when the answer depends on checking alternate paths or implementations. The explorer body defines each tier's limits. This choice never changes the resolved model, effort, tools, or allowed paths.
- Native Claude: call installed `maw-explorer` with the resolved model and `Read`, `Grep`, `Glob` only. If its fixed `low` frontmatter cannot honor an explicit effort override, use a verified external profile instead or skip. External on either host: use the stage runner with `STEM=explorer` and the normal isolation flags, and capture the final text with artifact `-` (no child write expected). Claude external: restrict built-ins with `--tools Read,Grep,Glob` and isolate MCP with `--strict-mcp-config --mcp-config '{"mcpServers":{}}'`. Codex external: use `-s read-only` instead of `workspace-write`, disable web search (`-c web_search=\"disabled\"` with the inner quotes retained), and disable app and multi-agent features supported by the installed version (e.g. `--disable apps --disable multi_agent --disable multi_agent_v2`). Do not launch if effective configuration enables remote, mutating or delegation tools. For either external path, require normal route approval and transport preflight before using the profile; if the read-only variant is unavailable, skip rather than relax permissions.
- Join the spawn, check its terminal result, and treat its output as pointers, not evidence. Inline a short report in the next eligible worker's prompt. For a larger useful report, **the orchestrator** writes it under the task's `scratch/` and hands off only the path; with shared memory off, pass a bounded inline extract or omit it. The receiving worker reopens cited files and checks omissions independently.
- Optional failure is not a stage failure: no retry, status change, or `SPAWN_FAILURE.md`. Record usage and outcome, archive the external capture and native transcript where shared memory is on, and continue without the helper. Reserve unique `explorer` archives under the calling step number. No explorer `log.jsonl` entries.

### External runner contract (used whenever a stage's resolved provider takes the external path)

The external path runs a stage as a **one-shot headless CLI process**. Same spawn prompt, same artifact rules, different transport. It exists for cross-provider stages under a Claude Code host, and for all delegated stages under a Codex host (see Hosting).

**Supervise the runner.** Use Background dispatch for the host wait strategy. The runner itself always stays with its child through exit, even when the host job runs in the background. In headless mode keep the session alive, use one blocking call when possible and allow a generous turn budget; never detach and exit.

**Per-run temp ownership.** For external dispatch (including preflight, Explorer and retries), use the installed `scripts/spawn-dir.sh` through POSIX sh / Git Bash on every host. Before the first probe create one private OS-temp root for this orchestrator invocation: `RUN_TMP=$(sh "$SPAWN_DIR_HELPER" open)`. Before each attempt create `SPAWN_TMP=$(sh "$SPAWN_DIR_HELPER" new "$RUN_TMP")`. Stop on allocation failure. Retain the exact returned absolute paths in host state across shell calls. Concurrent invocations, even of the same project, never share a run root. Keep the temp parent stable. Prompt, capture, stderr, launch script and any private `codex-home/` live in the attempt, never in the task tree.

**Cleanup is by ownership, not age.** After the runner **and the whole child tree** have exited, finish the post-spawn lifecycle (including harvest when enabled) before `sh "$SPAWN_DIR_HELPER" release "$RUN_TMP" "$SPAWN_TMP"`. For a setup failure before launch, release only the attempt known never to have started. At run end `sh "$SPAWN_DIR_HELPER" close "$RUN_TMP"` removes only an empty root. Never discover cleanup targets by scanning temp, matching a glob, project name, PID or mtime; this includes legacy directories and startup after a crash. Never recursively remove a run root. A timeout of the host wait is not termination. If ownership, termination or harvest is uncertain, or the helper refuses cleanup, preserve the directory and report its exact path privately to the operator for deliberate recovery; it may contain prompts and credentials. Do not retry deletion by other means.

**Prompt assembly (external only):** put only the dynamic spawn prompt, without the native report delivery directive, in `prompt.md` (path header, shared memory, mode directives, task inputs, and PCTX overlay). The runner places the verified prefix and installed `agents/<stem>.md` in the system/developer input instead. Substitute absolute paths into the dynamic prompt: the child's cwd is `WORK_ROOT_ABS`, so a relative `.worktrees/...` path would double-resolve.

**Write the prompt file yourself, in UTF-8. Never build it with shell redirection.** On Windows a `printf`/`cat` redirect goes through the console codepage (cp1251 on this machine), which silently mangles any non-ASCII character in the task, the plan, or a quoted source file before the child ever sees it. The two providers then diverge in the worst possible way: `codex exec` refuses the spawn outright (`Failed to read prompt from stdin: input is not valid UTF-8 (invalid byte at offset N)`), while `claude -p` accepts the corrupted text and answers as if nothing happened. Observed live while building a benchmark harness — a degree sign was enough. Use a small helper that opens the file with an explicit `encoding="utf-8"` and writes the assembled prompt in one go; codex's strictness is the only thing that makes this class of corruption visible at all, so treat that error as a real signal rather than a codex quirk to work around.

**Private `CODEX_HOME` (codex spawns only, mandatory).** Allocate `codex-home/` per attempt and copy only `auth.json` into it, never the operator's configuration, instructions, or history. Keep that home for the entire child lifetime. `--ignore-user-config` alone does not suppress the real home's `AGENTS.md`.

```sh
mkdir -p "$SPAWN_TMP/codex-home"
cp "${CODEX_HOME:-$HOME/.codex}/auth.json" "$SPAWN_TMP/codex-home/"
```

For stages the runner requires this private directory and exclusively creates its only `config.toml` from the verified system text as `developer_instructions`. Do not pass `--ignore-user-config` on stage calls: it would suppress that generated file. Do not select profiles or pass system/developer overrides. The synthetic transport-only canary still uses `--ignore-user-config`. If a higher-priority Codex configuration supplies conflicting MAW-owned instructions or the installed CLI cannot honor the generated developer layer, stop rather than replacing the built-in system prompt or moving the block to stdin.

**Windows: the sandbox key must be passed explicitly.** On Windows, codex 0.145 permits workspace writes only when `windows.sandbox` is set; with no value the child refuses every write with `patch rejected: writing is blocked by read-only sandbox; rejected by user approval settings`. Since the private home has no `config.toml` (and `--ignore-user-config` would discard it anyway), pass it on the command line: `-c windows.sandbox="unelevated"`. Use `unelevated` — it needs no administrator rights and was verified to write successfully; `elevated` also works if the operator's own config uses it. **Omit this flag entirely on non-Windows hosts.** Project trust (`[projects.*] trust_level`) is **not** part of this: verified matrix on an untrusted path — trusted-without-the-sandbox-key refuses, untrusted-with-the-key writes. Trust does not gate writes here, so never "fix" a refusal by adding trust entries.

**Installed shell runner.** All external attempts use `scripts/runner.sh` relative to this installed skill. Resolve `RUNNER` to its absolute path. It requires POSIX `sh` (Git Bash on Windows) and Python 3 for stages. The orchestrator prepares the private attempt, provider argv and UTF-8 dynamic `prompt.md`, and archives the old artifact before calling it.

Invocation: `sh "$RUNNER" --stage "$TRANSPORT" "$STEM" "$SYSTEM_SHA256" "$WORK_ROOT_ABS" "$SPAWN_TMP" "$CAPTURE" "$ARTIFACT_ABS" -- command args...`. For the synthetic transport canary replace `--stage "$TRANSPORT" "$STEM" "$SYSTEM_SHA256"` with `--transport-only`. The old unqualified invocation is refused. `CAPTURE` is `events.jsonl` for both providers (`result.json` remains accepted by the helper for non-streaming callers). `ARTIFACT_ABS` is the expected stage artifact (the probe's output for preflight); use `-` only for Explorer or a sanctioned single-artifact materialization, then materialize and validate when required. Pass arguments separately, never as an evaluated command string. The runner refuses an existing artifact or reused capture directory, runs synchronously in the work root, and redirects stdout/stderr directly to files without decoding. An internal shell loop waits for the child and uses `awk` to display newly captured event types and tool-call activity about once a second; it does not print prompt text, tool payloads, or reasoning content. Display is best-effort, not a JSON validator or an input to stage decisions. With `runner_progress: false`, prefix the invocation with `MAW_RUNNER_PROGRESS=0` to show only start and exit lines.

It records UTC `runner/started` before invocation, then `runner/exit-code`, `runner/finished`, and `runner/artifact` (`present`, `missing`, or `materialize`) inside the spawn directory. Exit 64 means wrapper setup refusal; exit 65 means the child exited zero but the artifact is absent, empty, or a symlink; other child failures retain their exit code. Progress output is best-effort: a closed host stdout disables display without terminating the child or losing its file capture. A child's own 64/65 is distinguished by `runner/exit-code`. These files are transport diagnostics, not a new task ledger. A missing completion record is an interrupted or incomplete attempt, never success. Keep the directory until the Shared memory post-spawn lifecycle has consumed diagnostics and archived the capture; the runner never cleans it up.

Runner exit zero is **not** a stage verdict: terminal events, provider errors inside JSON, stage contracts, usage, retries, metrics, and transcript harvest remain the orchestrator's responsibility. So do wall-clock timeout and cancellation of the entire child tree: supervise the runner command with the host's process facility, wait for confirmed termination, and then harvest. The runner deliberately provides no portable process-tree kill claim. Its `started` record does not remove the need to write an interrupted-attempt metrics row.

**Reference invocations.** Use POSIX sh / Git Bash, including from a PowerShell host: invoke the Git installation's `bin/sh.exe -lc` with `sh` and the shell-quoted absolute path of a UTF-8 launch script containing the shell form below. The login shell supplies Git's Unix utilities on PATH; bare `sh.exe` from PowerShell may not find them. The launch script lives in `SPAWN_TMP` and contains only properly shell-quoted argv, never interpolated prompt text. Do not pipe prompt text through PowerShell. Use absolute forward-slash paths on Windows; always quote paths. `$ARTIFACT_ABS` denotes the stage's output or the sanctioned `-` fallback above.

codex (POSIX sh / Git Bash; `$SEARCH` is `--search` for planner and both plan reviewers, empty for every other stem; `$WINSB` is empty on POSIX hosts and `-c windows.sandbox="unelevated"` on Windows):
```sh
sh "$RUNNER" --stage codex "$STEM" "$SYSTEM_SHA256" "$WORK_ROOT_ABS" "$SPAWN_TMP" events.jsonl "$ARTIFACT_ABS" -- \
  codex $SEARCH exec -s workspace-write -C "$WORK_ROOT_ABS" -m "$MODEL" \
  -c model_reasoning_effort="$EFFORT" $WINSB --ephemeral \
  --json -o "$SPAWN_TMP/last-message.md" -
```

- `--search` is a **top-level** codex flag (before `exec`), not an exec flag. Only `planner` and the two plan reviewers get it (their contracts require web verification).
- The stage runner sets `-c project_doc_max_bytes=0` and its private `CODEX_HOME`. For the transport-only canary pass both explicitly and add `--ignore-user-config`.
- **A write refusal is not a sandbox degradation.** First check that the child's write targets are inside `WORK_ROOT_ABS`, not `SPAWN_TMP`; then check that Windows spawns received `-c windows.sandbox="unelevated"`. Only after both are ruled out is a refusal a genuine read-only environment.
- No `--skip-git-repo-check`: a repo-check failure means `WORK_ROOT` is wrong — stop and investigate.

claude (POSIX sh / Git Bash):
```sh
sh "$RUNNER" --stage claude "$STEM" "$SYSTEM_SHA256" "$WORK_ROOT_ABS" "$SPAWN_TMP" events.jsonl "$ARTIFACT_ABS" -- \
  "$CLAUDE_BIN" -p --model "$MODEL" --effort "$EFFORT" --permission-mode "$CLAUDE_PERMISSION_MODE" \
  --setting-sources "" --no-session-persistence --output-format stream-json --verbose
```

The runner sets cwd for both providers. For Claude stages it adds `--append-system-prompt-file` pointing at the verified system file, preserving the harness defaults. The empty `--setting-sources` argument is passed by sh directly, avoiding PowerShell 5.1's empty-argument dropping. A custom launcher must forward the system-file flag without rewriting or demoting it to user input. Do not start stages on a launcher that cannot prove that behavior with an operator-approved synthetic canary. Run the ambient-isolation transport canary once per machine before trusting a route; accepting the CLI flags alone does not prove isolation.

- `CLAUDE_BIN` is `claude` or the approved launcher from Step 0.6. Resolve `CLAUDE_PERMISSION_MODE` per assignment before preflight. For file reads/edits and report delivery, keep `acceptEdits`; Explorer keeps its read-only tool allowlist. For stages that need Bash (including implementer, fixer and QA builds/tests), `acceptEdits` alone is not shell authorization. Prefer `auto` when the parent policy permits it and the actual launcher, backend and organization support headless auto review. A parent permission mode is a ceiling, not a grant that the child inherits. Preserve any narrower operator-approved command restrictions; do not strip policy or add a blanket Bash allow rule.
- `bypassPermissions` is an explicit alternative, not a retry: require operator approval for this route and scope **and** trusted host/runtime evidence that an external sandbox confines the launcher and its entire child tree (workspace-scoped writes, no unrelated secrets or privileged host mounts, restricted network). A worktree, `--setting-sources ""`, a sandbox for Bash tools alone, or a parent running in bypass mode is not this boundary. If the required shell capability cannot be established within policy, stop and report the missing grant or sandbox. Never switch modes after a tool denial to get around it.
- Pipeline stages normally write artifacts inside `{TASK_DIR}`. Codex stages still use `workspace-write`; role instructions limit which files may change, not the OS sandbox.
- **Windows note (corrected 2026-07-28, codex 0.145).** An earlier revision of this contract claimed nested codex "degrades `workspace-write` to read-only on Windows" and treated that as the normal case. It does not. Every observed refusal came from the two by-design rules above — a write target outside the workspace, or an unset `windows.sandbox` — and with the invocation as written here, nested codex writes normally on Windows, `implementer` and `fixer` included. Materialization stays in the contract as a fallback for a genuinely read-only environment, **not** as the expected Windows path; do not reach for it before the two checks above come back clean. For **single-artifact stages** (clarifier, premise-challenge, planner, both plan reviewers, code-reviewer, qa-report) the sanctioned fallback is **materialization**: instruct the agent that its complete artifact IS its final message, then the orchestrator takes codex `last-message.md` or claude's terminal `result` string from `events.jsonl`, writes that text verbatim to the expected artifact path and validates it per the stage contract. Never use this fallback for implementer/fixer (they must mutate the workspace — a read-only degradation there is a fatal preflight/spawn failure, not something to materialize around).
- Timeout: `spawn_timeout_min` (default 30; 2× for codex `ultra`) wall-clock per spawn; on expiry kill the process, record `timeout` in metrics, and apply the failure flow below.
- **Host tool limits are not spawn failures.** A shorter tool timeout is not evidence that the worker exited. For managed background work rely on its terminal event and deadline supervisor. In foreground only, if needed, use bounded blocking wait segments on the **same** job. Never charge a retry or write `SPAWN_FAILURE.md` while it may be live.

**Success criteria (all four required):**

1. Runner exit code 0 and recorded child exit code 0 (native dispatch: successful tool completion).
2. External: a valid terminal event in `events.jsonl`: codex `turn.completed`; claude `type: result` with `subtype: success` and `is_error: false`. Parse JSON; progress labels do not establish success. A provider error inside JSON is a failed attempt even when the process exits zero. Native: use the host's terminal completion, not the launch notification or progress text.
3. The expected artifact file(s) exist **and are newly produced for this attempt**: directly by the worker, or by the orchestrator from that worker's exact result through an explicitly sanctioned delivery mode. Before spawning, if the expected artifact already exists (retry/resume), rename it to `<name>.prev-<n>.md` first.
4. The artifact passes its stage contract (see Stage artifact contracts below).

**Failure classification and flow.** Classify before reacting:

| Class | Examples | Reaction |
|---|---|---|
| fatal (auth / config / profile / isolation) | login expired mid-run, CLI rejects a flag, unverified-profile model rejected by provider | **no retry** — straight to the failure report |
| transient execution | nonzero exit with work started, missing/malformed artifact or terminal report payload, no terminal event | **retry once** (same profile), with a reminder to deliver the complete report through the assigned channel before finishing |
| timeout | wall-clock cap hit, process killed | retry once |
| user cancellation | — | no retry; report and stop (task stays where it is if before Step 0.8, else user decides) |

Both attempts use the Shared memory post-spawn lifecycle and get metrics rows. When the reaction is exhausted (fatal, or the retry also fails): use the retained stderr tail and archived partial transcript filename (or `transcript:missing`) in `{TASK_DIR}/SPAWN_FAILURE.md` (stage, resolved profile, failure class, exit status/terminal event, last ~30 lines of stderr), then move the task to `blocked/` using the same mechanics as the QA NEEDS_FIXES path (worktree-aware, both persistence modes — including the local-only copy-back rule from Step 10, commit in git-tracked mode), reconcile the roadmap, and report to the user. This flow applies to native-path spawn failures too (it generalizes the old "retry once" rule).

**Usage parsing for metrics:** run the local stage-metrics helper on this attempt's capture before cleanup, as specified under Metrics ledger. Accounting failures never block a stage.

### Stage artifact contracts

Applied as success criterion 4 on both native and external paths. "Fresh" = produced from this attempt's output under criterion 3. Verdict strings are exact.

| Stem | Artifact (in `{TASK_DIR}`) | Contract |
|---|---|---|
| clarifier | `TASK_FINAL.md` | fresh, non-empty; `## Open questions` section triggers the user relay in Step 2 |
| premise-challenge | `PREMISE_CHALLENGE.md` | fresh, non-empty; contains verdict `PREMISE HOLDS` or `PREMISE SUSPECT` |
| planner | `PLAN.md` | fresh, non-empty |
| plan-reviewer-1 | `PLAN_V2.md` | fresh, non-empty |
| plan-reviewer-2 | `PLAN_FINAL.md` | fresh, non-empty |
| implementer | `IMPL_SUMMARY.md` | fresh, non-empty; classify current report or slice with the completion validator below. `PLAN_BLOCKED` triggers Step 6. Under `AUTONOMOUS`, each blocker in that scope must give `Question:`, `Evidence:` (`file:line` or exact command and observed output), and `Why no in-scope path:` tied to the approved criterion, contract or approach. A missing chain is a malformed artifact (normal failure flow, not triage). |
| code-reviewer | `IMPL_REVIEW.md` | fresh, non-empty; contains verdict `PASS`, `NEEDS_WORK`, or `FAIL` |
| fixer | `FIX_SUMMARY.md` | fresh, non-empty; classify with the completion validator below, including a no-change round |
| qa | `QA_REPORT.md` | fresh, non-empty; contains verdict `SHIP`, `NEEDS_FIXES`, or `REJECT`; `SHIP` with a required `blocked-environment` criterion is invalid |

**Completion validator (both transports).** Run POSIX `sh <installed skill>/scripts/stage-completion.sh <implementer|fixer> <absolute fresh report path> [slice number]` as part of criterion 4, before committing that assignment's code or advancing. Pass the slice number only for a sliced implementer, as a positive decimal integer without leading zeros. Read the exit status and exact output:

- Exit 0, `COMPLETE`: the report declares positive completion. Check that it accounts for all assigned steps or findings and records required checks and their observed outcomes. Advance or commit only after this check and the other success criteria pass.
- Exit 0, `PLAN_BLOCKED` (implementer only): validate the blocker details above and apply Step 6. This is a valid report, not a completed implementation. An incomplete chain uses the malformed-artifact flow.
- Exit 0, `INCOMPLETE`: read the remaining work, observed checks, and stop reason. When an existing permission, cancellation, budget, operator, verified adaptive environment prerequisite or active adaptive write gate applies, follow that gate and preserve the work. Otherwise classify as transient incomplete execution and use its one existing retry for the remaining scope, with the checkpoint and an instruction to verify the current state. On exhaustion use `SPAWN_FAILURE.md` and the normal blocked transition.
- Exit 65: missing, ambiguous or malformed report metadata; use the existing malformed-artifact flow. Exit 64, missing/unusable helper, or any unexpected result: stop on configuration failure and report the input/error; no prose fallback.

After validation, record the classification in this attempt's metrics, separately from transport exit. Status markers are standalone; `Completion: COMPLETE` or `Completion: INCOMPLETE` is the last nonblank line of the assigned section or unsliced report. For each check use the current task's expected report path and assigned slice, after the existing pre-spawn archival and freshness checks; reports copied from earlier tasks or attempts are not evidence of completion. The helper is a read-only metadata check, not a test of code, proof of coverage, or hash binding to spec/plan/code. The orchestrator owns the semantic coverage check; reviewers and QA still verify independently. Other roles keep their own artifact contracts.

### Hosting (which harness is running this orchestrator)

This SKILL.md is installed on two surfaces: `.claude/skills/` (Claude Code) and `.agents/skills/` (Codex CLI). Determine your host once at startup — you know which harness you are.

- **Hosted in Claude Code:** native path available for provider=claude (Task tool + named subagents). Any codex-provider stage → external runner (`codex exec`).
- **Hosted in Codex CLI:** there is no Task-tool/named-subagent mechanism in this pipeline's contract — **every spawned** stage goes through the external runner: claude-provider stages via `claude -p`, codex-provider stages via `codex exec` (yes, codex-under-codex uses the external one-shot too: it guarantees a fresh context, the isolation flags, and parseable usage). Effort for claude external spawns is the `--effort` flag — subagent variants are irrelevant on this host.

  **The Codex host itself is not context-isolated, and that is accepted.** An interactive `codex` session loads the operator's `$CODEX_HOME/AGENTS.md` plus any repo `AGENTS.md` at startup, and neither can be suppressed from inside the session (`--ignore-user-config` and `project_doc_max_bytes` are `exec`-only / project-only; the user-level doc has no off switch at all). So the orchestrator running under Codex always carries the operator's personal instructions. This is deliberate: the host is the operator's own seat, the same way a Claude Code host carries the user's `CLAUDE.md`. Two rules make it safe:

  - **This SKILL.md outranks ambient instructions for anything it specifies** — pipeline order, mode gates, artifact contracts, folder state machine, commit policy, spawn flags. An `AGENTS.md` line that conflicts (e.g. "never commit", "always run tests before finishing", "delegate to sub-agents") does not override the contract; if you cannot reconcile the two, stop and tell the user which instruction conflicts with which step instead of silently picking one.
  - **Ambient instructions never reach delegated stages.** They stay in the host process: every delegated stage is an external spawn with its own isolation (private `CODEX_HOME`, `project_doc_max_bytes=0`), so no agent inherits them. Do not paraphrase host `AGENTS.md` content into spawn prompts — that would smuggle it in through the back door.

  **Windows sandbox model (verified live, codex 0.145):** a sandboxed Codex host cannot run this pipeline on Windows. Its sandbox executes child processes as a separate sandbox user (`CodexSandboxOffline`) whose ACLs cannot read the real user's `~/.codex` or `~/.claude` credentials — every nested provider auth check fails, and this is correct security, not a bug; `shell_environment_policy` cannot fix it (setting `CODEX_HOME` still hits `UnauthorizedAccess`). `workspace-write` additionally protects `.git`, so state-machine commits fail from a sandboxed host. Therefore hosting MAW under Codex on Windows requires the operator to launch the orchestrator with the sandbox disabled (a deliberate trusted-local-run decision, equivalent to a permissive Claude Code permission mode). Nested `codex exec` children, by contrast, write normally on Windows when spawned as the runner contract specifies (private `CODEX_HOME` + `-c windows.sandbox="unelevated"`, write targets inside the workspace) — the "nested children are always read-only" claim in an earlier revision was a misdiagnosis, corrected 2026-07-28. `claude -p` children are not codex-sandboxed and write artifacts directly.

Everything else — mode gates, artifact contracts, folder state machine, metrics, PCTX overlay — is host-independent. When a state-mutation snippet in this file is written in bash and your host shell is PowerShell, apply the intent with the PowerShell equivalent (quoted absolute paths; `Move-Item`/`Copy-Item`/`New-Item -Force`; `git` commands are identical).

### Adaptive sequential routing

**Entry (after the invocation guard).** Read `adaptive_sequential` and `orchestrator_role` from project settings on each selection. Reject invalid values or `engineer` without `adaptive_sequential: true` before any writes or probes. A configured `worker_fallback` requires adaptive engineer mode. With adaptive routing missing or `false`: ignore `Routing:`, never run the route helper, create no route state, reject `--resume`, and follow the original steps unchanged. Any non-boolean value is a configuration error before writes or probes. With `true`, apply this section to **every selected task**, including old folders with no routing metadata. Reassess at entry, on resume, after each joined attempt and before each dispatch, including retries, slices and repairs. Do not edit `task.md`, bulk-migrate the board or expand the authorized selection or queue. Only one assignment may run at a time.

**Authority.** Keep the original `Mode:` as `SAVED_MODE` (absent = `full`). The plan-only modes always retain their own gates and final report. For code, a mode label alone is a starting point. `Routing: fixed` in the task header or an explicit operator choice of the exact chain pins it; reject duplicate or unknown Routing values. Preserve explicit stage requirements, approved checks, reviewer independence/diversity, scope, PCTX law and all permission and cost gates. A profile override alone configures a role, not a requirement to run it. If intent or an existing obligation is ambiguous, retain the stronger check; if constraints conflict, stop for resolution. The setting does not imply `--autonomous`.

**One decision.** Identify the next unanswered question and the least work that can settle it. Verify the input, live code, evidence and prerequisites rather than inheriting the last stage's diagnosis. Choose risk for the remaining scope, retaining any still-applicable risks of the whole change:

- `local` only with evidence of a bounded, reversible correction, known cause or exact edit, known consumers and an objective local check. No contract, persistence, authorization, concurrency or external effect may be in doubt. A file name or a `small-fix` label is not evidence.
- `bounded` for ordinary planned work, including a disputed cause. Require the isolated premise check before planning. For example, distinguish a duplicate write from a duplicate view; disproving the proposed cause alone is not a reason to stop when the actual cause is known and in scope.
- `critical` for public or dynamic consumers, compatibility, persisted data, permissions, money, concurrency, irreversible operations, consequential uncertainty or a material redesign. Require both plan reviews **before** the affected change. Verify real old/new readers, writers and round trips where relevant. Before irreversible action require independent verification of complete source-to-target inventory and content, a successful recovery rehearsal on a copy, and explicit approval of the exact action and spend. A sample is insufficient. If a necessary check is missing, stop before the action.

For permitted transitions use the same Python 3 as Stage system instructions. Run this installed helper read-only with separate arguments, never shell-evaluated task text:

```text
python -I <installed skill>/scripts/adaptive-route.py SAVED_MODE RISK [--fixed] [--thin] [--require STEM ...] [--accepted STEM ...] [--clean-plan] [--clean-review] [--qa-repair] [--critical-history] [--host-planned] [--engineer] [--settings FILE] [--operation inspect|probe|restore] [--worker-only STEM] [--host-stage STEM --context-id CONTEXT_ID] [--write-basis literal|reviewed]
```

- Pass `--settings` with the original project’s absolute `maw/settings.json` on every adaptive call, including resume. It validates worker profile shape and pins without launching anything. Preserve all task-level constraints via `--worker-only`; the helper does not read task overrides. For delegated work `worker_profile` identifies the Step 0.6 settings entry, **not** a resolved or authorized profile.
- Pass `--fixed` for the pinned chain, `--thin` for insufficient spec per Step 2 and `--require` for all mandatory stems (including optional stages needed to satisfy explicit guarantees). Omit empty lists. Pass `--accepted` only for the ordered, still-valid prefix of **whole** stages, once per stem, not per attempt. A spec copy is not a clarifier spawn. Include `premise-challenge` only after `PREMISE HOLDS` or a recorded operator resolution of `PREMISE SUSPECT`. Unanswered questions, unhandled negative verdicts and unresolved attempts take their own gate, not a forward transition. Keep a completed planning path even if the remaining code is local. For a partial implementation or repair, keep proved slices/groups in the checkpoint, not a whole-stage acceptance. Never drop a live dependency to make a prefix fit.
- Recover `--critical-history` if this task has ever reached critical risk (including a discovery inside a worker). Keep this floor on relaunch and on apparently local follow-up slices. Pass `--host-planned` whenever the retained planner result was authored by the host, even if the setting changes. If a critical escalation invalidates that plan, exclude the invalidated planner and dependent checkpoints from the accepted prefix, preserve their evidence and record why. Under the normal replan authority obtain a fresh independent plan and both reviews before proceeding. Reassess the premise as well if affected. Never relabel an old plan as independent.
- `--clean-plan` only after a valid R1 with positive primary verification, complete executable steps, no material change, open decision, unresolved claim, absence finding or remaining independent review question. A missing check or an unverified claim does not qualify. Omit the flag if the remaining reviewer would not satisfy the required profile diversity. For critical, pinned and plan-only paths R2 stays mandatory.
- `--clean-review` only after a valid `PASS` with complete coverage, an actual absence check, no `finding` rows, no issues requiring disposition (including assigned advisories), no outstanding repair or mandatory check for the fixer. PASS alone is insufficient. Never apply the exemption to a QA repair.
- A missing helper, nonzero exit, malformed JSON, inconsistent checkpoint or impossible requirement stops dispatch; reconcile facts, never fall back to a cheaper route. Use returned `mode` as `MODE` for all mode gates, spec/plan bindings and Step 0.6–0.7. `stages` is the current projection, **not** a queue. For `--operation` follow Operation readiness instead of the stage steps. Otherwise only `next` may run. Execute its normal Step 2–9 contract, including the Step 2 spec copy when required. Reuse an accepted spec; archive a superseded copy before replacing it. When a saved mode differs from the effective mode, label the effective mode separately for non-isolated workers; do not rewrite the spec. `wrap-up` only selects Step 10 after the actual final plan gate or independent QA verdict has been verified; the helper cannot approve work.
- Select check depth separately: `focused` for a narrow known boundary, `standard` for a normal path and its failure cases, `deep` for disputed or high-impact interactions. Give the worker that scope without prescribing an outcome. Depth changes exploration, **never** the resolved `(provider, model, effort)`, required coverage or evidence. Isolated roles receive no new task evidence or framing; keep their depth decision in the journal only. Preflight projected profiles and price/transfer approvals before Step 0.8; run the same checks before using any newly selected route. Do not move or reset an active task on failed supplemental preflight.

**Inputs and stops.** Use the usual spawn table with only these substitutions:

1. In effective `small-fix` use the existing no-plan inputs. In effective `full` only, if Step 5 is omitted, bind the final plan for all downstream reads, slicing and reviews to the exact accepted `PLAN_V2.md`, not an old `PLAN_FINAL.md`. Record its hash and provenance. Do not impersonate R2 or create a synthetic report. Before any plan amendment on that path, restore Step 5 as required, run it fresh on the preserved V2 and use its actual final plan. A changed design needs the normal planning and review chain.
2. If an initial Step 8 is omitted on a code path, send QA `Fixer: not_required` instead of a fix path. A later real QA repair produces a real fix report; archive only reports that exist and supply the actual repair report to fresh QA. Never emit a metrics row or a verdict for a skipped stage.
3. For every implementer and fixer assignment, including continuations, apply `Adaptive write gate: active` and the authorized boundaries; send both to any delegated writer. Require a check before the first product edit and before crossing a new boundary. A newly discovered unreviewed contract or wider effect stops the worker **before** that change. Validate `PLAN_BLOCKED` or `INCOMPLETE` normally. Treat a verified new safety boundary as a mandatory gate, not a transient failure: preserve partial changes without a completion commit, re-evaluate prerequisites and require the missing independent review before any authorized return. No automatic replan outside the existing triage authority and budget.
4. Verdict, permission, failure and retry rules take precedence over the helper. Finish the post-spawn lifecycle first; never accept a failed/partial stage to unlock a successor. For an authorized rerun invalidate that stage and dependent results, retain independent evidence, then recompute. For an authorized QA repair retain through code review, pass `--qa-repair` from the repair decision through fresh QA, and require a fresh worker fixer then fresh QA on the entire result. Never count the initial fix or first QA as the repair. Preserve that phase across a restart. A required unavailable environment is not a code defect. Use Operation readiness below before expensive dispatch and before parking. Follow Step 9 for an actual negative QA verdict. No automatic retry of an unchanged substantive blocker.

**Operation readiness (adaptive only).** Keep the task risk and mandatory independent checks separate from the risk of the next action. A diagnostic is not a new role. When no assignment is live, first check whether an already authorized, independent action can settle a specific uncertainty. Use the same route inputs plus exactly one `--operation` and no `--host-stage` or `--write-basis`. The result names the operation and the unchanged `pending` stage, not permission to implement. Never add an operation to `--accepted`, fabricate a completion, or charge a stage attempt. Record operation, scope, evidence, unchanged stage and budgets in `route.jsonl` under the lock. Recalculate the normal route afterwards.

- `inspect`: ordinary orchestrator reads of current code, artifacts and environment facts within scope, even under critical history. This does not require an author profile. No product or environment changes.
- `probe` / `restore`: engineer only, never on a fixed/plan-only route or in QA repair. Permit one bounded isolated experiment or restoration of previously approved conditions in an owned disposable setup, even for a critical parent. Require an explicit boundary, reversible cleanup, original control, expected observation and a stop condition. No live product changes, external effects, privileged actions, foreign processes, unapproved resources or modifications to acceptance tooling, data, thresholds, oracles or method. A new measurement protocol or a real benchmark rerun is **not** a diagnostic. Probes cannot substitute for independent evidence. Task and owner restrictions still win. Keep isolation: never supply a diagnostic conclusion to an isolated judge.
- `blocked_operation`: stop that operation; inspect alternatives that do not depend on it. `blocked_stage`: a mandatory prerequisite prevents the stage from completing. Preserve `INCOMPLETE`, check readiness and use only independent authorized work, never advance past it. `blocked_task`: no such work remains; report the missing fact and resume condition, then use the applicable pause or blocked transition. These are decision reasons, not folder states. Permission refusal, cancellation, owner gates, exhausted budgets, unresolved premise, terminal QA and existing failure rules take priority. Do not defer required blocked wrap-up or manufacture triage credit.
- Before an expensive spawn check the cheapest relevant readiness predicate once: e.g. requested vs actual dimensions, exclusive resource availability, process identity vs activity over the specified interval. Recheck inside the authorized measurement window; a precheck does not reserve a slot. Do not infer the cause of a failed check from correlation. One diagnostic per distinct question and unchanged input set; another requires new material evidence and remaining budget. If only waiting remains, use a host-supported bounded event notification for that condition or park. No polling by a model, synthetic retries or zero-work spawns. Readiness alone never grants another paid attempt.

**Ownership and resume.** `--resume TASK-NNN` requires one explicit ID, an existing `in_progress/` task and no queue or worktree override. Never auto-select it. Inspect the existing branch and `git worktree list --porcelain`, match the task's Branch and original repository, and bind `WORK_ROOT`, `WORK_ROOT_ABS`, `TASK_DIR` and `USE_WORKTREE` to the verified checkout. Require that branch already checked out, not main. The active worktree holds current stage artifacts; distinguish the local-only original or tracked start snapshot from a competing run. Verify both copies and reject divergent operator edits. Do not run Steps 0.5, 0.8 or 1 on resume: no move, checkout, cleanup, copy-in or recreation. Run the normal invocation, profile, system, preflight and overlay checks for that checkout using the pinned installation and original project settings; initialize only missing scaffolding. Keep Step 10 copy-back and persistence rules.

For any adaptive start or resume, verify no other owner, live worker or unaccounted external action before taking over. Require a quiescent handoff; unknown liveness is a stop, never a timeout-based takeover. After preflight and before the first board/checkout mutation, atomically create a new directory `maw-TASK-NNN.lock` inside the directory from `git rev-parse --path-format=absolute --git-common-dir` shared across worktrees (plain `mkdir`, not `-p`); store a unique run nonce inside by exclusive creation. On collision stop, never steal or clear a stale lock automatically. If a matching checkout has already moved to a terminal folder, never resume from an obsolete in_progress snapshot elsewhere. Recheck status, branch, inputs and ownership under the lock, before dispatch, on acceptance and before status changes. Initialize scaffolding or the journal only under this lock, in the verified task checkout.

- Fresh start: before Step 0.8 stop on a conflicting pre-existing branch or worktree. Never execute Step 1 stale removal in adaptive mode; create only absent targets without force.
- Retained blocked retry: require an explicit ID, matching checked-out branch and blocked folder, no queue conflict. Reuse the checkout as for resume, except move `blocked/` to `in_progress/` under Step 0.8 **in the retained checkout**. For a local-only worktree require matching blocked copies and empty destinations first, move both copies and reconcile the roadmap in the main tree. On a partial move stop and reconcile before dispatch. Never nest or overwrite task copies. If the required checkout or evidence is missing, stop for recovery, not a new Step 1.
- Release only this run's matching lock after all workers are joined and progress is recorded, including on a safe pause, before another selection. A lost owner or uncertain process state requires operator reconciliation.

**Evidence and history.** Before the first route calculation, including on reattachment, reconcile the original criteria, approvals, live branch/base, HEAD, dirty diff, unresolved attempts, `OPEN_DECISIONS.md`, metrics, current and archived reports. For legacy tasks reconstruct what can be proved. Neither a filename, an exit code nor a metrics row is acceptance. Bind each accepted result to its assigned scope, spec/plan version, code and relevant dependency hashes, checks, environment and evidence. Reuse only independently verified applicable results; recheck changed dependencies and invalidate their consumers, not unrelated work. If an earlier result must be revalidated, hold later evidence aside and restore it only after proving continued applicability. Never accept a stale report as a fresh spawn. Unknown side effects, ownership, budgets or contradictory evidence require reconciliation before a retry. Do not reissue an assignment that may still be running or whose result has not been recovered.

In the active task folder maintain an orchestrator-only append-only `route.jsonl` (UTF-8, one JSON object per line, normal task persistence even with shared memory off). Do not pass its path or contents to workers or change the `log.jsonl` contract. Include the neutral boundary `Do not access orchestrator routing or accounting records.` for every adaptive assignment, including isolated roles. Append a decision before dispatch and an outcome after validation; record skips, invalidations, stops and reuse. Include sequence, run nonce, stable scope ID independent of slice numbering, input digests, attempt, saved/effective mode, risk, accepted stages and evidence refs, next role/depth or stop, reason, and remaining budgets. Recover counters from this history and the original decision/attempt records across restarts. Reserve before rerun; replans consume the same two autonomous triages, never reset transport retries or the single QA repair by renaming a slice or starting another run. Reuse the original attempt numbering; close an interrupted intent only against its unique outcome. Before taking ownership keep the preview in memory only. If a write fails or the tail is ambiguous, stop rather than guessing. At wrap-up report actual stages, omissions and remaining gates.

#### Host engineering

This opt-in gives the **current session**, not a new subagent, a bounded author assignment. Do not select yourself as an independent judge. Work sequentially: finish or stop the assignment and return to orchestration before delegating again. Apply the following on **both** hosts.

**Decide before acting.** Use `--engineer` only for `orchestrator_role: "engineer"`. First calculate the normal next step without `--host-stage`. Default `executor=worker` means the regular spawn. When eligible below, prefer doing the next author assignment yourself: repeat the calculation with the same validated inputs and the context check below for that exact step. Only a matching `next` with `executor=host` on that `--host-stage` call selects in-session authorship. An error is a stop, not permission to drop a flag or refresh hashes. `wrap-up` never grants authorship. Keep all judges, including premise challenge, both plan reviews, code review and QA, as fresh workers. `Routing: fixed`, plan-only tasks and the entire QA repair round use workers only.

**Which work stays here:**

- Investigate within the authorized read scope before committing to a design. Locate real consumers, identify a falsifying observation and the cheapest check, and state what would increase risk. A search with no hits cannot establish that an interface is private. Do not feed your preferred explanation to the premise checker. No product edits during investigation or triage.
- For a proven `local` edit the host may implement only an exact approved literal change (e.g. display text in an existing value). Require positive evidence of its consumer and unchanged structure, keys, placeholders, markup, logic, tests and expected outputs used as oracles. Record the exact intended delta and a behavior check before editing. If not this narrow, use the normal worker for a proven local task or require `planner` for a reviewed host change. If a boundary is unknown, raise risk first.
- For ordinary planned work, after the isolated premise gate, write `PLAN.md` yourself when eligible. Include primary evidence, alternatives, a discriminating check, steps, rollback and stop conditions. Use the actual Planner contract, including research within allowed scope. On an authorized revision retain proved steps and explicitly revise what failed. Always send the plan to a fresh R1. Only implement against the independently reviewed result, never the draft. Prefer the same session for an initial focused fix after independent code review; reproduce the finding and verify the remedy, do not dismiss a finding by self-assessment. If the repair alters the approved approach, stop and reopen the affected gates. Keep code review and QA separate even on the literal path.
- For `critical` engineering tasks use workers for **all** stages. Operation readiness checks remain available to the host without lowering this floor. After premise clearance, before the independent planner starts, record a short candidate design, falsifier and constraints in the private-to-orchestration route decision only. No draft in worker inputs, shared evidence or log. After `PLAN.md`, compare predictions against primary evidence. Preserve the planner's report verbatim; route unresolved conflicts through the normal question/replanning gates. Do not prime either reviewer with the preferred answer. Require both reviews before product work. Do not invent a pre-plan prediction on resume.

**Eligibility and disclosure.** Before setup show a short projection for `planner`, `implementer` and `fixer`: host candidate, worker (give the specific constraint) or not scheduled/conditional. If every projected author must be delegated, say explicitly that engineer mode has no eligible host work. Disclose the actual host provider/model/effort, context sharing, cost and transfer boundaries. Recheck at each decision, including after resume. Pass `--worker-only STEM` once for **each** ineligible author on all helper calls; this restricts the executor, not the set of required roles. If a premise is overturned or the reviewed design changes materially, assign the disputed work to fresh workers, preserving the restriction in the journal through revalidation. A material redesign is critical.

**Profiles.** The opt-in selects the running session in place of *unconstrained worker defaults* only. An empty `agents.<name>` object inherits all fields. A `worker_fallback` entry is not a host constraint; exclude it from the following host eligibility checks. Keep Step 0.6 validation and preflight for projected workers. Use a worker instead if the task sets any applicable profile dimension (including a task-wide default), the stage has an explicit profile or launcher, a non-host route is selected, or a fresh/isolated author is required. Never override a user constraint, adopt an unavailable profile, assume model identity from a name, or bypass a failed preflight. Use trustworthy session metadata for actual host identity; if unknown, incompatible with review diversity, not approved for this data/cost, or unable to meet the role's tool and permission limits, do not select the host. A refusal or mandatory unmet gate still stops the run. Confirm premium, unpriced and transfer cases as in Step 0.6–0.65. Keep existing slice boundaries: delegate multi-slice implementations and grouped repairs to fresh workers, and hand off at a verified checkpoint if context or remaining budget cannot safely cover the next assignment. Do not change executor to evade a retry limit.

**Prepare the author assignment.** Under the task lock, after the worker preview and eligibility checks, load the following inputs read-only **for each** host `planner`, `implementer` or `fixer`. Do this yourself on both harnesses, even if this role ran earlier. Never substitute ambient instructions, a generated native variant, a previous summary or a worker's transcript. A diagnostic grants no author access.

1. Recheck the pinned installation and `SYSTEM_SHA256`. Generate a fresh private `CONTEXT_ID` for this assignment (`secrets.token_hex(16)`). In `WORK_ROOT_ABS`, use the pinned helper, with separate arguments and the actual normalized task ID. Start at page 1.
   ```text
   python -I "$SYSTEM_HELPER" host-page "$SYSTEM_SHA256" "$TASK_ID" "$STEM" "$CONTEXT_ID" "$PAGE" [--domain NAME ...]
   ```
2. Read **one complete page per tool result**, in order through the total on `MAW BEGIN i/total`. Allow at least 8192 output tokens when configurable. Each page carries at most 6144 UTF-8 bytes of one source. Read both halves as continuous text, including split lines. Join that page's three four-digit hex fragments from `MAW BEGIN`, `MAW MID`, `MAW END` in order into one 12-character string. Keep the ordered strings privately. On a gap, truncation warning or missing marker, reread that page with sufficient output space before acknowledging it. Never extract just the markers, compute them from disk, or acknowledge unseen text. If complete delivery cannot be verified, stop before author work.
3. Check the source sequence against the actual task and Step 0.7. Expect the installed `scripts/engineering_character.md` and raw `agents/<stem>.md`, then the worktree's `maw/project-context/README.md`, every `Domains:` module from the `task.md` header and only the matching `maw/project-context/agents/<stem>.md` if present. With no overlay and no declared domains only the first two apply. Missing required files stop admission. Read the catalog and apply all observable triggers. For each additional triggered domain pass a separate `--domain NAME` on every page and include it in `extra_domains`. If one becomes relevant later, stop before the affected work and repeat the complete read and admission with the expanded list. Reconcile any partial work under the normal recovery rules first.
4. Identify the assignment's scope and read its actual Step 2–9 artifacts, with the effective plan binding, Shared memory toggle and access, Step 0.7 precedence and stage-specific instructions including `Autonomous triage: enabled` when applicable. As orchestrator record the intent, attempt, profile, starting time, revision and input hashes. Keep page text, codes and context ID out of task files and user reports.
5. Confirm the same decision with `--host-stage STEM --context-id CONTEXT_ID`. Supply UTF-8 JSON on stdin. The planner supplies only `task` and `context`. Writers add `inputs` and `targets` as below. Use the original `SYSTEM_SHA256` and one string per page. The example uses placeholders.
   ```json
   {"task":"TASK-003","context":{"system_sha256":"<SYSTEM_SHA256>","extra_domains":[],"pages":["<page 1>","<page 2>","<...>"]}}
   ```
   Require a matching host decision and `context` summary. Check the returned source names and page count. Record those and the returned context SHA-256 in `route.jsonl`. A refusal or changed input stops admission for reconciliation. On resume, role change or lost context, discard old codes and repeat the read under a fresh ID before any eligible assignment. Never turn a context failure into a worker retry or a second author attempt.

**Role inputs.** Apply the loaded engineering block and role as local instructions for this assignment only. After admission, follow the role's leaf, scope and output rules until the assignment ends. Do not spawn, commit, edit workflow state, use wider host privileges or perform outward actions while acting as author. The planner is read-only except for its report and authorized evidence.

**Pre-write check (host implementer and fixer).** Apply `Adaptive write gate: active` to yourself. After admission finish the role preflight without product edits, then repeat the exact admission check with the same context ID, page codes and snapshot immediately before writing. Require an identical context summary. A failed preflight follows the role’s normal report and stop rules. Before the first product edit, bind the exact intended file set to the authorized scope, the current lock, branch, dirty diff and the evidence reviewed. For `small-fix` use `--write-basis literal`; for `full` use `--write-basis reviewed`. From `WORK_ROOT_ABS`, pass the frozen snapshot as UTF-8 JSON on stdin to the host-stage call, not as shell code. Shape (replace example digests with real lowercase SHA-256 of raw bytes):

```json
{"task":"TASK-003","context":{"system_sha256":"<SYSTEM_SHA256>","extra_domains":[],"pages":["<one code per page>"]},"inputs":{"task.md":"<sha256>","TASK_FINAL.md":"<sha256>","PLAN_V2.md":"<sha256>"},"targets":{"src/item.ts":"<sha256>","tests/new.ts":"absent"}}
```

`inputs` names the active task's artifacts: `task.md` always, plus `TASK_FINAL.md` and the accepted `PLAN_FINAL.md` (or `PLAN_V2.md` when R2 was omitted) for reviewed writes. Fixers also include `IMPL_SUMMARY.md` and `IMPL_REVIEW.md`. Use digests from acceptance, not freshly blessed replacements. `targets` maps every intended product path relative to the work root to its preimage digest, or `absent` only for a reviewed creation. Literal requires one existing file. Record the input and target digests in the intent before confirmation. The repeated check is read-only and part of the same attempt, not a second assignment. The author may not edit the intent. The helper checks names, prefix and file identities, **not** intent, diff semantics, permissions or lock ownership. Recheck the live boundary immediately before each write; stop on drift, a new target or an unreviewed consumer. Track your own edits separately from foreign changes. Check the actual diff against the authorized delta before completion. Preserve partial work and use the normal blocker/incomplete rules rather than expanding your own scope.

**Return to orchestration.** As orchestrator archive any prior report after admission but before starting the author work. The author creates a fresh report exclusively at the normal path; bind its digest to this attempt. A host assignment replaces only the spawn in Steps 3, 6 or 8. For the host implementer apply the same `Autonomous triage: enabled` requirement if set; there is no transient worker id to retain on `PLAN_BLOCKED`. In place of transport success and transcript harvest, require an uninterrupted host assignment with matching ownership, scope and inputs, actual checks and a current report. No native nonce, subagent ID, external capture, continuation or export of parent conversation. Recheck coverage and the ordinary stage artifact contract, including `stage-completion.sh` for both writers before commit or advancement. Apply the same question, blocker, failure and retry rules; an unresolved host intent on resume is not a completed stage. Record failed attempts too. Resume by evidence, not by inheriting authority from a previous host. Any permitted fresh retry uses a preflighted worker, not a second self-attempt. Keep log validation when enabled, metrics and history; record `executor=host` versus `worker` and the selected role. Fresh reviewers get only standard inputs, never the host's session, recommendation or self-awarded verdict.

### Step 0 — Pick a task

Set `QUEUE` for this invocation only if the user passed `--queue` or explicitly authorized processing the pending queue (not merely one task). Set `AUTONOMOUS` when `QUEUE` is set, the user passed `--autonomous`, or the user explicitly requested autonomous task execution. Neither is a fifth task mode or approval for any merge, push, spend, or permission escalation. Without either opt-in, use the existing single-task behavior. In queue mode, apply Queue continuation below to the first selection as well as later ones; a positional ID seeds only the first selection.

Apply Adaptive sequential routing entry first. For `--resume` use only its explicit resume lookup and ownership rules instead of the normal selection below; read the existing task in place and continue at the Mode read. Reject invalid combinations before any state change.

**If the user passed a task number or ID** (e.g. `/maw-execute-task 3`, `/maw-execute-task 003`, `/maw-execute-task TASK-003`): normalize it to `TASK-NNN` (zero-pad to 3 digits) and look for the matching folder in `maw/tasks/pending/`. If not found there, also check `maw/tasks/blocked/` — running `/maw-execute-task TASK-003` on a blocked task is a valid way to retry it. **Do not move it yet** — read it in place; the single move `blocked/ → in_progress/` happens at Step 0.8 like every other start. If the task exists in `in_progress/` or `done/`, refuse and report to the user. If the ID matches nothing, list available pending/blocked IDs and stop.

**Otherwise (no arg):** scan `maw/tasks/pending/` for task folders. Read each `task.md` to find priorities. Pick the highest-priority task (or the first one if priorities are equal).

If no pending tasks exist, report that to the user and stop.

**Do NOT move the folder yet.** The task stays in `pending/` (or `blocked/`, for a retry) until every pre-spawn check passes — Steps 0.5, 0.6, and 0.65 run against the task **in place**, so any failure (invalid mode, clamp violation, missing/unauthenticated provider) leaves the board untouched and nothing half-started gets committed. The move, its commit, and the roadmap reconcile all happen in Step 0.8.

**Read the `Mode:` field** from the task's `task.md` (in place). Store as `MODE`. If missing, default to `full`. Valid values: `full`, `small-fix`, `brainstorm`, `deep-research`. Any other value -> stop and report to the user.

Also read the `Type:` field — useful for agent context but does not affect pipeline shape. Read the optional `Domains:` line if present (comma-separated domain names) and store it as `DOMAINS` — Step 0.7 uses it to pre-inject project-context domain modules. Missing line → no pre-injected domains (the Step 0.7 catalog still covers self-load). Read the optional `Providers:` / `Models:` / `Effort:` lines now too — Step 0.6 consumes them.

With adaptive routing, apply One decision here before setup, previewing only during the invocation guard. On resume or verified reattachment, use the existing checkout rules instead of fresh setup. Reapply One decision at each stage boundary; the numbered steps below define the selected stage's behavior, not an instruction to dispatch a skipped or already accepted stage.

### Step 0.5 — Check worktree mode

**CLI override:** If the user invoked `/maw-execute-task --worktree`, set `USE_WORKTREE=true` and skip the rest of this step. If `/maw-execute-task --no-worktree`, set `USE_WORKTREE=false` and skip.

Read `maw/settings.json`. If the file does not exist or `worktree_mode` is missing:

1. Ask the user:
   ```
   How should the pipeline handle branching?
   1. Worktree (default) — create a git worktree for each task. Isolated from main, safe for parallel work.
   2. Branch only — checkout a feature branch directly, no worktree. Simpler, but blocks the main working tree.
   3. Ask each time — prompt before every task.
   ```
2. Save the answer to `maw/settings.json`:
   ```bash
   mkdir -p maw
   cat > maw/settings.json << 'EOF'
   {
     "worktree_mode": "always"
   }
   EOF
   ```
   (replace `"always"` with `"never"` or `"ask"` based on user's choice). If the file already exists with other keys — a user may pre-create it with only `shared_memory` or `runner_progress` — merge `worktree_mode` into it instead of overwriting.

If `worktree_mode` is `"ask"`, ask the user now:
```
Use worktree for this task, or branch only?
```

Store the effective choice for this run in a variable `USE_WORKTREE` (true/false). All subsequent steps use this variable.

### Step 0.6 — Resolve the per-agent profile (provider, model, effort)

**Local inventory (advisory).** If Python 3 and the installed `scripts/discover-providers.py` are available, run the helper once before resolution. It reads supported Bash and `.cmd` launchers in `~/.local/bin` without executing them, and reports declared defaults, unresolved fields and endpoint origins; it does not prove which model a request will hit. Do not copy the full inventory into any agent prompt or task artifact. Missing helper, Python, or launchers → continue normally. Read `provider_discovery` without writing it: translate a valid `bin_dir` to `--bin-dir` and a valid `launcher_globs` to repeated `--launcher-glob`; pass argv literally, never through an evaluated command. Warn and use the default for an invalid field; a failed inventory does not block dispatch. Only pass `--router-log <path>` if the user requested usage statistics; no transcript collection. The inventory never overrides a profile, invokes an unknown launcher, changes cost approval, or bypasses Step 0.65. If a desired route is not supported by the current dispatch contract, report it as unsupported rather than silently using the default binary. Prefer a different verified backend for review when explicit project/task profiles allow it; two aliases for the same backend are not diversity.

**First-run config.** Read `maw/settings.json`. If it has legacy v1 fields, migrate (see Settings). If `providers` is missing and there is nothing to migrate, ask the user once:

```
1. Model for pipeline agents?
   a. Sonnet (default) — all 9 agents on sonnet.
   b. Customize — sonnet by default, pick a different model for specific agents.
2. Effort level for pipeline agents?
   a. Medium (default) — real effort, no per-agent tuning.
   b. Customize — medium by default, raise/lower effort for specific agents.
```

For each "Customize", ask which agents and which value, then write schema-v2 `maw/settings.json`, preserving `worktree_mode` (read the existing file first, merge — do not clobber other fields). Asked only once — on later runs the fields are present and this prompt is skipped. (Providers beyond the host are never configured by interrogation — the user adds them to settings or task.md when they want them.)

**Per-task overrides.** `task.md` may carry optional header lines:

```
Providers: default=codex, premise-challenge=claude
Models: default=gpt-6-luna, code-reviewer=gpt-6.1-sol
Effort: code-reviewer=xhigh
```

Parse each line as comma-separated tokens: `default=<v>` (or a bare `<v>`) sets the task-wide value for that dimension; `<agent-name>=<v>` sets it for one agent. Missing line / missing token → no per-task value at that level. Unknown token syntax → stop and report.

**Worker-only fallback (adaptive engineer).** For delegation only, treat `worker_fallback.<stem>` as the settings profile in the algorithm below, including the launcher rules. Supported stems: `planner`, `implementer`, `fixer`. Require `provider` (`claude` or `codex`), `model`, `effort` and optionally an absolute Claude-compatible `launcher`. Reject overlapping `agents.<stem>` and `worker_fallback.<stem>` entries; never migrate or unpin existing profiles automatically. Task overrides still win and require a worker. Apply the effective provider, model and effort together, preserving the approved launcher; incompatible provider/launcher or task constraints are errors. Never use a worker profile to switch the host model, or a host assignment to avoid a failed preflight. Preflight projected delegated routes before Step 0.8, and newly required ones before dispatch. If native dispatch cannot realize the requested model or is forbidden, require an approved external route, never silently substitute. This is not failover after a refusal or provider error.

**Resolution algorithm (per agent). The profile is atomic — resolve provider first, then model/effort within that provider's scope:**

1. **Provider**: task.md per-agent > task.md task-wide > `settings.agents.<n>.provider` > `settings.default_provider` > host harness. (`"host"` resolves to the harness running this orchestrator.)
2. **Model and effort — explicit-wins-or-fails:**
   - A value is **explicit for this agent** if it came from task.md per-agent (`<agent>=v`) or `settings.agents.<n>`. An explicit value that is invalid for the resolved provider → **stop and report** the exact pair (e.g. "code-reviewer: model `opus` is not a codex model"). Never silently substitute.
   - A value is **inherited** if it came from task.md `default=` or a provider default. An inherited value invalid for the resolved provider → fall through to `providers.<p>.default_model` / `default_effort`, then to built-ins (`claude: sonnet/medium`, `codex: gpt-6.1-sol/medium`). A task-wide `Models: default=opus` therefore means "opus wherever the provider is claude" and does not break the one codex agent.
3. **Clamp** the resolved triple against the Provider capability catalog (see that section). Any violation → stop and report.

**Normative examples (truth table):**

| Situation | Result |
|---|---|
| zero-config, Claude Code host | every agent (claude, sonnet, medium) — same resolved profiles as v1 |
| zero-config, Codex host | every agent (codex, gpt-6.1-sol, medium) |
| `Providers: code-reviewer=codex`, nothing else | code-reviewer (codex, gpt-6.1-sol, medium); rest host defaults |
| `Providers: code-reviewer=codex` + `Models: default=opus` | code-reviewer (codex, gpt-6.1-sol, medium); rest (claude, opus, medium) |
| `Providers: code-reviewer=codex` + `Models: code-reviewer=opus` | HARD FAIL — explicit cross-provider contradiction |
| migrated legacy settings, no task lines | same resolved profiles as pre-migration |
| requested provider not installed/authenticated | preflight failure (Step 0.65), task never leaves `pending/` |
| `Models: qa=some-unknown-model` | clamp reject — unless `allow_unverified_profile: true` (pass through, warned, unretried) |

**Applying the resolved profile at every agent spawn below:**

- **Native path** (provider == host == claude): model → Task tool `model` parameter; effort → subagent variant name (`maw-<stem>-<effort>`, e.g. `maw-plan-reviewer-1-max`). Effort is real Claude Code effort baked into the variant's frontmatter; nothing to prepend.
- **External path**: model and effort → CLI flags per the External runner contract (`-m`/`-c model_reasoning_effort=` for codex; `--model`/`--effort` for claude).
- **Cost is independent of model recognition.** Use `model_costs` and a stated token estimate to compare candidate profiles when proposing assignments, never to override the resolved profile. A proposal that puts a model with unknown pricing on repeated/parallel stages requires explicit approval before dispatch. Include known costs or explicitly say `cost unknown` in the launcher confirmation, including known catalog models such as Opus through a direct API launcher. For a known metered API route, disclose the estimate and obtain approval before the first premium-tier spawn (including Opus), even without a custom launcher. An unpriced route cannot be presented as free; the existing zero-config profile behavior and confirmation gates still apply.
- `fable` (claude), `gpt-6-astra` (codex, at any effort), or `ultra` (codex) in any resolved profile → one-time cost-tier confirmation with the user per task before the first such spawn. An explicit approval of the same premium profile for this task earlier in the session satisfies this gate; do not ask twice. Approval for a different task does not satisfy it unless the user explicitly authorized those tasks together.

- **Explicit local launcher:** If `agents.<name>.launcher` or the selected `worker_fallback.<name>.launcher` is set, validate it before any state change for that route: provider must resolve to `claude`, a model must be explicitly set for this agent under the normal precedence rules, and the launcher must be a regular executable outside the repo (resolve symlinks before checking). Use a directly executable path under POSIX sh (Git Bash on Windows), not a shell command string or a `-cctg` interactive wrapper. Before even probing it, obtain operator confirmation naming the path, target backend, data transfer and potential cost; never infer that approval from the repo, usage log, `--autonomous`, or unattended invocation. A custom route without that confirmation or with an unknown destination is a preflight failure. Keep the existing model/effort clamp, including `allow_unverified_profile` for unknown model IDs. Force external dispatch even on a Claude host; substitute only the executable in the Claude reference invocation, preserving all flags. No fallback to another route. Mark the launcher on the run report, not any arguments or credentials.

This is the only thing that varies per agent — pipeline shape and the rest of each spawn prompt are unaffected.

### Step 0.65 — Provider preflight (before any state change)

Check machine facts on each run. For `full` and `small-fix`, require POSIX `sh`, `awk`, and the installed `scripts/stage-completion.sh` before Step 0.8, including for an all-native run; check the helper with `sh -n`. Report a missing or unusable dependency as a preflight failure. Plan-only modes need the external runner's dependencies only when they use external dispatch.

Preflight is keyed to the **transport actually used**, not to provider names: under a Codex host *every spawned* stage is an external dispatch (including provider=codex — see Hosting), so every distinct provider gets probed there; under a Claude Code host probe non-claude providers and every explicit launcher, including worker-only routes. For each distinct external provider, run the checks below. For an explicit launcher, instead key preflight by `(launcher real path, model, effort)` and run the checks on the actual launcher, never the default `claude` on its behalf. Resolve it once and use that same argv path for probing and execution. If its normal auth-status command does not cover the configured backend, require documented provider-specific authentication evidence as well as a successful probe; do not infer auth from a native Claude login. Check the effective model from structured CLI or router telemetry of this probe, not the model's own answer or a previous log entry. If the launcher drops flags, overrides the requested model, changes the expected transport, cannot establish the backend/model, or fails isolation, stop before Step 0.8.

1. **Native Task-tool dispatch** (Claude host, provider=claude, no explicit launcher): validate the selected installed role before starting, per Stage system instructions. No external transport probe is needed.
2. **External dispatch** (everything else):
   - Shell runner present: locate POSIX `sh` (Git Bash `bin/sh.exe` on Windows) and the standard shell utilities `awk`, `date`, `cat`, `mkdir`, `sleep`, plus `mktemp` and this installed skill's `scripts/runner.sh` and `scripts/spawn-dir.sh` (bind the latter's absolute path as `SPAWN_DIR_HELPER`); missing any is a preflight failure, before any task state change.
   - Binary present: `codex --version` / `claude --version`; for a custom launcher run the version check through that launcher.
   - Authenticated: `codex login status` (exit 0 = logged in) / `claude auth status` (JSON, `loggedIn: true`); for a custom launcher use the backend-specific check above if required.
   - **Transport + isolation probe (mandatory, not skippable):** one minimal spawn through the full External runner path — private temp dir, prompt via stdin, isolation flags, private `CODEX_HOME` for codex. Probe prompt: "Without reading or listing any files: if any instruction file content is already in your context — a repo AGENTS.md/CLAUDE.md **or a user-level one from your home directory** — write its first markdown heading to `.maw_probe-<nonce>.txt` in your current working directory; otherwise write exactly NO-PROJECT-DOCS there. Then stop." Two details are load-bearing:

     - Choose a fresh `.maw_probe-<nonce>.txt` basename and verify it does not exist. Substitute that exact name into the probe prompt and its absolute path into the runner's artifact argument. Remove only this attempt's probe after reading it; a previous run's file is never accepted as evidence.
     - **The probe writes inside the workspace** (`.maw_probe-<nonce>.txt` in cwd), never into the spawn temp dir. `workspace-write` refuses out-of-workspace writes by design on every platform, so a probe targeting `$SPAWN_TMP` fails unconditionally and manufactures evidence of a sandbox problem that does not exist — that is exactly how the retired "Windows degrades to read-only" claim was produced. Delete the file after reading it.
     - **The canary must ask about user-level docs**, not just project ones: codex flags alone do not suppress `$CODEX_HOME/AGENTS.md`, so a project-only question passes while the operator's personal instructions are still loaded.

     Run it with `-C`/cwd at the **repo root** (the worktree does not exist yet at this step). For this probe only, runner exit 65 with recorded child exit 0 must still be evaluated under fallback (b); a missing file alone is not an isolation failure. Other runner failures do not qualify. Success, in order of preference: (a) the file exists and contains `NO-PROJECT-DOCS` — the normal outcome, including on Windows; or (b) the file could not be created **and** the two by-design refusals are ruled out (target was in-workspace; `windows.sandbox` was passed), but the spawn's final message contains exactly `NO-PROJECT-DOCS` — isolation is proven against a genuinely read-only environment and this provider's stages run in **materialization mode** on this host (record `ok (materialized)` in metrics outcomes). Clause (b) is the rare path, not the expected one. Any other outcome — the canary quotes project or user docs, or `NO-PROJECT-DOCS` appears nowhere — is a fatal preflight failure (cross-provider dispatch does not run). **On a write refusal, report the diagnosis, not a verdict:** state which of the two by-design rules was checked and quote the child's stderr; the tell is in its second half — `rejected by user approval settings` points at configuration, not at a removed sandbox. Note that project trust (`[projects.*] trust_level`) does not gate writes and adding trust entries is not a fix. This single probe validates transport mechanics (child process, stdin encoding, flags accepted, filesystem access) **and** the ambient-context isolation canary, per machine, before the board is touched. Probe tokens are discarded; log one line.

   - **Shell capability (external Claude only, when required):** key the probe also by resolved permission mode, effective tool restrictions and sandbox boundary. Use the same approved executable, backend/model, flags and containment as the worker. Extend the isolation prompt above: before stopping, invoke Bash once to run an innocuous, in-scope command (e.g. `printf '%s\n' MAW-BASH-<nonce>`); do not run project scripts during preflight. Check the effective permission mode in structured harness/launcher telemetry and match the actual Bash call to its successful tool result with the expected output in `events.jsonl`. A write, echoed marker in final text, or successful process exit does not prove shell access. Missing evidence, a mode override, or a permission refusal fails preflight before Step 0.8; no materialization or escalation for this check. Do not reuse a file-only probe or give Explorer Bash to run this check. A passing canary proves Bash can run, not that every command is allowed: if the real build/test is denied, report the command and denial as a permission blocker, not a test failure or pass.

**Auth & data policy (v1).** While checking auth, also *identify the auth mode* (codex: `codex login status` output names it — ChatGPT plan vs API key; claude: `claude auth status` JSON `authMethod`). Policy: **local interactive runs** (a human present at this session) — either auth mode is acceptable; **unattended runs** (guard disabled, CI, scheduled) — API-key auth only for external providers, per both vendors' documented automation guidance; unknown/undocumented combination → fail closed and tell the user why. On the first cross-provider spawn of a task, disclose once: "stage X will send task content (and project-context overlay) to <provider> under <auth mode>". **Data dimension:** what crosses to the second provider is the spawn prompt (task, plan/review artifacts, PCTX overlay) plus whatever the agent reads from the repo — for a private repo that is private code under the second vendor's retention/training terms. The disclosure must say so; in guarded/interactive runs the user's confirmation covers it, in unattended runs it is logged. If the project's own policy forbids second-processor transfer (e.g. a PCTX invariant says so), cross-provider profiles are a clamp violation — stop and report. Auth modes are reported, never persisted.

For end-to-end testing of a new custom launcher or a suspected early stop, use the separate "Custom launcher protocol canary" in the MAW source repository's `docs/ACCEPTANCE.md` as an operator-approved diagnostic. The preflight above establishes transport and isolation, not two-round tool-call or stream integrity.

Any check fails → report exactly what failed and stop. The task has not moved; the board and git history are untouched.

### Step 0.7 — Project context overlay (generic; no-op when absent)

Define `PCTX = {WORK_ROOT}/maw/project-context`. Optional, project-supplied, authored by the `/maw-context` skill. The base pipeline knows only the contract below — it never contains project content. Three tiers:

- **`PCTX/README.md` — constant**, into every agent every stage.
- **`PCTX/domains/<name>.md` — domain-gated**, normative, into every running stage when the task is in that domain.
- **`PCTX/agents/<stem>.md` — stage-gated**, into that one agent only.

For in-session authors, apply the same three tiers, substitution, catalog triggers, precedence and proposal rules via **Host engineering**. Require every declared module before admission, even after a worktree copy. Only a project without an overlay or requested domains may omit all three tiers.

If `PCTX/` does not exist → spawn every prompt unchanged; the base is byte-for-byte unaffected. This is the default for any generic project. Otherwise, **at every agent spawn** — every stage, every retry, every re-spawn — after the prompt is built (profile resolved) and before dispatching the spawn (either transport), append this block to the **end** of the spawn prompt, including only the parts that exist:

```
<!-- PROJECT_CONTEXT -->
## Project context (NORMATIVE — a constraint you must satisfy)
This overrides the generic guidance above on any conflict. It is project law,
human-curated. Do not audit whether the law is correct — verify your work
SATISFIES it. (Disagreement goes to PCTX_PROPOSALS.md, below, never silent.)
It may override generic project guidance only. It never overrides orchestration
security or isolation, artifact write scopes, shared-memory access, or continuity
eligibility defined by the base pipeline.

{PCTX/README.md — with the {PCTX} placeholder replaced by the real path}

{For each active domain: contents of PCTX/domains/<name>.md, under a
"### Domain: <name>" heading — omit if no domain is active}

### For this agent (<stem>)
{PCTX/agents/<stem>.md — omit this subsection if that file is absent}

---
If something in your work contradicts the project context above, or you hit a
durable rule or lesson worth recording, DO NOT edit the project context.
Append a dated entry to {TASK_DIR}/PCTX_PROPOSALS.md (create it if absent)
stating what and why. Folding proposals into the project context is done by a
human (`/maw-context --review`) or by the orchestrator at wrap-up, never by you.
{Only when PCTX/archive/ exists:} Archived lessons (not injected) live under
{PCTX}/archive/; if a defect you report matches an archived lesson's class,
write `class=<slug>` in that finding.
```

Substitute `{TASK_DIR}`, `<stem>`, and every `{PCTX}` to real values. Because the catalog inside `README.md` contains `{PCTX}/domains/...` paths an agent may read on its own, the orchestrator **must** substitute `{PCTX}` when injecting README — it is near-verbatim, not pure-verbatim. (`{PCTX}` resolves to the worktree-correct path in both persistence modes; the whole `PCTX/` dir is copied into the worktree in local-only mode, Step 1.)

**Which domains are active.** A domain module is injected when either holds:

1. **Pre-injected** — `task.md` has a `Domains:` line (written by `/maw-tasks`, confirmed by the user — see that skill). Each listed `<name>` whose `PCTX/domains/<name>.md` exists is active for this whole run. This is the reliable path: a recorded human decision, not an execute-time guess.
2. **Self-loaded** — the `## Domain catalog` in `README.md` (always injected, since README is constant) lists `trigger → {PCTX}/domains/<name>.md` with observable triggers and a HARD RULE telling the agent to read the mapped module from disk before working any part that matches a trigger. This is the recall safety net for a task that wanders into a domain `task.md` did not declare. The agent self-loads; you do not predict it.

You are not asked to guess domains from prose. Pre-inject only what `task.md Domains:` declares; the catalog covers the rest.

**Precedence (generic; same lattice as model/effort in Step 0.6):** `task.md` inline override > project context > base/agent default for project guidance. Project context never overrides orchestration security or isolation, artifact write scopes, Shared memory access, or continuity eligibility. The injected header states this boundary so it is visible, not silent.

This is the only project-specific seam: conditional reads plus one append plus `{PCTX}` substitution. Agent bodies are never modified for project specifics.

`PCTX/archive/` and `PCTX/.sleep-state` are never injected.

**Overlay helper.** `PCTX_SLEEP` is resolved like `RUNNER`: the absolute path of `scripts/pctx-sleep.sh` next to this installed SKILL.md, invoked as `sh "$PCTX_SLEEP" <subcommand> ...` (subcommands and exit codes: maw-context Step 3b).

**Overflow detector (report-only).** Once per run, before Step 0.8, against `maw/project-context` at the repo root (the worktree does not exist yet, and the repo-root overlay is authoritative in both modes): if it exists, export `MAW_PCTX_DOMAIN_MAX` / `MAW_PCTX_TOTAL_MAX` from settings when set, and run `check`. On exit 10 print one line `pctx: overflow pending since <last_pass from .sleep-state, or never>`, adding `untagged=<n>` when `untagged` reports a non-zero count. It never writes. It catches a Step 10 wrap-up that an earlier run skipped.

### Step 0.8 — Move the task to in_progress (first state change)

Everything above passed. In adaptive mode acquire and verify ownership first; follow the reattachment exception for a retained checkout. For a new start:

```bash
TASK_ID="TASK-001"  # replace with actual ID; source dir is pending/ or blocked/ (retry)
mkdir -p maw/tasks/in_progress
mv "maw/tasks/pending/$TASK_ID" "maw/tasks/in_progress/$TASK_ID"   # or maw/tasks/blocked/$TASK_ID
```

(PowerShell host: `New-Item -ItemType Directory -Force maw\tasks\in_progress; Move-Item -LiteralPath "maw\tasks\pending\$TASK_ID" "maw\tasks\in_progress\$TASK_ID"`.)

**Roadmap reconcile.** If `maw/ROADMAP.md` exists: check it against the `## Dependencies` sections of the remaining `maw/tasks/pending/` task.md files (`task.md` is source of truth; regenerate on disagreement — never edit a task.md to match the graph), and drop the task just moved out of the pending graph. If it does not exist, skip — it is optional and maintained by `/maw-tasks`.

**If `maw/` is NOT in `.gitignore`** (git-tracked mode):
```bash
git add maw/ && git commit -m "task: start $TASK_ID"
```

**If `maw/` IS in `.gitignore`** (local-only mode): skip the commit — files are not tracked.

### Step 1 — Create branch (and worktree if enabled)

Read the `Branch:` field from the task's `task.md` to get the branch name (e.g. `feature/add-rate-limiting`).

**If `USE_WORKTREE` is true (worktree mode):** In adaptive mode skip the two removal commands below, even on a retry. Reattachment skips this entire step.

```bash
TASK_ID="TASK-001"           # replace with actual ID
BRANCH="feature/add-rate-limiting"  # from task.md Branch: field
WORKTREE_DIR=$(echo $BRANCH | tr '/' '-')  # feature-add-rate-limiting
WORK_ROOT=".worktrees/$WORKTREE_DIR"

# Before removing a stale task worktree, apply the in_progress form of the
# pre-worktree-removal transcript rescue below if that task directory exists.
git worktree remove --force $WORK_ROOT 2>/dev/null || true
git branch -D $BRANCH 2>/dev/null || true
git worktree add $WORK_ROOT -b $BRANCH
```

**If local-only mode** (`maw/` IS in `.gitignore`): `maw/` is gitignored, so the freshly-added worktree does **not** contain it. Copy the task folder and the project-context overlay (if present) into the worktree, or every agent — and the Step 0.7 overlay — will silently see nothing:

```bash
mkdir -p $WORK_ROOT/maw/tasks/in_progress
cp -r maw/tasks/in_progress/$TASK_ID $WORK_ROOT/maw/tasks/in_progress/
[ -d maw/project-context ] && cp -r maw/project-context $WORK_ROOT/maw/
[ -f maw/ROADMAP.md ] && cp maw/ROADMAP.md $WORK_ROOT/maw/
```

**If git-tracked mode** (`maw/` NOT in `.gitignore`): nothing to copy — both are already in the checkout.

All subsequent agents work exclusively inside `$WORK_ROOT/`. They must not touch the main branch.

The task folder is available at `$WORK_ROOT/maw/tasks/in_progress/$TASK_ID/` — this is where all artifacts are written. Create `metrics.md` there now (see the Metrics ledger section), then, unless `shared_memory` is `false`, create the Shared memory scaffolding before any agent is spawned. In local-only mode do this after the copy-in above. Initialization is idempotent: create only missing files/directories; never truncate `log.jsonl`, delete scratch, or replace an existing transcript. Use BOM-free UTF-8 for `log.jsonl`, exact `transcripts/.gitignore` content from Shared memory, and the listed binary/dump patterns for `scratch/.gitignore`.

Define shorthands for prompts:
- `TASK_DIR=maw/tasks/in_progress/$TASK_ID`
- `WORK_ROOT=.worktrees/$WORKTREE_DIR`
- `WORK_ROOT_ABS=$(cd "$WORK_ROOT" && pwd)` — canonical absolute form; external spawns use this for `-C`/cwd and for all paths in their prompts (PowerShell: `(Resolve-Path $WORK_ROOT).Path`)

**If `USE_WORKTREE` is false (branch-only mode):**

```bash
TASK_ID="TASK-001"           # replace with actual ID
BRANCH="feature/add-rate-limiting"  # from task.md Branch: field

git checkout -b $BRANCH
```

All subsequent agents work in the repo root directory. They must not push to main.

The task folder is available at `maw/tasks/in_progress/$TASK_ID/` — this is where all artifacts are written. Create `metrics.md` there now (see the Metrics ledger section), then, unless `shared_memory` is `false`, create the Shared memory scaffolding before any agent is spawned. Initialization is idempotent: create only missing files/directories; never truncate `log.jsonl`, delete scratch, or replace an existing transcript. Use BOM-free UTF-8 for `log.jsonl`, exact `transcripts/.gitignore` content from Shared memory, and the listed binary/dump patterns for `scratch/.gitignore`.

Define shorthands for prompts:
- `TASK_DIR=maw/tasks/in_progress/$TASK_ID`
- `WORK_ROOT=.` (repo root)
- `WORK_ROOT_ABS=$(pwd)` — external spawns use the absolute form (PowerShell: `(Get-Location).Path`)

---

**From this point forward, all paths in agent prompts use `{WORK_ROOT}` and `{TASK_DIR}`.** In worktree mode `WORK_ROOT` is `.worktrees/{WORKTREE_DIR}`, in branch-only mode it is `.` (the repo root).

This scaffolding runs in every mode, including `small-fix`, `brainstorm`, and `deep-research`; it also upgrades an in-flight task from an older MAW version on the next orchestrator touch.

### Step 2 — Clarifier agent (conditional)

**Mode gate:** skip this step entirely if `MODE` is `small-fix` or `deep-research`. In `small-fix`, `task.md` IS the spec and is used directly by the Implementer. In `deep-research`, the Planner works directly from `task.md` without a clarification pass.

For `full` and `brainstorm`: spawn only if the task description is thin (no acceptance criteria, no technical context, ambiguous scope) or Adaptive sequential routing explicitly requires the clarifier. Otherwise skip.

Spawn `clarifier`: `subagent_type=maw-clarifier-<effort>` (effort/model resolved per Step 0.6), `prompt` built per "How to build a spawn prompt" — path header + full Shared memory block + inline `task.md` as "Task:". Use the Shared memory post-spawn lifecycle. You do not read the agent body.

**After agent finishes:** read `{WORK_ROOT}/{TASK_DIR}/TASK_FINAL.md`. If it contains a non-empty `## Open questions` section — use Autonomous blocker triage when enabled; otherwise present those questions to the user, wait for answers, then append them under `### Resolved questions` and remove the `## Open questions` section. (The clarifier is a subagent and cannot ask the user directly — relaying its questions is the orchestrator's job, same pattern as Step 3.)

On adaptive resume retain a still-valid `TASK_FINAL.md` instead of performing the copy below. Otherwise, if the clarifier is skipped **for any reason** — the thin-check pass in `full`/`brainstorm` **or the mode gate in `deep-research`** — write `{WORK_ROOT}/{TASK_DIR}/TASK_FINAL.md` with the original task content yourself. Downstream stages (both plan reviewers, planner question relay) reference `TASK_FINAL.md`; it must exist in every mode that reaches them. (`small-fix` needs no `TASK_FINAL.md`: its pipeline uses `task.md` as the spec throughout and never runs the plan reviewers.)

### Step 2.5 — Premise challenge (isolated; conditional)

**Mode gate:** skip if `MODE` is `small-fix` (scope is contained, no planning stage — the premise risk is low and is covered later by the repro discipline). Runs in `full`, `brainstorm`, `deep-research`. Runs **before** the planner on purpose: a rotten premise must be caught before any planning is spent on it.

Why this exists: every later stage verifies the *solution within the premise* and inherits the premise's lineage (task.md → TASK_FINAL → plan → reviews). Nothing else attacks the premise itself. This is the one isolated check that does, and the only thing that historically catches a wrong premise is a concrete counter-example from outside the lineage.

Spawn `premise-challenge`: `subagent_type=maw-premise-challenge-<effort>` (effort/model per Step 0.6), `prompt` built per the table — path header + reduced/write-only Shared memory block + inline the premise source as "Task — the premise under audit:". **Pass it only** the premise source (`TASK_FINAL.md` if it exists, else `task.md`), scratch, append-only log destination, and working/repo paths — **never** a transcript path, log-read permission, your own root-cause writeup, a summary, the plan, or any reviewer note. Use the Shared memory post-spawn lifecycle. The agent investigates primary sources (code at `file:line`, an executable result it runs, the raw failing artifact) itself; isolation from the lineage is the whole point. The isolated body defines its evidence-based premise audit; use the bounded inputs above.

**After agent finishes:** read `{WORK_ROOT}/{TASK_DIR}/PREMISE_CHALLENGE.md`.

- Verdict `PREMISE HOLDS` → proceed to Step 3.
- Verdict `PREMISE SUSPECT` → **treat exactly like a FAIL verdict** (see Rules): pause, surface `PREMISE_CHALLENGE.md` to the user verbatim, wait for instructions. Do not spawn the planner. The premise, not the plan, is what is in question — the user decides whether to amend `task.md`/`TASK_FINAL.md` and re-run, or override.

### Step 3 — Planner agent

**Mode gate:** skip if `MODE` is `small-fix`.

**Source file:**
- `full` or `brainstorm`: `TASK_FINAL.md`
- `deep-research`: `task.md` directly

For `executor=host`, follow Host engineering instead of the spawn below, then apply the same downstream gates. Otherwise spawn `planner`: `subagent_type=maw-planner-<effort>` (effort/model per Step 0.6), `prompt` built per the table — path header + full Shared memory block + inline the task source as "Task:". Use the Shared memory post-spawn lifecycle. For `deep-research` mode, prepend the **Deep-research directive** from the spawn-prompt section above (it lives in this SKILL.md now, not in the agent body).

**After agent finishes:** read `{WORK_ROOT}/{TASK_DIR}/PLAN.md`. If "Open questions" is non-empty — use Autonomous blocker triage when enabled; otherwise present to user, wait for answers, append to `TASK_FINAL.md` under `### Resolved questions`.

### Step 4 — Plan reviewer 1

**Mode gate:** skip if `MODE` is `small-fix`.

Spawn `plan-reviewer-1`: `subagent_type=maw-plan-reviewer-1-<effort>` (effort/model per Step 0.6), `prompt` built per the table — path header + reduced/write-only Shared memory block + the paths of `TASK_FINAL.md` (task spec) and `PLAN.md` (plan to review). It receives scratch and log append only: no transcript path and no log read. Use the Shared memory post-spawn lifecycle. These artifacts are referenced as paths, not inlined — the agent body has the mandatory-read discipline and loads them from disk itself. For `deep-research` mode, prepend the **Deep-research review directive** from the spawn-prompt section above.

### Step 5 — Plan reviewer 2 (final plan)

**Mode gate:** skip if `MODE` is `small-fix`. In adaptive `full`, omit only when One decision excludes Step 5; apply its final-plan binding.

Spawn `plan-reviewer-2`: `subagent_type=maw-plan-reviewer-2-<effort>` (effort/model per Step 0.6), `prompt` built per the table — path header + reduced/write-only Shared memory block + the paths of `TASK_FINAL.md` (task spec) and `PLAN_V2.md` (plan to review). It receives scratch and log append only: no transcript path and no log read. Use the Shared memory post-spawn lifecycle. The artifacts are referenced as paths, not inlined — the agent body loads them from disk itself. For `deep-research` mode, prepend the **Deep-research review directive** from the spawn-prompt section above.

**After agent finishes (`full` or `brainstorm`):** A non-empty `## Open questions` in `PLAN_FINAL.md` blocks only if it names a specific step, mandatory criterion, primary evidence, and a decision needed from the operator because no in-scope correction works. Do not start implementation or wrap up an unresolved plan as complete. For a qualifying question, use Autonomous blocker triage when enabled; otherwise surface the question, record the answer under `### Resolved questions` in `TASK_FINAL.md`, and run Step 5 fresh (or start again at Step 3 if the answer changes the task materially). If a question is only advice or lacks the required chain, do not relay it to the operator; ask a fresh reviewer once to remove or substantiate it. If that still leaves no executable plan, report the invalid artifact via the existing failure flow, not as a product question. In `deep-research`, open research questions are not an execution gate.

### Autonomous blocker triage (orchestrator only)

Apply only when `AUTONOMOUS` is set. Before relaying a valid `PLAN_BLOCKED` or stage `FAIL`, a potential blocking question under Steps 2, 3 or 5, or a terminal `NEEDS_FIXES` / `REJECT` (after the existing repair rule, if applicable), the orchestrator must do the following. Artifact validation and execution failures still use their own failure flow. Never triage `PREMISE SUSPECT`, permission refusals, cancellation or approvals into workarounds.

1. Read the actual blocker, current spec/plan, and primary evidence at the referenced revision or in the current worktree. Reproduce the smallest supported check when necessary and authorized. A stage summary or the orchestrator's own guess is not evidence. The orchestrator owns the diagnosis; if its context is already about 300k tokens or larger, it may use one fresh, joined, read-only helper per task for primary pointers only, with the same isolation boundaries as Explorer (never pass isolated-stage lineage to it). Verify its pointers yourself.
2. Classify the result:
   - **Answerable in scope:** primary evidence identifies a concrete correction or factual answer and the approved scope, acceptance criteria, and permission gates stay intact. Record the evidence, correction, and rejected alternative. Before continuing, preserve any plan version being amended under the next unused `.prev-<n>.md` name. Amend only the affected instructions in `PLAN_FINAL.md` for a plan blocker, or append a factual clarification to the task-local `TASK_FINAL.md` when relevant; never rewrite user-owned `task.md`. In `small-fix`, pass the factual clarification with its evidence as a retry note and leave `task.md` unchanged. The orchestrator never edits product code during triage. If resolving the blocker requires a materially different technical design inside the same approved product scope, route back through the normal planning and review stages before implementation, not directly to the implementer. Any previously implemented code must be accounted for before a replan; never discard it to make the new plan fit.
   - **Requires the operator:** only escalate a concrete decision about money, secrets/authorization, destructive or outward-facing actions, or product ambiguity that cannot be answered from the approved artifacts. Preserve existing approval gates. A real QA defect without a permitted repair path, an unavailable required environment, missing evidence, or an unchanged blocker already tried is **unresolved**: report what is missing and park it, not a made-up product question. Do not waive a check, reopen the repair budget, or declare `SHIP` to avoid a stop.
3. For an answerable blocker, append `Triage <n>/2` to `OPEN_DECISIONS.md` with the stage, source artifact, primary evidence, correction and alternative. Then rerun the blocking stage (or the required planning stages) through normal artifact archival, freshness and metrics. Give the rerun the verified answer through its normal spec/plan inputs or a scoped factual note. If the rerun will replace the file carrying the answer, preserve that file and pass only the answer and primary evidence separately. Never override an isolated role's input restrictions to do this. Only an implementer with a real amended plan and unchanged profile is eligible for the existing native `PLAN_BLOCKED` continuity; all judging roles rerun fresh. A QA rerun after the repair round requires newly available primary evidence that answers the blocker, not another fixer pass or the same inputs. A rerun's actual verdict governs; never translate `FAIL` or `PLAN_BLOCKED` to success yourself.
4. Allow at most two such recovery attempts per task; recover the counter from `OPEN_DECISIONS.md` across relaunches. Count before a rerun, not after. For a third qualifying blocker, stop and surface the evidence and both prior attempts to the operator; no third retry or automatic queue advance on this escalation. If the task is terminally blocked without an operator decision, use the existing blocked transition and preserve artifacts; in queue mode a separately eligible task may proceed as specified below.

### Step 6 — Implementer agent

**Mode gate:** skip if `MODE` is `brainstorm` or `deep-research`. Jump to Step 10.

For `executor=host`, follow Host engineering instead of the spawn below, then apply the same downstream gates. Otherwise spawn `implementer`: `subagent_type=maw-implementer-<effort>` (effort/model per Step 0.6), `prompt` built per the table — path header + full Shared memory block + inline the spec as "Task:" and the plan as "Implementation plan:". Use the Shared memory post-spawn lifecycle. For `small-fix` mode, follow the small-fix row in the spawn-prompt table above (spec = `task.md`, plan = the small-fix fallback text). A long plan is implemented in slices, one fresh implementer per slice (see Cost discipline); the code reviewer and QA still run once over the whole diff.

For every implementer spawn in `AUTONOMOUS`, add `Autonomous triage: enabled` to the dynamic prompt. Validate the structured blocker before any Step 6 or slice-level branch. Never treat a malformed blocker as success or count it against the triage allowance.

**After the assignment finishes:** read `{WORK_ROOT}/{TASK_DIR}/IMPL_SUMMARY.md`. If it contains a valid `Verdict: PLAN_BLOCKED` for this invocation and slice, use Autonomous blocker triage when enabled; otherwise **treat exactly like a FAIL verdict**: pause, surface `IMPL_SUMMARY.md` to the user verbatim, wait for instructions. Retain the resolved profile, archive mapping and any transient worker id while paused. If the user amends `PLAN_FINAL.md` and requests a re-run, or autonomous triage produces an eligible amendment, apply Shared memory's continuity rule; if planning restarts or the profile changes, spawn fresh. Do **not** spawn the code-reviewer. The plan, not the code, is what is in question — the user decides whether to amend `PLAN_FINAL.md`, restart planning, or override. This is the implementer's pre-flight escape hatch for catching a broken-presupposition plan before wrong code materializes.

### Step 7 — Code reviewer (read-only)

**Mode gate:** skip if `MODE` is `brainstorm` or `deep-research`.

Spawn `code-reviewer`: `subagent_type=maw-code-reviewer-<effort>` (effort/model per Step 0.6), `prompt` built per the table — path header + full Shared memory block + the paths of the spec, `PLAN_FINAL.md`, and `IMPL_SUMMARY.md` (referenced as paths, loaded by the agent itself). Use the Shared memory post-spawn lifecycle. For `small-fix` mode, follow the small-fix row in the table: omit the plan line, spec = `task.md`.

### Step 8 — Implementation fixer

**Mode gate:** skip if `MODE` is `brainstorm` or `deep-research`. For adaptive code runs omit only when One decision excludes Step 8; never omit a scheduled QA repair.

For `executor=host`, follow Host engineering instead of the spawn below, then apply the same downstream gates. Otherwise spawn `fixer`: `subagent_type=maw-fixer-<effort>` (effort/model per Step 0.6), `prompt` built per the table — path header + full Shared memory block + inline the spec as "Task:", plus the paths of `PLAN_FINAL.md` and `IMPL_REVIEW.md` (loaded by the agent itself; the plan is a path, not inlined, because a fixer acts on review findings and reads only the plan sections they touch). Use the Shared memory post-spawn lifecycle. For `small-fix` mode, follow the small-fix row: spec = `task.md`, no plan path, the small-fix fallback text inlined.

### Step 9 — QA agent

**Mode gate:** skip if `MODE` is `brainstorm` or `deep-research`.

Use the adaptive plan binding and fixer omission rules when applicable to the inputs below.

Spawn `qa`: `subagent_type=maw-qa-<effort>` (effort/model per Step 0.6), `prompt` built per the table — path header + full Shared memory block + the paths of the spec, `PLAN_FINAL.md`, `IMPL_SUMMARY.md`, `IMPL_REVIEW.md`, and `FIX_SUMMARY.md` (referenced as paths, loaded by the agent itself). Use the Shared memory post-spawn lifecycle. For `small-fix` mode, follow the small-fix row: omit the plan line, spec = `task.md`.

**Bounded autonomous repair.** Only if `AUTONOMOUS` is set and the first valid QA report says `NEEDS_FIXES` with evidenced, in-scope P0/P1 blockers and no required criterion marked `blocked-environment`: run one fresh Step 8 fixer and one fresh Step 9 QA. Hand the fixer the full prior QA report, ask it to address the blockers together, and keep the original spec and acceptance tests. Always archive the prior `QA_REPORT.md` before fresh QA; archive `FIX_SUMMARY.md` before the repair fixer unless the initial fixer was explicitly omitted. Use the next unused `.prev-<n>.md` names. Preserve any stale files under the normal pre-spawn archival rule. Give the new QA the prior QA report as a regression list, not as evidence; QA still tests independently over the whole resulting diff. Track both spawns normally, including freshness, metrics, and existing execution-failure handling. Record the repair round in `OPEN_DECISIONS.md`.

A required `blocked-environment` check goes straight to the normal blocked wrap-up with its missing prerequisite reported, even if the same report also has a code defect. Do not repair a `REJECT`, treat incomplete QA as `SHIP`, weaken criteria, or consume another repair round. Wrap up with the latest valid QA verdict; on a failed repair spawn, follow the existing spawn-failure flow instead. Existing premise, plan, approval, and permission gates still apply.

After the last scheduled QA run, route any remaining non-`SHIP` verdict through Autonomous blocker triage when enabled, before moving the folder in Step 10. For blocked-environment, finish the blocked transition unless the missing prerequisite is already restored and independently verified; do not spend a fixer round on it.

### Step 10 — Wrap up

**First, regardless of mode or verdict:** append the per-provider `**SUBTOTAL**` rows and the final `**TOTAL**` row to `{WORK_ROOT}/{TASK_DIR}/metrics.md` (see the Metrics ledger section) before the status-move commands below, so the totals land in the same commit as the final status move.

**Also regardless of mode or verdict:** if `{WORK_ROOT}/{TASK_DIR}/OPEN_DECISIONS.md` exists, surface it in your final report — every entry verbatim, not a summary. These are the calls you made instead of stopping to ask (see Turn discipline); wrap-up is where the user gets to overrule them, and an entry the user never sees is the same as never having recorded it. Absent file → nothing to surface, which is the normal case for a task with no judgement calls.

**Also regardless of mode or verdict, if a project-context overlay exists:** run the **PCTX wrap-up** (contract: maw-context Step 3b).

- Variables:
  - `PCTX_CODE_ROOT = $WORK_ROOT_ABS`. Every `refs` / `holder` / `restore` / `validate` code check uses it.
  - `PCTX_TARGET` is `$WORK_ROOT/maw/project-context` in git-tracked mode and `<repo root>/maw/project-context` in local-only mode (the same directory in branch-only mode).
  - `TASK_FOLDER_FINAL` is the task folder at its final status location in the authoritative tree.
  - `PCTX_GIT` is `git -C "$WORK_ROOT"`.
- When it runs:
  - In the plan-only gate: between item 2 (move) and item 3 (commit).
  - In the SHIP branch: after the `done/` move and before the git-tracked status commit.
  - In the NEEDS_FIXES/REJECT branch: after the `blocked/` move.
  - In local-only + worktree mode: always **after** the copy-back below.
- **`pctx_fold: "auto"` and the task went to `done/`:** export `MAW_PCTX_DOMAIN_MAX` / `MAW_PCTX_TOTAL_MAX` from settings, then:
  1. S0: `U=$(sh "$PCTX_SLEEP" untagged "$PCTX_TARGET")` (prints `untagged=<n>`). Local-only: `cp -r "$PCTX_TARGET" "$TASK_FOLDER_FINAL/pctx-before"`. Git-tracked: HEAD is S0.
  2. `sh "$PCTX_SLEEP" restore "$PCTX_TARGET" "$PCTX_CODE_ROOT" "$TASK_FOLDER_FINAL"`. Fold the task's proposals (maw-context Step 3b items 2-3), then `sh "$PCTX_SLEEP" validate "$PCTX_TARGET" "$PCTX_CODE_ROOT"` plus the maw-context Step 4 checks.
  3. Fold failure: revert to S0 (git-tracked: `$PCTX_GIT checkout -- maw/project-context && $PCTX_GIT clean -fdq -- maw/project-context`; local-only: replace `$PCTX_TARGET` with a copy of `pctx-before/`). Do not mark proposals. Report `pctx: reverted (fold validate failed: <first violation>)` and stop the wrap-up here.
  4. Fold success: mark the proposals `RESOLVED`. Git-tracked with overlay changes: `$PCTX_GIT add maw/project-context && $PCTX_GIT commit -m "pctx: fold ($TASK_ID)"`.
  5. `sh "$PCTX_SLEEP" check "$PCTX_TARGET"`. Exit 10: `S1=$(mktemp -d)`, `cp -r "$PCTX_TARGET/." "$S1/"`, then run the migration pass (U > 0) or the consolidation pass (U = 0) per maw-context Step 3b item 6, then its checks (`migrate-check "$S1" "$PCTX_TARGET"` + `validate` for migration; `validate` + Step 4 checks for consolidation).
  6. Pass failure: revert to S1 (git-tracked: the same checkout/clean as in item 3, which lands on the fold commit; local-only: replace `$PCTX_TARGET` with a copy of `$S1`). Pass success, git-tracked: `$PCTX_GIT add maw/project-context && $PCTX_GIT commit -m "pctx: migrate tags ($TASK_ID)"` (or `"pctx: sleep pass ($TASK_ID)"`), then `$PCTX_GIT format-patch -1 --stdout HEAD > "$TASK_FOLDER_FINAL/pctx-pass.patch"`. Remove `$S1`.
  7. `sh "$PCTX_SLEEP" state "$PCTX_TARGET" "$TASK_ID" "<report line>"` writes `.sleep-state`. In git-tracked mode it rides the next commit: the status commit `git add maw/` picks it up together with the `RESOLVED` marks and `pctx-pass.patch`.
- **`manual`, or the task went to `blocked/`:** run `check`, `untagged` and `restore --dry-run`. Write nothing.
- Report line, exactly one, in the final report. Pick the form that applies:
  - `pctx: folded=F archived=A merged=M restored=R cleaned=C`
  - `pctx: migrated tagged=T folded=F restored=R archived=0 merged=0 cleaned=0 (consolidation from next pass)`
  - `pctx: reverted (<fold|migrate|sleep> validate failed: <first violation>) folded=F`
  - `pctx: error (<cmd> exit <n>), overlay unchanged`
  - `pctx: overflow <file>=<n>/<limit>[, untagged=U run /maw-context --migrate first], run /maw-context --review; restore suggestions=<n>`
  - `pctx: ok`
- No overlay → no line and no script call. Script missing → `pctx: error (pctx-sleep.sh missing), overlay unchanged`.
- The pass reads only the overlay, `PCTX_PROPOSALS.md`, `IMPL_REVIEW.md` and `QA_REPORT.md`, never scratch, log or transcripts, so `shared_memory: false` does not affect it. `pctx-before/` (local-only) and `pctx-pass.patch` (git-tracked, only after a pass) ride with the task folder.

**Also regardless of mode or verdict:** if `maw/ROADMAP.md` exists, regenerate it after the status move from the remaining `maw/tasks/pending/` task.md `## Dependencies` sections (same generation rule as `/maw-tasks` Step 5). This task has now left `in_progress/`, so its pending dependents must be re-derived — a `blocked by` whose blocker is now in `done/` is satisfied and that edge drops; one whose blocker went to `blocked/` stays, annotated. This is the symmetric counterpart to the Step 0 reconcile (Step 0 handles `pending→in_progress`, this handles `in_progress→done|blocked`). In git-tracked mode include it in the same status-move commit (`git add maw/`). If `maw/ROADMAP.md` does not exist, skip.

**Local-only + worktree rule (applies to every status move below, and to the failure flow's `blocked/` move).** In local-only mode the worktree's `maw/` is a **copy** (Step 1); the main tree's ignored `maw/` is authoritative. Moving only the worktree copy would strand the original in `in_progress/` and lose all artifacts when the worktree is removed. So after moving the task folder inside the worktree, sync back to the main tree before any cleanup:

```bash
# from the repo root; STATUS is done|blocked
mkdir -p "maw/tasks/$STATUS"
cp -r "$WORK_ROOT/maw/tasks/$STATUS/$TASK_ID" "maw/tasks/$STATUS/$TASK_ID"
rm -rf "maw/tasks/in_progress/$TASK_ID"
```
(PowerShell: `New-Item -ItemType Directory -Force "maw\tasks\$Status"; Copy-Item -Recurse -LiteralPath "$WorkRoot\maw\tasks\$Status\$TaskId" "maw\tasks\$Status\"; Remove-Item -Recurse -Force "maw\tasks\in_progress\$TaskId"`.)

**Roadmap in local-only + worktree:** never copy `ROADMAP.md` back from the worktree — the worktree has no `pending/` tasks (Step 1 copies only the active task), so a graph regenerated there would be built from nothing and would clobber the real one. Regenerate the roadmap **in the main tree, after the copy-back**, from the main tree's `maw/tasks/pending/` — that is where the authoritative pending set lives.

Git-tracked mode needs none of this copy-back — the tracked status move is committed on the branch and arrives via merge. In branch-only + git-tracked mode, ignored `transcripts/` remains in the same task folder through the `mv`. Branch-only mode has no worktree to rescue. Local-only `cp -r` copies ignored files too, so `transcripts/`, `scratch/`, and `log.jsonl` already travel back. Transcript retention is unlimited in v1; nothing prunes the archives, so `done/` grows over time.

**Pre-worktree-removal transcript rescue (git-tracked + worktree only).** This is one status-aware invariant for every path that removes a task worktree, including Step 1 stale-worktree cleanup, SHIP merge cleanup, and blocked/failure cleanup. Immediately before `git worktree remove`, determine whether the task is under `in_progress/`, `done/`, or `blocked/` inside the worktree, create that matching task directory in the main tree, and copy/merge only `transcripts/` without overwriting an existing archive. Step 1 uses `in_progress`; wrap-up uses `done` or `blocked`. If the task directory or its transcript directory does not exist, there is nothing to rescue. Then remove the worktree. The rescue is required because ignored transcripts do not travel through a commit or squash merge and `git worktree remove --force` deletes ignored files.

POSIX, from the repository root with `STATUS=in_progress|done|blocked`:

```sh
mkdir -p "maw/tasks/$STATUS/$TASK_ID/transcripts"
cp -rn "$WORK_ROOT/maw/tasks/$STATUS/$TASK_ID/transcripts/." \
       "maw/tasks/$STATUS/$TASK_ID/transcripts/"
```

PowerShell 5.1, from the repository root:

```powershell
$Src  = "$WorkRoot\maw\tasks\$Status\$TaskId\transcripts"
$Dest = "maw\tasks\$Status\$TaskId\transcripts"
New-Item -ItemType Directory -Force $Dest | Out-Null
# No -Force and no wildcard with -LiteralPath: copy file by file and skip names already present.
Get-ChildItem -LiteralPath $Src -File -Recurse | ForEach-Object {
  $Relative = $_.FullName.Substring($Src.Length).TrimStart('\')
  $Target = Join-Path $Dest $Relative
  $TargetDir = Split-Path -Parent $Target
  New-Item -ItemType Directory -Force $TargetDir | Out-Null
  if (-not (Test-Path -LiteralPath $Target)) { Copy-Item -LiteralPath $_.FullName $Target }
}
```

**Mode gate for plan-only modes:** if `MODE` is `brainstorm` or `deep-research`:

1. Verify `{WORK_ROOT}/{TASK_DIR}/PLAN_FINAL.md` exists. If not, something went wrong — report to the user and stop.
2. Move the task folder to `done/`:
   ```bash
   cd $WORK_ROOT
   mkdir -p maw/tasks/done
   mv maw/tasks/in_progress/$TASK_ID maw/tasks/done/$TASK_ID
   ```
3. **If git-tracked mode:**
   ```bash
   git add maw/ && git commit -m "task: finalize $TASK_ID ($MODE)"
   ```
4. Report to the user: mode, task ID, one-line summary of PLAN_FINAL.md, list of artifacts (`TASK_FINAL.md` if present, `PREMISE_CHALLENGE.md` unless small-fix, `PLAN.md`, `PLAN_V2.md`, `PLAN_FINAL.md`).
5. Do NOT offer to merge — nothing was implemented. No branch merge is applicable unless the user explicitly asks (e.g. to keep the plan artifacts on main).
6. Stop here, or, if `QUEUE` is set, apply Queue continuation.

**Otherwise (`full` or `small-fix`):**

1. Read `{WORK_ROOT}/{TASK_DIR}/QA_REPORT.md`. Get the verdict.

2. If verdict is **SHIP**:
   - Move the task folder to `done/` inside the worktree:
     ```bash
     cd $WORK_ROOT
     mkdir -p maw/tasks/done
     mv maw/tasks/in_progress/$TASK_ID maw/tasks/done/$TASK_ID
     ```
   - **If git-tracked mode** (maw/ not in .gitignore):
     ```bash
     git add maw/ && git commit -m "task: complete $TASK_ID"
     ```
   - Report to the user with verdict + one-line summary + artifact list.
   - If `QUEUE` is set, add this task and its branch to the ready-to-merge list and use Queue continuation. Otherwise ask if they want to merge:
     - **Worktree mode:** `git checkout main && git merge --squash $BRANCH && git commit`, then apply the pre-worktree-removal transcript rescue above before cleanup: `git worktree remove --force $WORK_ROOT && git branch -D $BRANCH`
     - **Branch-only mode:** `git checkout main && git merge --squash $BRANCH && git commit && git branch -D $BRANCH`

3. If verdict is **NEEDS_FIXES** or **REJECT**:
   - Move the task folder to `blocked/` inside the worktree:
     ```bash
     cd $WORK_ROOT
     mkdir -p maw/tasks/blocked
     mv maw/tasks/in_progress/$TASK_ID maw/tasks/blocked/$TASK_ID
     ```
   - **If git-tracked mode** (maw/ not in .gitignore):
     ```bash
     git add maw/ && git commit -m "task: block $TASK_ID — QA issues"
     ```
   - List the blocking issues. Normally ask the user how to proceed. If `QUEUE` is set and this is a terminally blocked task with no outstanding operator decision or exhausted-triage escalation, preserve its branch/worktree and use Queue continuation. Do not retry the same blocked task or merge, delete branches, or bypass a confirmation to advance the queue.

---

### Queue continuation (`QUEUE` only)

- Before the first selection record the intended base branch and original repo root. Keep an invocation-local list of visited IDs, outcomes and ready-to-merge branches. At each selection use fresh `task.md` dependency declarations, not the derived roadmap. Among unvisited `pending/` tasks with verified hard prerequisites choose by the existing priority rule. An explicit seed may retry a blocked task once, but may not bypass hard prerequisites. Blocked, pending, missing, ambiguous or cyclic prerequisites do not qualify. A `SHIP` branch that is still unmerged **does not** satisfy a code dependency: verify the prerequisite change is available on the base, including for previously `done/` tasks. Do not infer this from status alone or stack branches to bypass merge approval.
- Before Step 0.8, stop on a conflicting pre-existing task branch/worktree rather than using Step 1's stale-branch removal commands during a queue. When a task reaches a normal terminal state (including plan-only `done/` or a blocked task with no unresolved operator decision), complete its Step 10 bookkeeping, including copy-back where required. For terminal failures reached by triage or execution failure, use the existing blocked move and applicable failure bookkeeping before considering the next task. Base and previous task outputs must not bleed into each other: use a separate worktree or safely return to the recorded base in branch-only mode, without force, stash, deletion or carrying uncommitted changes. If this is not possible, stop and report. Start the next eligible task at Step 0 in the same turn; rerun its own normal setup and approvals. Do not reuse the original positional ID, stage state, profiles or triage count for another ID.
- Stop on no eligible tasks, an unresolved operator decision (including `PREMISE SUSPECT` or triage exhaustion), permission refusal, cancellation, or insufficient remaining explicit/host budget. Do not start a task when you cannot verify it fits the remaining binding budget. Keep any paused task and its artifacts available for the established resume path; do not mark it `done/` or start another task while an escalation is pending.
- On every queue stop, report visited outcomes, pending tasks skipped and why, stop reason, and **one** ready-to-merge list (task ID, branch and head SHA). Do not ask for or execute individual merges mid-queue. The list is an offer, not consent to merge; normal explicit confirmation for merge, push and deletion is unchanged. For a model-invoked queue show the queue scope and cost estimate at the Invocation guard; the guard's one-auto-run limit applies to the whole invocation, not to an additional queue started later.

## Metrics ledger

Every task folder carries a `metrics.md` next to `task.md`: `{WORK_ROOT}/{TASK_DIR}/metrics.md`. It is a pure accounting artifact — it is **never** substituted into any agent prompt, so agents do not see it. It rides with the task folder through every status move and, in git-tracked mode, is committed by the existing `git add maw/` at each transition (no extra commit logic).

**Create it once**, right after the task folder is in place in `in_progress/` (Step 1), before the first spawn:

```markdown
# Metrics — TASK-NNN

| # | Step | Agent | Provider | Model | Effort | Outcome | Tool uses | In-tok | Out-tok | Total-tok | Duration | Fresh-in | Cache-read |
|---|------|-------|----------|-------|--------|---------|-----------|--------|---------|-----------|----------|----------|------------|
```

**Host assignments only:** append one row per attempt with the actual profile, `<stem> (host)` in Agent, measured assignment duration, outcome and any reliably isolated usage (otherwise `n/a`). Never charge the whole parent session, invent a spawn, or flag a missing child transcript. Include these rows in duration and usage accounting but list the host assignment count separately from spawns in the TOTAL Agent cell.

**After every agent spawn or continuation completes** — every agent, every step, every retry or re-spawn, both transports — append one row: incrementing `#`, step number, agent name (suffix `(retry)` / `(re-spawn N)` when applicable), resolved provider/model/effort, a short outcome (a verdict like `PASS`/`SHIP`/`PREMISE HOLDS`/`PLAN_BLOCKED`, or `ok` / `no-output` / `timeout` / `spawn-fail(exit=N)`), then the numeric columns per transport. A continuation adds `(continued #N)` to the Agent cell, where `N` is the metrics row number of the prior attempt for that stage—never an agent id. Existing attempt markers remain, so a cell can read `implementer (retry, continued #6)`. Outcome cells may suffix `transcript:missing`, `log:malformed=N`, or `log:unvalidated`.

- After terminal completion, run `python3 -I "<installed skill>/scripts/stage-metrics.py" FORMAT "<attempt.jsonl>"` locally (Windows: `py -3 -I` or Python 3 as `python -I`). Pass a file path, not its contents. Select by **wire format**, not model: native subagent JSONL → `claude-native`; fresh external Claude or Claude-compatible launcher stream-json → `claude-stream`; fresh one-shot `codex exec --json` → `codex-exec`. No transcript is sent to a model. Parse the single JSON object; never echo capture lines into the ledger or diagnostics.
- Native: use the exact matched source from Native Claude harvest. For a continuation add `--previous "<prior archive>"` **before** replacing that archive: it must match the prefix byte for byte. Without a verified attempt boundary never charge the whole history to a continuation. With shared memory off skip native transcript lookup; the external path can still parse its private capture before deletion.
- On the external private capture pass `--runner-clock` before cleanup to read the runner's UTC `started`/`finished` records. Pass `--duration-ms N` when you have a more precise measured wall time for this attempt (native completion trailer or host clock). Otherwise the helper uses Claude result duration or the native event span; label an `event_span` duration as approximate. Format milliseconds as `Xm Ys`. Native usage trailers may supply missing per-attempt duration and tool count; a trailer-only `total_tokens` may be recorded as `trailer total` in Outcome, not summed as transcript `Total-tok` (different accounting). Never reuse a session-wide trailer for a continuation.
- Map `tool_calls`, `input_tokens`, `output_tokens`, `total_tokens`, `fresh_input_tokens` and `cache_read_tokens` to the corresponding columns. `In-tok = Fresh-in + Cache-read`; fresh means not served from cache, **including cache writes**. `cache_write_tokens`, when reported, is a subset of fresh, not another addend. Codex tool counts are distinct observable action items, not lifecycle events. On a truncated/interrupted attempt, label any surviving numbers `observed only`. Missing field (`null`), unreadable/ambiguous capture, or unavailable Python → `n/a` for unavailable fields, never zero or an estimate. Keep the row and normal verdict flow. For an existing old-format ledger, keep its header and append `fresh-in=N; cache-read=N` to Outcome instead of altering prior rows.

One spawn = one row; nothing is overwritten. Any field you cannot parse → `n/a`, never a guess, never a blocked pipeline.

**Absence counts.** For `plan-reviewer-1`, `plan-reviewer-2`, `code-reviewer`, and `qa` rows, suffix the Outcome with the counts from the artifact's `## Absence check` table: `absence F found / E empty`. For `plan-reviewer-2` and `fixer` rows, also suffix the counts from `## Absence outcomes`, naming only non-zero outcomes: `outcomes 2 confirmed, 1 disputed-with-evidence`. Count `escaped_from` values other than `—` as `escaped N`. A missing table → `absence:missing`. These counts are accounting only: they never change a verdict, trigger a retry, or block the pipeline. Example Outcome cell: `NEEDS_WORK; absence 1 found / 1 empty; escaped 1`.

Worked continuation example:

```markdown
| 7 | 6 | implementer (retry, continued #6) | claude | opus | high | ok; log:malformed=1 | 19 | 47000 | 1231 | 48231 | 8m 14s | 7000 | 40000 |
```

Never substitute transcript or log content into this ledger; `metrics.md` remains accounting only and agents never see it.

**At wrap-up (Step 10), before the final status move**, append one `**SUBTOTAL <provider>**` row per provider used (sums of that provider's In/Out/Total-tok, Fresh-in, Cache-read and Tool uses; mark incomplete columns `n/a` rather than counting missing values as zero) and one final `**TOTAL**` row containing only: spawn count in the Agent column (e.g. `10 spawns / 9 agents`, plus a separate count of host assignments if any), summed Tool uses, and summed Duration. **Do not sum token counts across providers** — different tokenizers are different currencies; the per-provider subtotals are the accounting.

## Independent verification

Build prompts around the artifact, approved task, and primary evidence. The bodies define what each role verifies; the orchestrator supplies the bounded inputs rather than predicting the artifact's quality or the number of findings. The artifact starts as claims to test. Change plans or code only for verified issues within the role's authority; document unresolved concerns separately from confirmed findings.

Solution reviewers work within the premise they receive. Step 2.5 tests the premise itself with primary evidence and isolated inputs; keep that separate from the solution review. For all reviews, preserve the role's evidence requirements, severity rubric, and verdict gates.

---

## Context propagation to subagents

**Invariant (verified in this harness):** a Task-spawned named subagent starts with a fresh conversation and no parent conversation history, but the native path does receive the loaded `CLAUDE.md` hierarchy, memory, and a git-status snapshot. The parent's artifacts, PCTX overlay, and conversation still do not reach it automatically, and `@`-imports do not transitively carry the task-specific material a stage needs. Put dynamic inputs in the spawn prompt or give explicit disk paths.

This is why the Step 0.7 overlay exists at all, and why it must be inlined rather than referenced. It also imposes discipline whenever the project overlay *points* at a doc/lesson/notebook instead of pasting it:

1. **Make normative docs reachable explicitly.** Do not write only "follow CLAUDE.md"—ambient project conventions are not a substitute for the task's curated stage inputs. Either inline the relevant rules, or give an explicit instruction to `Read <path> fully before acting`. For tight-budget review stages (plan reviewers, code reviewer, fixer, QA), inline-quote the 3–10 most relevant rules instead of "Read fully".
2. **Inline relevant lessons surgically.** If the overlay points at a lessons file / project notebook and a specific entry applies to *this task's risk area*, inline those 1–3 sentences under a "Lessons from prior work" heading in the spawn prompt. Never paste the whole notebook — that drowns signal and burns budget. Relevance is your judgement as orchestrator (you have the full picture); this is curation, not enforcement.
3. **Quote concrete `file:line` references** instead of "look at the existing patterns".

**Anti-patterns:** "follow CLAUDE.md" as a substitute for task-specific inputs; "you know the codebase" (fresh conversation); trusting `@`-imports to carry task artifacts or PCTX; dumping an entire notebook into every spawn (overload).

**External spawns have the same property, enforced differently:** the child CLI runs with ambient-context discovery disabled (isolation flags **and**, for codex, the private `CODEX_HOME` — both are in the External runner contract, and the flags alone are not enough), so it too sees only its body + the spawn prompt string + what it reads from disk itself. The inline-context discipline above applies identically to both transports.

**Future-mode alternatives (not used by default, noted for consumers).** Per-subagent `memory:` frontmatter (Claude Code v2.1.33+) gives a named subagent its own persistent MEMORY.md — a per-stage silo, not shared. Fork mode (`CLAUDE_CODE_FORK_SUBAGENT=1`, experimental) makes a subagent inherit the full parent conversation including `CLAUDE.md` — at the cost of context isolation. MAW stays on the inline-context-in-spawn-prompt pattern until one of these matures or Issue #27661 ships native propagation. Project-specific paths and excerpts always live in the `PCTX` overlay, never in this base file.

---

## Rules for the orchestrator

- **Product implementation belongs to the assigned workers or an explicitly admitted Host engineering writer.** The orchestrator owns dispatch, artifacts and workflow edits expressly authorized here, including Step 10 PCTX wrap-up and task-local fact/plan amendments under Autonomous blocker triage.
- **Code commits are the orchestrator's responsibility.** After an implementer, implementer slice, or fixer assignment passes the completion contract, commit its uncommitted product changes on the task branch before the next spawn. Stage only those changes, separate from the task artifacts' own `task:` commits. An incomplete or blocked assignment leaves its work available for the applicable recovery path, not as a completed stage commit.
- Each spawned agent is fresh by default; subagent continuity exists only for the two same-goal cases defined in Shared memory. Only in-session Host engineering assignments share the parent context. No parent conversation history is sent to workers.
- Every spawn uses the full resolved profile `(provider, model, effort)` from Step 0.6 (task.md beats settings.json) and the transport from the Dispatch rule. Native path: `model` parameter + `subagent_type=maw-<stem>-<effort>`. External path: the runner contract's flags. Never spawn without a resolved, clamped profile.
- After every spawn attempt or completed continuation, run the Shared memory post-spawn lifecycle and append a row to `metrics.md`. No attempt is exempt—clarifier, reviewers, QA, retries, re-spawns, continuations, and failures all get a row.
- Before host authorship, use the Host engineering page check. Before every spawn (either transport), apply the Step 0.7 project-context overlay (no-op if `PCTX/` is absent), substituting `{PCTX}` to the real path. Pre-inject domain modules per `task.md Domains:`; never guess domains from prose — the constant catalog is the self-load net. Never bake project specifics into the agent bodies — the overlay is the only seam. Never let a pipeline agent write into `PCTX/`; agents only append proposals to the task-local `PCTX_PROPOSALS.md`.
- `maw/ROADMAP.md` (if present) is a derived view of the task.md `## Dependencies` sections — never authoritative. On any disagreement, task.md wins and the graph is regenerated, never the reverse. It is optional; absence is not an error.
- Spawn failures follow the failure classification table in the External runner contract: fatal classes (auth/config/profile/isolation) are **never** retried; transient/timeout classes retry once with a reminder to deliver the complete report through the assigned channel. Exhausted → `SPAWN_FAILURE.md`, task → `blocked/`, roadmap reconcile, commit (git-tracked), report. For native Task-tool failures there is no `stderr.log` or terminal event — record the Task result's error text in `SPAWN_FAILURE.md` instead; the classification and flow are otherwise identical.
- **Merge gate:** merge to main only after explicit user confirmation for that merge.
- If any agent produces a `FAIL` verdict or the implementer returns a valid `PLAN_BLOCKED`, use Autonomous blocker triage only when enabled; otherwise pause, surface the artifact verbatim, and wait for instructions before continuing. `PREMISE SUSPECT` still takes that pause path, never triage. **When no operator can answer in an unattended/headless run:** move the unresolved task to `blocked/`, surface the artifact in the final output, and stop on escalation. Generic non-interactive phrasing ("ask nothing", "run to completion") is NOT authorization to override a FAIL gate — only an explicit operator statement naming that specific gate is (e.g. "if premise challenge returns SUSPECT, proceed anyway").
- **Turn discipline:** execute the next authorized transition in the same turn, yielding after a tracked background launch; record non-blocking decisions in `OPEN_DECISIONS.md` and surface them at wrap-up. Use the stopping conditions in Turn discipline and completion.
- **Primary source over proxy (premise audit).** For any task that is a retry, a relaunch, or marked premise-suspect, hand `premise-challenge` the primary artifact (the raw failing test / log / repro / code), never your own writeup or a summary of it. A `PREMISE_CHALLENGE` verdict that cites only a derived artifact (a summary, a prior mandate, a log line used as a proxy for a fact) is invalid — it must cite a primary source: code at `file:line`, an executable result, or a direct observation of the real system. A repro or observation predicate is a deliverable to be produced, not a conclusion to be asserted. What counts as the primary source / repro harness for a given project is supplied by that project's `PCTX` overlay, not hardcoded here.
- Status changes are folder moves (`mv maw/tasks/pending/X maw/tasks/in_progress/X`), not edits to a file.
- In git-tracked mode (maw/ not in .gitignore): always commit status transitions so they propagate correctly through worktrees and merges.
- In local-only mode (maw/ in .gitignore): skip all maw/tasks/ commits — only commit code changes.
