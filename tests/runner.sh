#!/bin/sh
# Local transport/installation fixtures. No provider calls.
set -eu
repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
runner=${1:-"$repo/skills/maw-execute-task/scripts/runner.sh"}
transport() { sh "$runner" --transport-only "$@"; }
temp_parent=$(CDPATH= cd -- "${TMPDIR:-/tmp}" && pwd -P)
test_root=$(mktemp -d "$temp_parent/maw-runner-test.XXXXXX")
cleanup() {
    case "$test_root" in "$temp_parent"/maw-runner-test.*) rm -rf -- "$test_root" ;; esac
}
trap cleanup EXIT
mkdir "$test_root/work space"
work="$test_root/work space"
py=${MAW_PYTHON:-python}
if [ -z "${MAW_PYTHON:-}" ] && command -v python3 >/dev/null 2>&1; then py=python3; fi
mkdir -p "$test_root/home/.claude"
printf '%s\n' '<engineering_character>' 'decoy global block that must not be read' '</engineering_character>' > "$test_root/home/.claude/CLAUDE.md"
HOME="$test_root/home"
USERPROFILE=$("$py" -I -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "$HOME")
export HOME USERPROFILE
"$py" -I "$repo/tests/adaptive_route_test.py"
"$py" -I "$repo/tests/spawn_ticket_test.py"
"$py" -I "$repo/tests/install_instructions_test.py"
ticket() { "$py" -I "$repo/skills/maw-execute-task/scripts/spawn-ticket.py" "$test_root" TASK-123 "$@"; }
count=0
expect_exit() {
    expected=$1; shift
    actual=0
    "$@" || actual=$?
    [ "$actual" -eq "$expected" ] || { echo "expected exit $expected, got $actual" >&2; exit 1; }
    count=$((count + 1))
}
attempt() {
    spawn="$test_root/spawn $1"
    mkdir "$spawn"
    # Octal UTF-8 bytes and CRLF exercise byte preservation without console encoding.
    printf '\320\237\321\200\320\270\320\262\320\265\321\202 \302\260\r\n' > "$spawn/prompt.md"
}

# Two orchestrators share one OS temp parent. B stays live (even with an old
# mtime) while A starts, harvests and cleans up. No global age/name scavenger.
spawn_dirs="$repo/skills/maw-execute-task/scripts/spawn-dir.sh"
(
    TMPDIR="$test_root/shared temp"; export TMPDIR
    mkdir "$TMPDIR" "$TMPDIR/maw-spawn-legacy"
    touch -t 200001010000 "$TMPDIR/maw-spawn-legacy"
    b=$(sh "$spawn_dirs" open); live=$(sh "$spawn_dirs" new "$b")
    printf test > "$live/prompt.md"
    owner=$(ticket open)
    transport "$work" "$live" events.jsonl - -- sh -c '
        printf "%s\n" first
        : > "$1/ready"
        n=0; until [ -f "$1/release" ]; do
            n=$((n+1)); [ "$n" -lt 30 ] || exit 19; sleep 1
        done
        printf "%s\n" last
    ' fixture "$test_root" > "$test_root/b-progress" &
    child=$!
    trap ': > "$test_root/release"; wait "$child" || :' EXIT
    n=0; until [ -f "$test_root/ready" ]; do
        n=$((n+1)); [ "$n" -lt 30 ] || exit 20; sleep 1
    done
    [ "$(ticket status)" = pending ]
    expect_exit 1 ticket open
    touch -t 200001010000 "$b" "$live"
    a=$(sh "$spawn_dirs" open); own=$(sh "$spawn_dirs" new "$a")
    [ "$a" != "$b" ]
    [ -d "$TMPDIR/maw-spawn-legacy" ]
    expect_exit 64 sh "$spawn_dirs" release "$a" "$live"
    expect_exit 64 sh "$spawn_dirs" release "$b" "$live"
    expect_exit 64 sh "$spawn_dirs" release "$a" "$a/../${b##*/}/${live##*/}"
    printf test > "$own/prompt.md"
    transport "$work" "$own" events.jsonl - -- sh -c 'printf done' > "$test_root/a-progress"
    mv "$own/events.jsonl" "$test_root/a-harvest"
    sh "$spawn_dirs" release "$a" "$own"
    sh "$spawn_dirs" close "$a"
    [ ! -e "$a" ]
    [ "$(cat "$live/events.jsonl")" = first ]
    : > "$test_root/release"; wait "$child"
    trap - EXIT
    ticket claim "$owner"
    expect_exit 1 ticket claim "$owner"
    printf '%s\n' first last > "$test_root/b-expected"
    cmp "$test_root/b-expected" "$live/events.jsonl"
    [ -s "$live/runner/finished" ]
    mv "$live/events.jsonl" "$test_root/b-harvest"
    sh "$spawn_dirs" release "$b" "$live"
    sh "$spawn_dirs" close "$b"
    ticket release "$owner"
    [ "$(ticket status)" = idle ]
    [ -d "$TMPDIR/maw-spawn-legacy" ]
)
count=$((count + 1))

