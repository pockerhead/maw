#!/bin/sh
# MAW installer. Targets:
#   --claude       install the Claude Code surface (.claude/)
#   --codex        install the Codex CLI surface (.agents/)
#   --all          both
#   (no target)    detect installed harnesses and install for all detected;
#                  if none detected, fall back to the Claude layout (legacy behavior).
# Options:
#   --with-reason  also install the experimental maw-reason deliberation surface
#                  (Claude only; opt-in because no live chain has run yet)
#   --with-hooks   also install and wire the maw-reason enforcement gate
#                  (implies --with-reason)
#   --with-selfreview  install maw-selfreview and its pre-commit gate (Claude only)
#   --no-instructions  leave project AGENTS.md and CLAUDE.md untouched
set -e

REPO="https://raw.githubusercontent.com/pockerhead/maw/main"
SKILLS="maw-execute-task maw-tasks maw-context maw-update"
AGENTS="clarifier premise-challenge planner plan-reviewer-1 plan-reviewer-2 implementer code-reviewer fixer qa"
RAW_AGENTS="$AGENTS explorer"
# maw-reason is Claude-only in v1: its chain leans on `claude -p` external
# spawns whose flags and isolation are verified on that host.
REASON_SKILL="maw-reason"
REASON_AGENTS="coordinator premise-check generator compressor attacker synthesizer"
# maw-selfreview: one-stage review of an uncommitted diff, Claude-only for now.
SELFREVIEW_SKILL="maw-selfreview"
SELFREVIEW_AGENTS="reviewer"
EFFORTS="low medium high xhigh max"

INSTALL_CLAUDE=0
INSTALL_CODEX=0
WITH_HOOKS=0
WITH_REASON=0
WITH_SELFREVIEW=0
WRITE_INSTRUCTIONS=1
TARGET_GIVEN=0
for arg in "$@"; do
  case "$arg" in
    --claude)      INSTALL_CLAUDE=1; TARGET_GIVEN=1 ;;
    --codex)       INSTALL_CODEX=1;  TARGET_GIVEN=1 ;;
    --all)         INSTALL_CLAUDE=1; INSTALL_CODEX=1; TARGET_GIVEN=1 ;;
    --with-reason) WITH_REASON=1 ;;
    --with-selfreview) WITH_SELFREVIEW=1 ;;
    --no-instructions) WRITE_INSTRUCTIONS=0 ;;
    --with-hooks)  WITH_HOOKS=1; WITH_REASON=1 ;;
    *) echo "Unknown flag: $arg (use --claude | --codex | --all [--with-reason] [--with-selfreview] [--with-hooks] [--no-instructions])" >&2; exit 1 ;;
  esac
done
if [ $TARGET_GIVEN -eq 0 ]; then
  command -v claude >/dev/null 2>&1 && INSTALL_CLAUDE=1
  command -v codex  >/dev/null 2>&1 && INSTALL_CODEX=1
  if [ $INSTALL_CLAUDE -eq 0 ] && [ $INSTALL_CODEX -eq 0 ]; then
    echo "No harness binary detected; defaulting to the Claude Code layout."
    INSTALL_CLAUDE=1
  fi
fi
if [ $WITH_SELFREVIEW -eq 1 ] && [ $INSTALL_CLAUDE -eq 0 ]; then
  echo "--with-selfreview applies to the Claude Code surface only; ignoring." >&2
  WITH_SELFREVIEW=0
fi
if [ $WITH_REASON -eq 1 ] && [ $INSTALL_CLAUDE -eq 0 ]; then
  echo "--with-reason/--with-hooks apply to the Claude Code surface only; ignoring." >&2
  WITH_REASON=0
  WITH_HOOKS=0
fi

