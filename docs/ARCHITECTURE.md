# Architecture

## The problem

You can paste the best coding guidelines into your system prompt. The LLM will read them, agree they're important, and then drift from them under complex context. An agent that writes code and reviews its own output has the same blind spots in both passes.

Compare:

| Approach | How it works | Failure mode |
|---|---|---|
| Prompt rules (Karpathy-style) | Tell the agent "be careful" | Agent drifts from rules under complex context |
| Self-review | Agent checks its own work | Same blind spots that caused the error review the error |
| **MAW** | Independent agents verify against code | Reviewers get no shared conversation and verify code plus searchable evidence; the premise audit and both plan reviews are additionally isolated from prior transcripts and the log |

## Pipeline

![MAW pipeline architecture](../assets/maw_pipeline_architecture.svg)

*(The diagram shows the stage flow; the provider dispatch layer — which harness runs each stage — is described in [CONFIGURATION.md](CONFIGURATION.md).)*

The diagram shows the default pipeline. [Adaptive sequential routing](USAGE.md#adaptive-sequential-routing) uses the same roles and transports. The host checks evidence and owns a per-task lock in the common Git directory. `adaptive-route.py` is a read-only check: given the saved mode, risk, required roles and a validated prefix, it returns the next eligible stage and executor. In [engineer mode](USAGE.md#host-engineering) it calls the installed `stage-system.py` to verify page confirmations for the current role, task, checkout and attempt. It also checks preimage digests before host writes. It never interprets reports, grants permissions or launches work. Verdict and budget gates still take precedence. Resume is a checkout handoff, not conversation continuation. The normative contract is [Adaptive sequential routing](../skills/maw-execute-task/SKILL.md#adaptive-sequential-routing).

[Background dispatch](USAGE.md#background-dispatch) changes how the host waits, not the role graph. A private per-task ticket in the common Git directory allows only one pending or processing background attempt. The host tracks the actual handle; the ticket neither monitors processes nor certifies results. The external runner still waits for its own child. An adaptive diagnostic is a host operation, not a new stage or an acceptance result.

Key design decisions:
- **Fresh by default, evidence shared through the task folder** — delegated agents do not inherit conversation history. Host author assignments reuse the main session, never as independent judges. Agents can search harness-written transcripts, reuse executable evidence in scratch, and append only decisions or dead ends to a minimal log. Native continuity exists only for same-profile timeout/transient retries and an implementer re-run after the user amends a `PLAN_BLOCKED` plan; no premise, plan, code, fixer, or QA judging role is ever continued.
- **Adversarial verification, neutral about the author** — reviewers test claims against primary evidence, including evidence that could rule out a suspected defect. An empty findings list can be complete.
- **Completion is separate from verdict** — the orchestrator calls `stage-completion.sh` on the fresh implementer/fixer report before committing the assignment or advancing. This checks the declared completion status (and current implementer slice); the orchestrator checks coverage, while QA still evaluates the result independently.
- **Premise challenge** — before planning, an isolated agent fed only the task and the real system (never the orchestrator's framing, the plan, or any summary) tests whether the *premise itself* is wrong, and halts to the human if it is. Every other stage verifies the solution within the premise and inherits its lineage; this is the one structural check that attacks the frame. It reduces — does not eliminate — the "pipeline faithfully executes a wrong premise" failure; the human remains the last line.
- **Absence check** — checking claims finds what an artifact says wrongly, not what it leaves out. Both plan reviewers, the code reviewer, and QA therefore end with an `## Absence check` table: a set difference between an independent list they build themselves (call sites, enum variants, routes, declared operations) and what the plan or diff covers, or one concrete mutation that would keep the tests green while behaviour is wrong. An empty result is a valid answer. A surviving mutation demonstrates a test-sensitivity gap, not a defect in the unmodified code. A release blocker requires primary evidence of an unmet criterion or another existing gate. The next stage (plan-reviewer-2 for the first plan review, the fixer for the code review) records each finding as confirmed, disputed with evidence, mechanism corrected, or prescription recomputed. A reviewer's suggested fix is not binding: field runs showed a correct diagnosis paired with a fix that would have broken correct production code. `metrics.md` carries the counts. A narrative pre-mortem ("assume it failed in production, tell the story") is left out on purpose: it is the least evidence-bound form and pushes reviewers towards over-engineering. Projects can experiment with it in their `PCTX` overlay.
- **Claims before code carry their check** — a project's ledger of about 1000 prediction/outcome pairs showed claims made before code (planner, orchestrator) holding about 30% of the time, and claims checked against code or a run (code review, QA) holding 55–80%. In that ledger the gap tracked whether a claim rested on evidence, not which role made it. Published studies agree: agents overestimate their own success, and external checks with tools work where self-critique does not. The planner therefore marks any claim it has not checked as `[unverified]` and names the check. Plan reviewers settle those claims first, and the implementer's pre-flight runs any that remain. Estimates are hypotheses, not acceptance thresholds. Notes the orchestrator adds to a spawn prompt arrive labelled as hypotheses, and a stage may reject them with evidence.
- **PCTX wrap-up** — at Step 10 the orchestrator runs `scripts/pctx-sleep.sh` on the project-context overlay: report-only by default, and with `pctx_fold: "auto"` it folds the finishing task's proposals and, on overflow, runs a tag-only migration pass or a consolidation pass, each checked and revertible on its own (see [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md)).
- **Task-local state** — artifacts live in the task folder on a feature branch. Text artifacts and scratch source follow normal `maw/` persistence; privacy-sensitive transcript payloads are deliberately gitignored and rescued locally before worktree removal.

Back to the [README](../README.md).