# Stage completion is independent of the transport outcome.
validator="$repo/skills/maw-execute-task/scripts/stage-completion.sh"
report="$work/stage summary.md"
printf 'Checkpoint: tests pending\n' > "$report"
expect_exit 65 sh "$validator" implementer "$report"
printf 'Tests pending.\nCompletion: INCOMPLETE\n' > "$report"
expect_exit 0 sh "$validator" implementer "$report" > "$test_root/status"
[ "$(cat "$test_root/status")" = INCOMPLETE ]
printf 'Tests passed.\r\nCompletion: COMPLETE\r\n' > "$report"
expect_exit 0 sh "$validator" implementer "$report" > "$test_root/status"
[ "$(cat "$test_root/status")" = COMPLETE ]
printf 'Completion: COMPLETE\nTests pending.\n' > "$report"
expect_exit 65 sh "$validator" implementer "$report"
printf 'No suggested fixes; no changes needed.\nCompletion: COMPLETE\n' > "$report"
expect_exit 0 sh "$validator" fixer "$report" > "$test_root/status"
[ "$(cat "$test_root/status")" = COMPLETE ]
printf '## Slice 1\nCompletion: COMPLETE\n## Slice 2\nCheckpoint only.\n' > "$report"
expect_exit 65 sh "$validator" implementer "$report" 2
expect_exit 65 sh "$validator" implementer "$report"
printf '\n### Plan deviations\n**Verdict: PLAN_BLOCKED**\n' >> "$report"
expect_exit 0 sh "$validator" implementer "$report" 2 > "$test_root/status"
[ "$(cat "$test_root/status")" = PLAN_BLOCKED ]
printf 'Completion: COMPLETE\n' >> "$report"
expect_exit 65 sh "$validator" implementer "$report" 2
printf '## Slice 1\nCompletion: COMPLETE\n## Slice 1\n' > "$report"
expect_exit 65 sh "$validator" implementer "$report" 1
printf '````md\n```\nCompletion: COMPLETE\n````\n' > "$report"
expect_exit 65 sh "$validator" fixer "$report"
printf 'Verdict: PLAN_BLOCKED\n' > "$report"
expect_exit 65 sh "$validator" fixer "$report"
expect_exit 64 sh "$validator" implementer "$report" 02

attempt success
expect_exit 0 transport "$work" "$spawn" result.json "$work/artifact.md" -- sh -c '
    [ "$PWD" = "$1" ] && [ -f "$2/runner/started" ] || exit 9
    [ "$3" = "literal \$(no-exec); *" ] && [ "$4" = "" ] || exit 10
    cat > "$1/artifact.md"
    cat "$1/artifact.md"
    printf diagnostic >&2
' fixture "$work" "$spawn" 'literal $(no-exec); *' ''
cmp "$spawn/prompt.md" "$work/artifact.md"
cmp "$spawn/prompt.md" "$spawn/result.json"
[ "$(cat "$spawn/stderr.log")" = diagnostic ]
[ "$(cat "$spawn/runner/exit-code")" = 0 ]
[ "$(cat "$spawn/runner/artifact")" = present ]
[ -s "$spawn/runner/finished" ]
expect_exit 64 transport "$work" "$spawn" result.json - -- true

attempt stale
expect_exit 64 transport "$work" "$spawn" result.json "$work/artifact.md" -- sh -c 'exit 99'
[ ! -d "$spawn/runner" ]
cmp "$spawn/prompt.md" "$work/artifact.md"