# Source selection. When this script sits in a MAW checkout, install from the
# working copy: raw.githubusercontent.com serves a CDN-cached copy that can lag
# a push by minutes, which silently installs the previous commit. Observed live -
# a chain ran against a SKILL.md one commit behind the one just pushed, and its
# own attacker found the divergence as an off-vector finding.
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" 2>/dev/null && pwd || echo .)
SOURCE_MODE=remote
if [ "${FORCE_REMOTE:-0}" != "1" ] && [ -f "$SCRIPT_DIR/skills/maw-execute-task/SKILL.md" ]; then
  SOURCE_MODE=local
  echo "Installing from the working copy at $SCRIPT_DIR (set FORCE_REMOTE=1 to fetch from GitHub)."
fi

# Download everything first (atomic-ish: no partial surface on a failed fetch).
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# fetch <repo-relative-path> <destination>
fetch() {
  if [ "$SOURCE_MODE" = local ]; then
    cp "$SCRIPT_DIR/$1" "$2"
  else
    attempt=1
    while :; do
      if curl -fsSL --connect-timeout 10 --max-time 60 "$REPO/$1" -o "$2"; then
        return 0
      else
        status=$?
      fi
      # Retry transport interruptions, not bad certificates or HTTP errors.
      case "$status" in 5|6|7|16|18|28|35|52|55|56|92) ;; *) return "$status" ;; esac
      [ "$attempt" -lt 3 ] || return "$status"
      rm -f -- "$2"
      printf 'Download failed (curl %s): %s; retrying (%s/2)\n' "$status" "$1" "$attempt" >&2
      sleep "$attempt"
      attempt=$((attempt + 1))
    done
  fi
}

for s in $SKILLS; do
  fetch "skills/$s/SKILL.md" "$TMP/$s.SKILL.md"
done
for a in $RAW_AGENTS; do
  fetch "skills/maw-execute-task/agents/$a.md" "$TMP/agent-$a.md"
done
fetch "skills/maw-execute-task/scripts/runner.sh" "$TMP/runner.sh"
fetch "skills/maw-execute-task/scripts/stage-system.py" "$TMP/stage-system.py"
fetch "skills/maw-execute-task/scripts/engineering_character.md" "$TMP/engineering_character.md"
fetch "skills/maw-execute-task/scripts/spawn-dir.sh" "$TMP/spawn-dir.sh"
fetch "skills/maw-execute-task/scripts/stage-completion.sh" "$TMP/stage-completion.sh"
fetch "skills/maw-execute-task/scripts/pctx-sleep.sh" "$TMP/pctx-sleep.sh"
fetch "skills/maw-execute-task/scripts/discover-providers.py" "$TMP/discover-providers.py"
fetch "skills/maw-execute-task/scripts/stage-metrics.py" "$TMP/stage-metrics.py"
fetch "skills/maw-execute-task/scripts/adaptive-route.py" "$TMP/adaptive-route.py"
fetch "skills/maw-execute-task/scripts/spawn-ticket.py" "$TMP/spawn-ticket.py"
if [ $WITH_REASON -eq 1 ]; then
  fetch "skills/$REASON_SKILL/SKILL.md" "$TMP/$REASON_SKILL.SKILL.md"
  for a in $REASON_AGENTS; do
    fetch "skills/$REASON_SKILL/agents/$a.md" "$TMP/reason-agent-$a.md"
  done
  [ $WITH_HOOKS -eq 1 ] && fetch "hooks/maw-reason-gate.sh" "$TMP/maw-reason-gate.sh"
fi
if [ $WITH_SELFREVIEW -eq 1 ]; then
  fetch "skills/$SELFREVIEW_SKILL/SKILL.md" "$TMP/$SELFREVIEW_SKILL.SKILL.md"
  for a in $SELFREVIEW_AGENTS; do
    fetch "skills/$SELFREVIEW_SKILL/agents/$a.md" "$TMP/sr-agent-$a.md"
  done
  fetch "hooks/maw-selfreview-gate.sh" "$TMP/maw-selfreview-gate.sh"
fi

py=${MAW_PYTHON:-python}
if [ -z "${MAW_PYTHON:-}" ] && command -v python3 >/dev/null 2>&1; then py=python3; fi

