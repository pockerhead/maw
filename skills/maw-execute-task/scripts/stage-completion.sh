#!/bin/sh
# Validate completion metadata for one freshly produced stage report.
set -eu
if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
    printf '%s\n' 'usage: stage-completion.sh implementer|fixer REPORT [SLICE]' >&2
    exit 64
fi
stage=$1
report=$2
slice=${3-}
case "$stage" in
    implementer) ;;
    fixer) [ "$#" -eq 2 ] || exit 64 ;;
    *) exit 64 ;;
esac
if [ "$#" -eq 3 ]; then
    case "$slice" in ''|0*|*[!0-9]*) exit 64 ;; esac
fi
[ -f "$report" ] && [ -r "$report" ] && [ -s "$report" ] && [ ! -L "$report" ] || exit 65
command -v awk >/dev/null 2>&1 || exit 64

# Read stdin: a report path is never interpreted as an awk option or assignment.
if result=$(LC_ALL=C awk -v stage="$stage" -v slice="$slice" '
BEGIN { active = (slice == "") }
{
    sub(/\r$/, "")
    sub(/[ \t]+$/, "")
    # Ignore metadata examples in ordinary Markdown fenced code blocks.
    if (match($0, /^ ? ? ?(```+|~~~+)/)) {
        run = substr($0, 1, RLENGTH)
        sub(/^ +/, "", run)
        char = substr(run, 1, 1)
        if (fence == "") { fence = char; width = length(run) }
        else if (char == fence && length(run) >= width && length($0) == RLENGTH) {
            if (active) last = NR
            fence = ""
        }
        next
    }
    if (fence != "") next
    if ($0 ~ /^##[ \t]+Slice([ \t]|$)/) {
        if (slice == "") wrong_scope = 1
        active = (slice != "" && $0 == "## Slice " slice)
        if (active) sections++
        next
    }
    if (slice != "" && $0 ~ /^#(#)?([ \t]|$)/) active = 0
    if (!active) next
    if ($0 !~ /^[ \t]*$/) last = NR
    if ($0 ~ /^Completion:/) { markers++; completion = $0; marker_line = NR }
    if ($0 ~ /^(> )?(\*\*)?Verdict:(\*\*)? PLAN_BLOCKED(\*\*)?$/) blockers++
}
END {
    if (wrong_scope || (slice != "" && sections != 1) || fence != "" || markers + blockers != 1) exit 65
    if (blockers && stage == "implementer") { print "PLAN_BLOCKED"; exit }
    if (marker_line != last) exit 65
    if (completion == "Completion: COMPLETE") { print "COMPLETE"; exit }
    if (completion == "Completion: INCOMPLETE") { print "INCOMPLETE"; exit }
    exit 65
}' < "$report"); then
    printf '%s\n' "$result"
else
    status=$?
    [ "$status" -eq 65 ] || exit 64
    printf '%s\n' 'invalid stage report: expected one completion or blocker marker in the assigned scope' >&2
    exit 65
fi