attempt failure
expect_exit 23 transport "$work" "$spawn" events.jsonl "$work/missing.md" -- sh -c 'printf partial; printf error >&2; exit 23'
[ "$(cat "$spawn/events.jsonl")" = partial ]
[ "$(cat "$spawn/stderr.log")" = error ]
[ "$(cat "$spawn/runner/exit-code")" = 23 ]

# The child waits for the visible progress before finishing: a buffered display
# cannot pass this case. JSONL capture must still be byte-for-byte unchanged.
attempt live
expect_exit 0 transport "$work" "$spawn" events.jsonl "$work/live.md" -- sh -c '
    printf "%s\n" "{\"type\":\"assistant\"}"
    n=0
    until grep -q "maw: assistant" "$2"; do
        n=$((n + 1)); [ "$n" -lt 10 ] || exit 19
        sleep 1
    done
    printf "%s\n" "{\"type\":\"assistant\"}"
    sleep 1
    printf "%s\n" "{\"type\":\"result\"}"
    printf done > "$1"
' fixture "$work/live.md" "$test_root/live.log" > "$test_root/live.log"
grep -q 'maw: result' "$test_root/live.log"
printf '%s\n' '{"type":"assistant"}' '{"type":"assistant"}' '{"type":"result"}' > "$test_root/expected-live.jsonl"
cmp "$test_root/expected-live.jsonl" "$spawn/events.jsonl"
[ "$(grep -c 'maw: assistant' "$test_root/live.log")" -eq 1 ]
printf '%s\n' '{"type":"assistant"}' '{"type":"result"}' > "$test_root/expected.jsonl"

# MAW_RUNNER_PROGRESS=0 drops the event stream but keeps start/exit lines and capture.
attempt quiet
MAW_RUNNER_PROGRESS=0 expect_exit 0 transport "$work" "$spawn" events.jsonl "$work/quiet.md" -- sh -c '
    printf "%s\n" "{\"type\":\"assistant\"}"
    sleep 2
    printf "%s\n" "{\"type\":\"result\"}"
    printf done > "$1"
' fixture "$work/quiet.md" > "$test_root/quiet.log"
[ "$(grep -c '^maw: ' "$test_root/quiet.log")" -eq 2 ]
grep -q 'maw: starting external process' "$test_root/quiet.log"
grep -q 'maw: process exited 0; artifact present' "$test_root/quiet.log"
cmp "$test_root/expected.jsonl" "$spawn/events.jsonl"

# Closing the host stdout reader must not break the provider or truncate capture.
attempt closed-reader
(
    expect_exit 0 transport "$work" "$spawn" events.jsonl "$work/closed-reader.md" -- sh -c '
        sleep 1
        printf "%s\n" "{\"type\":\"assistant\"}"
        sleep 1
        printf "%s\n" "{\"type\":\"result\"}"
        printf survived > "$1"
    ' fixture "$work/closed-reader.md"
    printf completed > "$test_root/wrapper-completed"
) | head -n 1
[ -f "$test_root/wrapper-completed" ]
[ "$(cat "$work/closed-reader.md")" = survived ]
cmp "$test_root/expected.jsonl" "$spawn/events.jsonl"
count=$((count + 1))

attempt umask
expected_umask=$(umask)
expect_exit 0 transport "$work" "$spawn" result.json "$work/umask.md" -- sh -c 'umask > "$1"' fixture "$work/umask.md"
[ "$(cat "$work/umask.md")" = "$expected_umask" ]

for status in 64 65; do
    attempt "child-$status"
    expect_exit "$status" transport "$work" "$spawn" events.jsonl - -- sh -c 'exit "$1"' fixture "$status"
    [ "$(cat "$spawn/runner/exit-code")" = "$status" ]
done

attempt missing
expect_exit 65 transport "$work" "$spawn" result.json "$work/missing.md" -- true
[ "$(cat "$spawn/runner/exit-code")" = 0 ]
[ "$(cat "$spawn/runner/artifact")" = missing ]

attempt empty
expect_exit 65 transport "$work" "$spawn" result.json "$work/empty.md" -- sh -c ': > "$1"' fixture "$work/empty.md"

attempt materialize
expect_exit 0 transport "$work" "$spawn" result.json - -- sh -c 'printf final-message'
[ "$(cat "$spawn/runner/artifact")" = materialize ]
[ "$(cat "$spawn/result.json")" = final-message ]