project_instructions() {
  "$py" -I "$TMP/install-instructions.py" "$INSTALL_CODEX" "$INSTALL_CLAUDE" "$@"
}
if [ "$WRITE_INSTRUCTIONS" -eq 1 ]; then
  fetch "install-instructions.py" "$TMP/install-instructions.py"
  # Validate both targets before touching either surface. Only keep a fingerprint.
  instructions_before=$(project_instructions)
fi

install_surface() {
  # $1 = surface root for skills (.claude/skills or .agents/skills)
  root="$1"
  mkdir -p "$root/maw-execute-task/agents" "$root/maw-tasks" "$root/maw-context" "$root/maw-update"
  for s in $SKILLS; do
    cp "$TMP/$s.SKILL.md" "$root/$s/SKILL.md"
  done
  # Raw agent bodies ship with the orchestrator skill: the external runner
  # (cross-provider spawns, Codex hosting) reads them relative to SKILL.md.
  for a in $RAW_AGENTS; do
    cp "$TMP/agent-$a.md" "$root/maw-execute-task/agents/$a.md"
  done
  mkdir -p "$root/maw-execute-task/scripts"
  cp "$TMP/runner.sh" "$root/maw-execute-task/scripts/runner.sh"
  cp "$TMP/stage-system.py" "$root/maw-execute-task/scripts/stage-system.py"
  cp "$TMP/engineering_character.md" "$root/maw-execute-task/scripts/engineering_character.md"
  cp "$TMP/spawn-dir.sh" "$root/maw-execute-task/scripts/spawn-dir.sh"
  cp "$TMP/stage-completion.sh" "$root/maw-execute-task/scripts/stage-completion.sh"
  cp "$TMP/pctx-sleep.sh" "$root/maw-execute-task/scripts/pctx-sleep.sh"
  cp "$TMP/discover-providers.py" "$root/maw-execute-task/scripts/discover-providers.py"
  cp "$TMP/stage-metrics.py" "$root/maw-execute-task/scripts/stage-metrics.py"
  cp "$TMP/adaptive-route.py" "$root/maw-execute-task/scripts/adaptive-route.py"
  cp "$TMP/spawn-ticket.py" "$root/maw-execute-task/scripts/spawn-ticket.py"
}

