# Configuration

First run asks two things, both saved to `maw/settings.json`.

**Branching** (`worktree_mode`):

| Value | Behavior |
|---|---|
| `always` | Git worktree per task (default) |
| `never` | Feature branch only |
| `ask` | Prompt each time |

**Agent provider, model, and effort.** Every agent resolves an atomic profile `(provider, model, effort)`. Zero-config default: every agent runs on the host harness's provider with that provider's defaults (`claude: sonnet/medium`, `codex: gpt-6.1-sol/medium`). On the Claude-native path, effort is a **real Claude Code effort level** baked into each generated subagent variant (`maw-<stem>-<effort>` in `.claude/agents/`) and model is the Task tool's `model` parameter; on the external path (cross-provider stages, or a Codex host) both are CLI flags on a one-shot headless spawn.

```json
{
  "worktree_mode": "always",
  "default_provider": "host",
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

(Legacy v1 settings — `agent_model`/`agent_effort` + override maps — are migrated automatically on first run, preserving behavior. Other keys: `spawn_timeout_min` — wall-clock cap per external spawn, default 30; `allow_unverified_profile` — pass unknown models through with a warning instead of rejecting, default false; `auto_invoke_guard` — per-skill map gating model-chosen invocation, e.g. `{ "maw-execute-task": true }`, values `true` (confirm first, default when absent) | `false` (unattended) | `"never"` (decline).)

**Interactive dispatch.** `background_spawns` is an optional boolean (default `true`). Use [supervised background jobs](USAGE.md#background-dispatch) where the host can deliver a terminal notification and retain control of the job. Headless runs and unsupported hosts remain joined in the foreground. This setting does not enable concurrent stages or change the external timeout.

**Adaptive sequential routing (experimental).** Merge this key into `maw/settings.json`:

```json
{ "adaptive_sequential": true }
```

Absent or `false` keeps the original four routes; other types are invalid. This applies when a task is selected, including an old task, not just at creation. `Routing: fixed` in the task header preserves its chain; an unsafe fixed shortcut stops for a decision. A role's profile controls how it runs, not whether it is mandatory. Routing depth never changes model effort, permissions, spending or retry limits. See [usage and resume](USAGE.md#adaptive-sequential-routing).

**Host engineering (experimental).** Default `orchestrator_role` is `"dispatcher"`. To let the current session take eligible author assignments, set both keys:

```json
{ "adaptive_sequential": true, "orchestrator_role": "engineer" }
```

`engineer` without adaptive routing, unknown values and non-boolean routing settings stop before setup. This uses the already running model and effort, not a model switch. Host work shares the main conversation. The host must load the role and [project context](PROJECT_CONTEXT.md) for each assignment, including when `shared_memory` is off. This requires no extra setting. Applicable task profile overrides, explicit stage profiles or launchers, a non-host route, a fixed chain, isolation requirements or an unverifiable host profile keep that work delegated. Permission, transfer, budget and cost approvals still apply. See [eligibility and examples](USAGE.md#host-engineering).

For example, to leave author seats eligible while explicitly configuring only the reviewer, a project can use these fields alongside its existing provider defaults:

```json
{
  "adaptive_sequential": true,
  "orchestrator_role": "engineer",
  "default_provider": "host",
  "agents": { "code-reviewer": { "effort": "high" } }
}
```

This example assumes no task-level overrides for the authors. Merging the first two keys into a project that pins all three authors will **not** release those pins. Inspect the preflight projection before choosing whether to remove a specific override. Never replace the entire settings file or silently discard a launcher.

**Worker-only profiles.** In engineer mode, `worker_fallback` can configure `planner`, `implementer` or `fixer` **only when delegated**. Unlike `agents.planner.launcher`, `worker_fallback.planner.launcher` does not pin the planner to a worker. For example, alongside the normal settings (replace the illustrative path with the approved executable):

```json
{
  "adaptive_sequential": true,
  "orchestrator_role": "engineer",
  "worker_fallback": {
    "planner": { "provider": "claude", "model": "sonnet", "effort": "high", "launcher": "/opt/tools/approved-claude" }
  }
}
```

Use a complete provider/model/effort triple; `launcher` is optional and Claude-only. Do not configure both maps for the same role. Existing pins stay pins until deliberately moved. An applicable task override still requires a worker and takes precedence. A conflicting launcher/provider, unavailable route or failed preflight stops the run, never an implicit change of transport, model or cost. This is a delegation profile, not a backup after failure.

**Local launchers (experimental).** The installed `scripts/discover-providers.py` (optional Python 3) inventories supported Bash and `.cmd` files under `~/.local/bin` without executing them. It reports declared model defaults and endpoint origins, not capabilities or uptime. `--router-log <path>` adds aggregate counts from the last 1 MiB of a router log; `--settings <path>` adds only the cache TTL and model-setting IDs. Neither is read by default and transcripts are not scanned.

To try a custom route, set `agents.<name>.launcher` to an absolute, directly executable path outside the repo and explicitly set the agent's Claude-compatible model. This forces the Claude external runner on either host. Confirm the executable, destination, transfer and cost before preflight. Unknown model IDs still need `allow_unverified_profile`. Discovery is never authorization: the route must pass the same auth and isolation checks and show the actual requested backend/model in fresh probe telemetry. If any check fails, the task stays untouched; there is no silent fallback.

For external Claude workers, `acceptEdits` covers file work, not arbitrary build/test commands. When the assignment needs Bash, the orchestrator checks whether the approved route supports headless `auto` and verifies a real Bash tool result in preflight. `bypassPermissions` needs separate operator approval and a verified external sandbox for the whole worker process tree; a worktree alone does not qualify. A denied command is reported, not retried with broader permissions. See [Claude Code permission modes](https://code.claude.com/docs/en/permission-modes).

For a new wrapper with the same Claude-compatible headless contract, add the file and rerun discovery; no skill or agent-body changes are required. If it uses another name or directory, set `provider_discovery.launcher_globs` / `bin_dir` or use repeatable `--launcher-glob` / `--bin-dir`. These are basename globs, not recursive paths. A direct Anthropic API launcher follows the same contract; a known model ID (including Opus) does not waive metered-cost approval. A new CLI protocol, unlike a new launcher or model, may need a transport implementation.

**Optional explorer.** Set `agents.explorer` to override the cheap read-only lookup role. Defaults are Haiku/low on the Claude host and Luna/low on the Codex host. This role is not a pipeline stage and does not inherit the task-wide model override; it is skipped if its read-only transport cannot be verified. Search breadth is separate from model effort: the orchestrator selects `quick` (default, direct lookup), `medium` (trace a call path), or `very thorough` (check alternate paths) per lookup, not in settings. See the [explorer prompt](../skills/maw-execute-task/agents/explorer.md) for the search and output limits.

**Planning and costs.** `planning_targets` accepts `tool_calls` (60) and `context_tokens` (150000) as positive integer planning targets, not runtime caps. Operator-supplied `model_costs` are USD per million tokens, keyed by effective model ID with `input`, `output`, and `cache_read` rates. Use rates only when they apply to the selected route. Missing or invalid rates mean cost unknown, not zero; confirm before assigning an unpriced model to repeated or parallel stages. The estimates guide proposals; they do not override existing model selections.

**Spending fewer tokens.** Two optional keys, both default `true`:

```json
{ "shared_memory": false, "runner_progress": false }
```

`shared_memory: false` turns off `transcripts/`, `scratch/`, and `log.jsonl` for the whole run: nothing is scaffolded or harvested, the log is not validated, and every stage gets a one-line "disabled" notice instead of the shared-memory block. Stages go back to seeing only the task artifacts, so a fixer or QA no longer learns what earlier stages already tried. `runner_progress: false` makes the external runner print only its start and exit lines; the full event stream is still captured to disk.

**Project-context wrap-up.** Three optional keys:

```json
{ "pctx_fold": "manual", "pctx_domain_max": 200, "pctx_total_max": 1500 }
```

`pctx_fold: "auto"` lets wrap-up fold the finishing task's proposals into the overlay and run the migration or consolidation pass when the overlay overflows (see [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md)). The default is `"manual"`: existing installs keep today's behaviour, and an unattended write to project law should be opt-in. A project that wants it sets `auto` once. `pctx_domain_max` (lines per `domains/*.md`) and `pctx_total_max` (README + domains + agents) are the overflow limits; they are starting values the owner accepted, not derived ones.

Agent names: `clarifier`, `premise-challenge`, `planner`, `plan-reviewer-1`, `plan-reviewer-2`, `implementer`, `code-reviewer`, `fixer`, `qa`. Models are provider-scoped — claude: `sonnet`, `opus`, `haiku`, `fable`; codex: `gpt-6-astra` (OpenAI premium tier), `gpt-6.1-sol`, `gpt-6-sol`, `gpt-6-luna`, `gpt-5.6-sol`, `gpt-5.6-terra`, `gpt-5.6-luna`, `gpt-5.5` (retires 2026-10-14). Effort: `low`, `medium`, `high`, `xhigh`, `max` (plus `ultra` on codex Astra, the Sol models, and `gpt-5.6-terra`; never Luna). Effort validity depends on the model (claude `haiku` caps at `high`; codex `gpt-5.5` caps at `xhigh`) — the orchestrator clamps against its versioned capability catalog and **stops with a report on an invalid pair; nothing silently downgrades**. Edit `maw/settings.json` directly to change the defaults later.

**Cross-provider agents (experimental).** Any pipeline stage can run on a different harness than the orchestrator — e.g. code review on Codex while everything else runs on Claude. A cross-vendor reviewer brings a genuinely different prior, so its blind spots correlate less with the implementer's. External spawns are one-shot headless CLI runs with ambient-context isolation (the child loads neither the project's AGENTS.md/CLAUDE.md nor your personal one — for Codex that takes a private per-spawn `CODEX_HOME` containing copied authentication and a generated stage config, never the operator's configuration or `AGENTS.md`; suppression is canary-tested per machine as part of preflight), a fresh context, and per-spawn usage accounting via the optional local Python 3 [transcript metrics helper](USAGE.md) for native Claude, Claude-compatible stream-json and Codex exec JSONL (unavailable fields remain `n/a`). The external path uses the installed `maw-execute-task/scripts/runner.sh` to capture output and show live event/tool-call activity. Stages require POSIX sh and Python 3 (Git Bash on Windows). The runner sets the installed engineering block and role in system/developer input, not stdin; custom launchers must verify that they preserve the system input. Transfer approval includes the engineering block. The host still owns process-tree timeouts, JSON validation, and transcript retention. Requirements: the other CLI installed and logged in; the orchestrator preflights binary, auth, and a transport probe before a task leaves `pending/`. Token subtotals in `metrics.md` are per-provider — cross-provider counts are never summed (different tokenizers). **Status:** the cross-provider and Codex-host paths are experimental until the acceptance checklist in [ACCEPTANCE.md](ACCEPTANCE.md) is green. Newly specified native shared-memory mechanisms—transcript harvest and `SendMessage` continuation—also remain RED until live runs exercise them, alongside the existing deep-research fallback and local-only worktree copy-back rows.

`gpt-6-astra` is the OpenAI premium option; selecting it at any effort uses the existing one-time premium-cost confirmation, as do Claude `fable` and Codex `ultra`. A profile already approved for this task does not require another confirmation. The default is `gpt-6.1-sol/medium`; it needs codex CLI ≥ 0.159.1. On an older CLI, update it or set `gpt-6-sol` explicitly.

**Tuning GPT review effort.** For a GPT plan or code reviewer already running above `medium`, try `medium` on routine diffs before changing the project default. Treat lower effort as an experiment, not a way to suppress findings: compare false blockers, missed real defects, and cost on the same archived diffs. The [OpenAI prompting guide](https://developers.openai.com/cookbook/examples/gpt-5/gpt-5_prompting_guide) discusses effort and exploration; it does not establish that lower effort improves review accuracy. Keep higher effort where the measured results justify it.

**Per-task override.** A task can override all three via optional `task.md` header lines, which beat `settings.json` for that task only:

```markdown
Providers: code-reviewer=codex
Models: default=opus, code-reviewer=gpt-6.1-sol
Effort: code-reviewer=xhigh, qa=high
```

Each line is comma-separated tokens: `default=<v>` sets the task-wide value, `<agent>=<v>` sets one agent. An explicit per-agent value that contradicts the resolved provider (e.g. `Providers: code-reviewer=codex` + `Models: code-reviewer=opus`) is a hard stop, not a silent substitution; inherited task-wide values simply don't apply to agents on another provider. When you create a task with `/maw-tasks`, MAW may itself propose reinforcing specific agents (stronger model / higher effort / cross-provider review) for risky tasks — auth, payments, migrations, concurrency — which you confirm, edit, or decline. Resolution precedence: task.md per-agent → task.md task-wide → settings.json `agents` → settings.json defaults → built-in.

Back to the [README](../README.md).