attempt unavailable
expect_exit 127 transport "$work" "$spawn" result.json - -- maw-no-such-provider-command
[ "$(cat "$spawn/runner/exit-code")" = 127 ]

attempt badcapture
expect_exit 64 transport "$work" "$spawn" ../escape - -- true
[ ! -e "$test_root/escape" ]

attempt relative
expect_exit 64 transport "$work" "$spawn" result.json relative.md -- true

attempt noprompt
mv "$spawn/prompt.md" "$spawn/other.md"
expect_exit 64 transport "$work" "$spawn" result.json - -- true

attempt badcwd
expect_exit 64 transport "$test_root/absent" "$spawn" result.json - -- true

# A regular stage has no raw-prompt fallback. Check both system transports
# against all installed raw roles with local stand-ins, not live model calls.
helper="$repo/skills/maw-execute-task/scripts/stage-system.py"
blockfile="$repo/skills/maw-execute-task/scripts/engineering_character.md"
digest=$("$py" -I "$helper" digest)
mutated_skill="$test_root/mutated-skill"
cp -R "$repo/skills/maw-execute-task" "$mutated_skill"
mutated_runner="$mutated_skill/scripts/runner.sh"
attempt old-invocation
expect_exit 64 sh "$runner" "$work" "$spawn" result.json - -- sh -c 'exit 99'
attempt stale-digest
mv "$mutated_skill/scripts/engineering_character.md" "$test_root/original-block.md"
printf '%s\n' '<engineering_character>' 'changed after preflight' '</engineering_character>' > "$mutated_skill/scripts/engineering_character.md"
expect_exit 64 sh "$mutated_runner" --stage claude qa "$digest" "$work" "$spawn" result.json - -- sh -c 'exit 99'
[ ! -e "$spawn/runner/started" ]
attempt missing-source
rm "$mutated_skill/scripts/engineering_character.md"
expect_exit 64 sh "$mutated_runner" --stage claude qa "$digest" "$work" "$spawn" result.json - -- sh -c 'exit 99'
[ ! -e "$spawn/runner/started" ]
attempt missing-role
expect_exit 64 sh "$runner" --stage claude missing-role "$digest" "$work" "$spawn" result.json - -- sh -c 'exit 99'
[ ! -e "$spawn/runner/started" ]
cat > "$test_root/mock-provider" <<'SH'
#!/bin/sh
exec "$MAW_FIXTURE_PY" -I -c '
import json, os, sys
from pathlib import Path
if os.environ["MAW_FIXTURE_KIND"] == "codex":
    assert sys.argv[1:] == ["-c", "project_doc_max_bytes=0"]
    key, value = (Path(os.environ["CODEX_HOME"]) / "config.toml").read_text(encoding="utf-8").split(" = ", 1)
    assert key == "developer_instructions"
    instructions = json.loads(value).encode("utf-8")
else:
    assert sys.argv[1] == "--append-system-prompt-file"
    instructions = Path(sys.argv[2]).read_bytes()
block = Path(os.environ["MAW_FIXTURE_BLOCK"]).read_bytes().replace(b"\r\n", b"\n").rstrip(b"\n")
body = Path(os.environ["MAW_FIXTURE_BODY"]).read_bytes().replace(b"\r\n", b"\n")
assert instructions == block + b"\n\n" + body
assert sys.stdin.buffer.read() == Path(os.environ["MAW_FIXTURE_PROMPT"]).read_bytes()
' "$@"
SH
chmod +x "$test_root/mock-provider"
MAW_FIXTURE_PY="$py"; export MAW_FIXTURE_PY
for body in "$repo/skills/maw-execute-task/agents/"*.md; do
    stem=$(basename "$body" .md)
    for route in claude claudex deepseek kimi codex; do
        attempt "$route-$stem"
        kind=claude
        if [ "$route" = codex ]; then
            kind=codex
            mkdir "$spawn/codex-home"
        fi
        MAW_FIXTURE_KIND="$kind" MAW_FIXTURE_BODY="$body" MAW_FIXTURE_PROMPT="$spawn/prompt.md" MAW_FIXTURE_BLOCK="$blockfile" \
            expect_exit 0 sh "$runner" --stage "$kind" "$stem" "$digest" "$work" "$spawn" result.json - -- "$test_root/mock-provider"
    done
done