if [ $INSTALL_CLAUDE -eq 1 ]; then
  # Claude-native path additionally needs named subagent variants: real effort
  # lives in the frontmatter (Claude Code applies it for real, not as prose).
  # The orchestrator selects the variant by name at spawn: maw-<stem>-<effort>.
  # Generate everything in the staging dir first, install with one copy pass —
  # a failure mid-generation leaves the target directories untouched.
  mkdir -p "$TMP/claude-agents"
  native_prefix="$TMP/native-prefix.md"
  : > "$TMP/empty-prefix.md"
  if [ -L .claude ] || [ -L .claude/agents ]; then
    echo 'Native MAW stages disabled: .claude/agents must not be a symlink.' >&2
    native_prefix="$TMP/empty-prefix.md"
  elif ! "$py" -I "$TMP/stage-system.py" prefix "$native_prefix"; then
    echo 'Native MAW stages disabled: the installed engineering block is missing or malformed; reinstall MAW.' >&2
    native_prefix="$TMP/empty-prefix.md"
  fi
  for agent in $AGENTS; do
    for eff in $EFFORTS; do
      out="$TMP/claude-agents/maw-$agent-$eff.md"
      {
        printf -- '---\n'
        printf 'name: maw-%s-%s\n' "$agent" "$eff"
        printf 'description: Private to the MAW pipeline (effort=%s). Invoked only by the maw-execute-task orchestrator via subagent_type. Do not invoke directly.\n' "$eff"
        printf 'effort: %s\n' "$eff"
        printf -- '---\n\n'
        cat "$native_prefix" "$TMP/agent-$agent.md"
      } > "$out"
    done
  done
  {
    printf -- '%s\n' '---' 'name: maw-explorer' 'description: Optional read-only MAW lookup helper. Invoked by the orchestrator.' 'model: haiku' 'effort: low' 'tools: Read, Grep, Glob' '---' ''
    cat "$native_prefix" "$TMP/agent-explorer.md"
  } > "$TMP/claude-agents/maw-explorer.md"
  # Reason-chain roles: same variant mechanism, different owner skill.
  if [ $WITH_REASON -eq 1 ]; then
    for agent in $REASON_AGENTS; do
      for eff in $EFFORTS; do
        out="$TMP/claude-agents/maw-$agent-$eff.md"
        {
          printf -- '---\n'
          printf 'name: maw-%s-%s\n' "$agent" "$eff"
          printf 'description: Private to the MAW reason chain (effort=%s). Invoked only by the maw-reason skill and its coordinator. Do not invoke directly.\n' "$eff"
          printf 'effort: %s\n' "$eff"
          printf -- '---\n\n'
          cat "$TMP/reason-agent-$agent.md"
        } > "$out"
      done
    done
  fi
  install_surface ".claude/skills"
  rm -rf ".claude/skills/$REASON_SKILL"   # removed when reason is not requested
  if [ $WITH_REASON -eq 1 ]; then
    mkdir -p ".claude/skills/$REASON_SKILL/agents"
    cp "$TMP/$REASON_SKILL.SKILL.md" ".claude/skills/$REASON_SKILL/SKILL.md"
    for a in $REASON_AGENTS; do
      cp "$TMP/reason-agent-$a.md" ".claude/skills/$REASON_SKILL/agents/$a.md"
    done
  fi
  if [ $WITH_SELFREVIEW -eq 1 ]; then
    mkdir -p ".claude/skills/$SELFREVIEW_SKILL/agents"
    cp "$TMP/$SELFREVIEW_SKILL.SKILL.md" ".claude/skills/$SELFREVIEW_SKILL/SKILL.md"
    for a in $SELFREVIEW_AGENTS; do
      cp "$TMP/sr-agent-$a.md" ".claude/skills/$SELFREVIEW_SKILL/agents/$a.md"
    done
    mkdir -p .claude/hooks
    cp "$TMP/maw-selfreview-gate.sh" .claude/hooks/maw-selfreview-gate.sh
    chmod +x .claude/hooks/maw-selfreview-gate.sh
    SR_CMD='${CLAUDE_PROJECT_DIR}/.claude/hooks/maw-selfreview-gate.sh'
    SR_WIRED=0
    SR_SETTINGS=.claude/settings.json
    if [ ! -e "$SR_SETTINGS" ]; then
      cat > "$SR_SETTINGS" <<SREOF
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash", "hooks": [ { "type": "command", "command": "$SR_CMD" } ] }
    ]
  }
}
SREOF
      SR_WIRED=1
    elif grep -q 'maw-selfreview-gate\.sh' "$SR_SETTINGS" 2>/dev/null; then
      SR_WIRED=1
    else
      for PY in python3 python; do
        command -v "$PY" >/dev/null 2>&1 || continue
        if "$PY" - "$SR_SETTINGS" "$SR_CMD" <<'SRPY' 2>/dev/null
import json, sys
path, cmd = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as fh:
    cfg = json.load(fh)
pre = cfg.setdefault("hooks", {}).setdefault("PreToolUse", [])
if not any(h.get("command") == cmd for e in pre for h in e.get("hooks", [])):
    pre.append({"matcher": "Bash", "hooks": [{"type": "command", "command": cmd}]})