# pctx-sleep.sh fixtures: overflow, refs, holder, restore, validate, migrate-check.
pctx="$repo/skills/maw-execute-task/scripts/pctx-sleep.sh"
mkdir "$test_root/pctx space"
pt="$test_root/pctx space"
out="$pt/out"
lines() { i=0; while [ "$i" -lt "$2" ]; do echo "line $i"; i=$((i + 1)); done > "$1"; }
code="$pt/code"
ov="$code/maw/project-context"
mkdir -p "$code/src" "$code/skills/x/scripts" "$ov/domains" "$ov/archive"
printf 'fn verify_token() {}\n' > "$code/src/here.rs"
printf 'echo\n' > "$code/skills/x/scripts/runner.sh"
cat > "$ov/domains/core.md" <<'MD'
# Core
## Invariants
- `src/here.rs` and `src/gone.rs`
- `verify_token` `dead_fn_name` `make`
- `runner.sh` `src/here.rs:12` `src/**` `maw/settings.json`
## Risk lessons
- old lesson
MD
(cd "$code" && git init -q && git add -A)

# T1-T3: check
export MAW_PCTX_DOMAIN_MAX=5 MAW_PCTX_TOTAL_MAX=1000
mkdir -p "$pt/c1/domains"
lines "$pt/c1/domains/a.md" 5
expect_exit 0 sh "$pctx" check "$pt/c1" > "$out"; [ ! -s "$out" ]
lines "$pt/c1/domains/a.md" 6
expect_exit 10 sh "$pctx" check "$pt/c1" > "$out"; grep -q 'overflow file=domains/a.md' "$out"
export MAW_PCTX_TOTAL_MAX=10
mkdir -p "$pt/c3/domains" "$pt/c3/archive"
lines "$pt/c3/domains/a.md" 4; lines "$pt/c3/README.md" 2; lines "$pt/c3/archive/a.md" 100
expect_exit 0 sh "$pctx" check "$pt/c3" > "$out"; [ ! -s "$out" ]
lines "$pt/c3/README.md" 8
expect_exit 10 sh "$pctx" check "$pt/c3" > "$out"; grep -q 'file=TOTAL' "$out"
unset MAW_PCTX_DOMAIN_MAX MAW_PCTX_TOTAL_MAX

# T4: an absent overlay is a no-op for every subcommand
na="$pt/absent"
expect_exit 0 sh "$pctx" check "$na" > "$out"; [ ! -s "$out" ]
expect_exit 0 sh "$pctx" refs "$na" "$code" > "$out"; [ ! -s "$out" ]
expect_exit 0 sh "$pctx" restore "$na" "$code" "$pt" > "$out"; [ ! -s "$out" ]
expect_exit 0 sh "$pctx" restore --dry-run "$na" "$code" "$pt" > "$out"; [ ! -s "$out" ]
expect_exit 0 sh "$pctx" validate "$na" "$code" > "$out"; [ ! -s "$out" ]
expect_exit 0 sh "$pctx" migrate-check "$na" "$pt/c1" > "$out"; [ ! -s "$out" ]
expect_exit 0 sh "$pctx" state "$na" TASK-1 ok > "$out"; [ ! -s "$out" ]
[ "$(sh "$pctx" untagged "$na")" = untagged=0 ]
[ ! -e "$na" ]

# T5 + T18: refs reports only real misses
expect_exit 0 sh "$pctx" refs "$ov" "$code" > "$out"
[ "$(wc -l < "$out" | tr -d ' ')" = 2 ]
grep -q '^missing domains/core.md:3 src/gone.rs$' "$out"
grep -q '^missing domains/core.md:4 dead_fn_name$' "$out"
cat > "$ov/domains/extra.md" <<'MD'
- `src/gone.rs:12` `./src/gone2.rs` `gone_fn()` `gpt-5.5` `1.0` `self.health` `obj.verify_token`
MD
printf 'self.health = 1
' > "$code/src/obj.rs"; (cd "$code" && git add -A)
expect_exit 0 sh "$pctx" refs "$ov" "$code" > "$out"
grep -q '^missing domains/extra.md:1 src/gone.rs:12$' "$out"
grep -q '^missing domains/extra.md:1 \./src/gone2.rs$' "$out"
grep -q '^missing domains/extra.md:1 gone_fn()$' "$out"
grep -q '^missing domains/extra.md:1 obj.verify_token$' "$out"
[ "$(grep -c 'extra.md' "$out")" = 4 ]
rm "$ov/domains/extra.md"
mkdir "$pt/nogit"; expect_exit 2 sh "$pctx" refs "$ov" "$pt/nogit" 2> /dev/null

# T6: holder
expect_exit 0 sh "$pctx" holder "$code" 'src/here.rs#verify_token'
expect_exit 1 sh "$pctx" holder "$code" 'src/here.rs#nope'
expect_exit 1 sh "$pctx" holder "$code" maw/project-context/x.md

# T7-T10, T19: restore
task="$pt/TASK-007"
mkdir "$task"
arch_entry() { printf -- '- [lesson class=float-eq] compare with eps | archived: 2026-01-01 | reason: enforced | holder: %s\n' "$1" > "$ov/archive/core.md"; }
arch_entry 'src/here.rs#verify_token'
printf 'finding class=float-eq here\n' > "$task/QA_REPORT.md"
expect_exit 0 sh "$pctx" restore "$ov" "$code" "$task" > "$out"
grep -q '^restored=1 ' "$out"
grep -q '^- \[lesson class=float-eq\] compare with eps | restored: .* by TASK-007 reason=miss holder=[^ ]*$' "$ov/domains/core.md"
[ "$(tail -n 1 "$ov/domains/core.md" | cut -c1-24)" = '- [lesson class=float-eq' ]
[ ! -s "$ov/archive/core.md" ]
git -C "$code" checkout -q -- maw/project-context/domains/core.md
arch_entry 'src/here.rs#verify_token'
printf 'touches src/here.rs only\n' > "$task/QA_REPORT.md"
before=$(cksum "$ov/domains/core.md" "$ov/archive/core.md")
expect_exit 0 sh "$pctx" restore "$ov" "$code" "$task" > "$out"
grep -q '^candidate float-eq src/here.rs#verify_token$' "$out"
[ "$before" = "$(cksum "$ov/domains/core.md" "$ov/archive/core.md")" ]
arch_entry 'src/deleted.rs'
printf 'nothing\n' > "$task/QA_REPORT.md"
expect_exit 0 sh "$pctx" restore "$ov" "$code" "$task" > "$out"
grep -q 'reason=holder-missing holder=[^ ]*$' "$ov/domains/core.md"
git -C "$code" checkout -q -- maw/project-context/domains/core.md
arch_entry 'src/here.rs#verify_token'
printf 'class=float-eq\n' > "$task/QA_REPORT.md"
before=$(cksum "$ov/domains/core.md" "$ov/archive/core.md")
expect_exit 0 sh "$pctx" restore --dry-run "$ov" "$code" "$task" > "$out"
grep -q '^would-restore float-eq reason=miss$' "$out"
[ "$before" = "$(cksum "$ov/domains/core.md" "$ov/archive/core.md")" ]
printf 'class=float-eq-strict\n' > "$task/QA_REPORT.md"
expect_exit 0 sh "$pctx" restore "$ov" "$code" "$task" > "$out"
grep -q '^restored=0 ' "$out"
[ "$before" = "$(cksum "$ov/domains/core.md" "$ov/archive/core.md")" ]

# T11, T12, T17: validate
mkdir -p "$pt/v/domains"
printf '## Invariants\n- a\n## Procedures\n- b\n## Risk lessons\n- c\n  - sub\n' > "$pt/v/domains/d.md"
expect_exit 0 sh "$pctx" validate "$pt/v" "$code"
mkdir "$pt/v/archive"
printf -- '- [lesson class=x] t | archived: 2026-01-01 | reason: r\n' > "$pt/v/archive/d.md"
expect_exit 1 sh "$pctx" validate "$pt/v" "$code" > "$out"
printf -- '- [lesson class=untagged] t | archived: 2026-01-01 | reason: r | holder: src/here.rs\n' > "$pt/v/archive/d.md"
expect_exit 1 sh "$pctx" validate "$pt/v" "$code" > "$out"
rm -r "$pt/v/archive"
printf '## Risk lessons\n- [law] always x\n- [lesson class=a-b] y\n' > "$pt/v/domains/d.md"
expect_exit 0 sh "$pctx" validate "$pt/v" "$code"