with open(path, "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, indent=2)
    fh.write(chr(10))
SRPY
        then SR_WIRED=1; break; fi
      done
    fi
  fi
  mkdir -p .claude/agents
  rm -f .claude/agents/maw-*.md   # drop stale variants from removed/renamed stems
  cp "$TMP/claude-agents/"*.md .claude/agents/
  if [ $WITH_HOOKS -eq 1 ]; then
    mkdir -p .claude/hooks
    cp "$TMP/maw-reason-gate.sh" .claude/hooks/maw-reason-gate.sh
    chmod +x .claude/hooks/maw-reason-gate.sh
    # Wire it in for real. A copied-but-unwired hook enforces nothing, and the
    # option is named for enforcement.
    HOOK_CMD='${CLAUDE_PROJECT_DIR}/.claude/hooks/maw-reason-gate.sh'
    HOOK_WIRED=0
    SETTINGS=.claude/settings.json

    # No settings file yet: write it whole. No parser needed, no risk of
    # clobbering anything, and this is the common case on a fresh install.
    if [ ! -e "$SETTINGS" ]; then
      cat > "$SETTINGS" <<EOF
{
  "hooks": {
    "Stop": [
      { "hooks": [ { "type": "command", "command": "$HOOK_CMD" } ] }
    ]
  }
}
EOF
      HOOK_WIRED=1
    elif grep -q 'maw-reason-gate\.sh' "$SETTINGS" 2>/dev/null; then
      HOOK_WIRED=1          # already wired by an earlier run; leave it alone
    elif command -v jq >/dev/null 2>&1; then
      if jq --arg cmd "$HOOK_CMD" '
            .hooks //= {} | .hooks.Stop //= [] |
            .hooks.Stop += [{"hooks":[{"type":"command","command":$cmd}]}]
          ' "$SETTINGS" > "$TMP/settings.json" 2>/dev/null; then
        cp "$TMP/settings.json" "$SETTINGS"
        HOOK_WIRED=1
      fi
    else
      # jq absent and a settings file exists: try Python, which ships with far
      # more machines than jq does. Never hand-edit the JSON with sed.
      for PY in python3 python; do
        command -v "$PY" >/dev/null 2>&1 || continue
        if "$PY" - "$SETTINGS" "$HOOK_CMD" <<'PYEOF' 2>/dev/null
import json, sys
path, cmd = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as fh:
    cfg = json.load(fh)
hooks = cfg.setdefault("hooks", {})
stop = hooks.setdefault("Stop", [])
if not any(h.get("command") == cmd for entry in stop for h in entry.get("hooks", [])):
    stop.append({"hooks": [{"type": "command", "command": cmd}]})
with open(path, "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, indent=2)
    fh.write("\n")
PYEOF
        then HOOK_WIRED=1; break; fi
      done
    fi
  fi
fi

if [ $INSTALL_CODEX -eq 1 ]; then
  install_surface ".agents/skills"
fi

agent_count=$(printf '%s\n' $AGENTS | wc -l | tr -d ' ')
reason_count=$(printf '%s\n' $REASON_AGENTS | wc -l | tr -d ' ')
effort_count=$(printf '%s\n' $EFFORTS | wc -l | tr -d ' ')
stem_total=$agent_count
[ $WITH_REASON -eq 1 ] && stem_total=$((agent_count + reason_count))
total=$((stem_total * effort_count))

echo "Installed:"
if [ "$WRITE_INSTRUCTIONS" -eq 1 ]; then
  project_instructions --apply "$instructions_before"
fi
if [ $INSTALL_CLAUDE -eq 1 ]; then
  echo "  .claude/skills/{maw-execute-task,maw-tasks,maw-context,maw-update}/SKILL.md"
  echo "  .claude/skills/maw-execute-task/agents/*.md     ($agent_count stage bodies + explorer)"
  echo "  .claude/skills/maw-execute-task/scripts/runner.sh"
  echo "  .claude/skills/maw-execute-task/scripts/stage-system.py"
  echo "  .claude/skills/maw-execute-task/scripts/engineering_character.md"
  echo "  .claude/skills/maw-execute-task/scripts/spawn-dir.sh"
  echo "  .claude/skills/maw-execute-task/scripts/stage-completion.sh"
  echo "  .claude/skills/maw-execute-task/scripts/pctx-sleep.sh"
  echo "  .claude/skills/maw-execute-task/scripts/discover-providers.py"
  echo "  .claude/skills/maw-execute-task/scripts/stage-metrics.py"
  echo "  .claude/skills/maw-execute-task/scripts/adaptive-route.py"
  echo "  .claude/skills/maw-execute-task/scripts/spawn-ticket.py"
  if [ $WITH_REASON -eq 1 ]; then
    echo "  .claude/skills/maw-reason/{SKILL.md,agents/*.md} ($reason_count raw role bodies, experimental)"
  fi
  if [ $WITH_SELFREVIEW -eq 1 ]; then
    echo "  .claude/skills/maw-selfreview/{SKILL.md,agents/reviewer.md}"
    if [ "${SR_WIRED:-0}" -eq 1 ]; then
      echo "  .claude/hooks/maw-selfreview-gate.sh            (PreToolUse gate, wired)"
    else
      echo "  .claude/hooks/maw-selfreview-gate.sh            (PreToolUse gate - NOT wired, see below)"
    fi
  fi
  echo "  .claude/agents/maw-*.md                         ($total stage/reason variants + maw-explorer)"
  if [ $WITH_HOOKS -eq 1 ]; then
    if [ "${HOOK_WIRED:-0}" -eq 1 ]; then
      echo "  .claude/hooks/maw-reason-gate.sh                (Stop hook, wired into .claude/settings.json)"
    else
      echo "  .claude/hooks/maw-reason-gate.sh                (Stop hook - NOT wired, see below)"
    fi
  fi
fi
if [ $INSTALL_CODEX -eq 1 ]; then
  echo "  .agents/skills/{maw-execute-task,maw-tasks,maw-context,maw-update}/SKILL.md"
  echo "  .agents/skills/maw-execute-task/agents/*.md     ($agent_count stage bodies + explorer)"
  echo "  .agents/skills/maw-execute-task/scripts/runner.sh"
  echo "  .agents/skills/maw-execute-task/scripts/stage-system.py"
  echo "  .agents/skills/maw-execute-task/scripts/engineering_character.md"
  echo "  .agents/skills/maw-execute-task/scripts/spawn-dir.sh"
  echo "  .agents/skills/maw-execute-task/scripts/stage-completion.sh"
  echo "  .agents/skills/maw-execute-task/scripts/pctx-sleep.sh"
  echo "  .agents/skills/maw-execute-task/scripts/discover-providers.py"
  echo "  .agents/skills/maw-execute-task/scripts/stage-metrics.py"
  echo "  .agents/skills/maw-execute-task/scripts/adaptive-route.py"
  echo "  .agents/skills/maw-execute-task/scripts/spawn-ticket.py"
  echo "  (maw-reason is Claude-only in v1 and was not installed here)"
fi
if [ $WITH_REASON -eq 1 ]; then
  echo ""
  echo "maw-reason is EXPERIMENTAL: no live chain has been run end to end yet."
  echo "See the maw-reason rows in docs/ACCEPTANCE.md for what is still unverified."
fi
if [ $WITH_HOOKS -eq 1 ] && [ "${HOOK_WIRED:-0}" -eq 0 ]; then
  echo ""
  echo "Could not wire the gate automatically (jq not found, or settings.json is"
  echo "not valid JSON). It enforces NOTHING until you add to .claude/settings.json:"
  echo '  { "hooks": { "Stop": [ { "hooks": [ { "type": "command",'
  echo '      "command": "${CLAUDE_PROJECT_DIR}/.claude/hooks/maw-reason-gate.sh" } ] } ] } }'
fi
echo ""
echo "Note: model/effort validity is clamped per provider by the orchestrator's"
echo "capability catalog (e.g. claude haiku caps at high; codex gpt-5.5 caps at"
echo "xhigh). Invalid pairs stop with a report - nothing silently downgrades."
if [ $INSTALL_CLAUDE -eq 1 ]; then
  echo ""
  echo "Start a new Claude Code session to load project instructions and updated roles."
fi
if [ $INSTALL_CODEX -eq 1 ]; then
  echo "Restart Codex so the repository skills are discovered."
fi