# T14: untagged counts only top-level untagged bullets in the tagged sections
printf '## Invariants\n- a\n- [law] b\n  - sub\n## Risk lessons\n- c\n- d\n## Pointers\n- e\n' > "$pt/v/domains/d.md"
[ "$(sh "$pctx" untagged "$pt/v")" = untagged=3 ]

# T15-T16: migrate-check
mkdir -p "$pt/mb/domains" "$pt/ma/domains"
printf '## Invariants\n- keep `tok` here\n- two\n' > "$pt/mb/domains/d.md"
printf '## Invariants\n- [law] keep `tok` here\n- [lesson class=z] two\n' > "$pt/ma/domains/d.md"
expect_exit 0 sh "$pctx" migrate-check "$pt/mb" "$pt/ma"
mkdir "$pt/ma/archive"; printf 'x\n' > "$pt/ma/archive/x.md"
expect_exit 1 sh "$pctx" migrate-check "$pt/mb" "$pt/ma" > "$out"; grep -q '^changed archive/x.md$' "$out"
rm -r "$pt/ma/archive"
printf '## Invariants\n- [law] keep here\n- [lesson class=z] two\n' > "$pt/ma/domains/d.md"
expect_exit 1 sh "$pctx" migrate-check "$pt/mb" "$pt/ma" > "$out"; grep -q '^changed domains/d.md$' "$out"
printf '## Invariants
- [lesson class=a] keep
' > "$pt/mb/domains/d.md"
printf '## Invariants
- [law] keep
' > "$pt/ma/domains/d.md"
expect_exit 1 sh "$pctx" migrate-check "$pt/mb" "$pt/ma" > "$out"; grep -q '^changed domains/d.md$' "$out"

# Both surfaces and a second install must ship the exact runner and role bodies.
mkdir "$test_root/install space"
(
    cd "$test_root/install space"
    sh "$repo/install.sh" --all --with-reason --with-selfreview > "$test_root/install.log"
    sh "$repo/install.sh" --all --with-reason --with-selfreview >> "$test_root/install.log"
    for skill in maw-reason maw-selfreview; do
        cmp "$repo/skills/$skill/SKILL.md" ".claude/skills/$skill/SKILL.md"
        for body in "$repo/skills/$skill/agents/"*.md; do
            cmp "$body" ".claude/skills/$skill/agents/$(basename "$body")"
        done
        [ ! -e ".agents/skills/$skill" ]
    done
    grep -qx 'tools: Read, Grep, Glob' .claude/agents/maw-explorer.md
    grep -qx 'model: haiku' .claude/agents/maw-explorer.md
    grep -qx 'effort: low' .claude/agents/maw-explorer.md
    natives=0
    for body in "$repo/skills/maw-execute-task/agents/"*.md; do
        stem=$(basename "$body" .md)
        if [ "$stem" = explorer ]; then
            "$py" -I "$helper" verify-native "$digest" .claude/agents/maw-explorer.md
        else
            for variant in -low -medium -high -xhigh -max; do
                "$py" -I "$helper" verify-native "$digest" ".claude/agents/maw-$stem$variant.md"
                natives=$((natives + 1))
            done
        fi
    done
    [ "$natives" -eq 45 ]
    printf '%s\n' '---' 'name: mock' '---' 'role without prefix' > "$test_root/stale-native.md"
    expect_exit 1 "$py" -I "$helper" verify-native "$digest" "$test_root/stale-native.md"
    for tier in quick medium 'very thorough'; do
        grep -Fq "| \`$tier\` |" .claude/agents/maw-explorer.md
    done
    for surface in .claude .agents; do
        cmp "$repo/skills/maw-execute-task/SKILL.md" "$surface/skills/maw-execute-task/SKILL.md"
        cmp "$repo/skills/maw-execute-task/scripts/adaptive-route.py" "$surface/skills/maw-execute-task/scripts/adaptive-route.py"
        cmp "$repo/skills/maw-execute-task/scripts/spawn-ticket.py" "$surface/skills/maw-execute-task/scripts/spawn-ticket.py"
        cmp "$runner" "$surface/skills/maw-execute-task/scripts/runner.sh"
        cmp "$helper" "$surface/skills/maw-execute-task/scripts/stage-system.py"
        cmp "$blockfile" "$surface/skills/maw-execute-task/scripts/engineering_character.md"
        [ "$("$py" -I "$surface/skills/maw-execute-task/scripts/stage-system.py" digest)" = "$digest" ]
        cmp "$spawn_dirs" "$surface/skills/maw-execute-task/scripts/spawn-dir.sh"
        cmp "$validator" "$surface/skills/maw-execute-task/scripts/stage-completion.sh"
        cmp "$pctx" "$surface/skills/maw-execute-task/scripts/pctx-sleep.sh"
        cmp "$repo/skills/maw-execute-task/scripts/stage-metrics.py" "$surface/skills/maw-execute-task/scripts/stage-metrics.py"
        cmp "$repo/skills/maw-execute-task/scripts/discover-providers.py" "$surface/skills/maw-execute-task/scripts/discover-providers.py"
        for body in "$repo"/skills/maw-execute-task/agents/*.md; do
            cmp "$body" "$surface/skills/maw-execute-task/agents/$(basename "$body")"
        done
    done
)
# A Git checkout receives the prefix in native roles even when they are tracked.
mkdir "$test_root/git-install"
(
    cd "$test_root/git-install"
    git init -q
    sh "$repo/install.sh" --claude > "$test_root/git-install.log"
    "$py" -I "$helper" verify-native "$digest" .claude/agents/maw-qa-low.md
    git add .claude/agents/maw-qa-low.md .claude/skills/maw-execute-task/scripts/stage-system.py .claude/skills/maw-execute-task/scripts/engineering_character.md
    sh "$repo/install.sh" --claude >> "$test_root/git-install.log"
    "$py" -I "$helper" verify-native "$digest" .claude/agents/maw-qa-low.md
)
# Exercise remote downloads with a fake curl that can leave partial files.
mkdir "$test_root/mock-bin" "$test_root/remote-install"
cat > "$test_root/mock-bin/curl" <<'EOF'
#!/bin/sh
while [ "$#" -gt 3 ]; do shift; done
src=${1#*/main/}
case "$src" in
    */stage-completion.sh)
        already=0
        [ ! -s "$MOCK_CALLS" ] || already=1
        printf '%s\n' "$src" >> "$MOCK_CALLS"
        if [ "$already" -eq 0 ] || [ "${MOCK_FAIL:-0}" -ne 0 ]; then
            printf partial > "$3"
            if [ "${MOCK_FAIL:-0}" -ne 0 ]; then exit "$MOCK_FAIL"; fi
            exit 35
        fi
        [ ! -e "$3" ] || exit 99 ;;
esac
cp "$MOCK_REPO/$src" "$3"
EOF
chmod +x "$test_root/mock-bin/curl"
(
    cd "$test_root/remote-install"
    export PATH="$test_root/mock-bin:$PATH" FORCE_REMOTE=1 MOCK_REPO="$repo" MOCK_CALLS="$test_root/curl-calls"
    installed=.agents/skills/maw-execute-task/scripts/stage-completion.sh
    expect_exit 0 env MOCK_FAIL=0 sh "$repo/install.sh" --codex
    [ "$(wc -l < "$MOCK_CALLS")" -eq 2 ]
    cmp "$validator" "$installed"
    grep -Fq '.agents/skills/maw-execute-task/SKILL.md' AGENTS.md
    [ ! -e CLAUDE.md ]
    printf 'keep project rules\n' > AGENTS.md
    cmp "$repo/skills/maw-execute-task/scripts/adaptive-route.py" .agents/skills/maw-execute-task/scripts/adaptive-route.py
    cmp "$repo/skills/maw-execute-task/scripts/spawn-ticket.py" .agents/skills/maw-execute-task/scripts/spawn-ticket.py
    for failure in 35 60; do
        printf 'previous install\n' > "$installed"
        : > "$MOCK_CALLS"
        expect_exit "$failure" env MOCK_FAIL="$failure" sh "$repo/install.sh" --codex
        expected=1; [ "$failure" -ne 35 ] || expected=3
        [ "$(wc -l < "$MOCK_CALLS")" -eq "$expected" ]
        grep -qx 'previous install' "$installed"
        [ "$(cat AGENTS.md)" = 'keep project rules' ]
    done
    printf '%s\n' "$count" > "$test_root/remote-count"
)
count=$(cat "$test_root/remote-count")
printf 'PASS: %s runner, completion, pctx-sleep and download cases; both installation surfaces and reinstall\n' "$count"
