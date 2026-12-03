#!/bin/sh
# Private temp paths for one orchestrator run. No discovery or stale-dir cleanup.
set -eu
umask 077
refuse() { printf 'maw spawn-dir: %s\n' "$1" >&2; exit 64; }
tmp=$(CDPATH= cd -- "${TMPDIR:-/tmp}" && pwd -P) || refuse 'invalid temp parent'

if [ "$#" -eq 1 ] && [ "$1" = open ]; then
    exec mktemp -d "${tmp%/}/maw-run.XXXXXXXXXX"
fi
[ "$#" -ge 2 ] || refuse 'expected open, new ROOT, release ROOT ATTEMPT or close ROOT'
root=$2
[ "${root%/*}" = "${tmp%/}" ] || refuse 'invalid run root'
case "${root##*/}" in maw-run.??????????) ;; *) refuse 'invalid run name' ;; esac
[ -d "$root" ] && [ ! -L "$root" ] || refuse 'run root missing or linked'
case "$1:$#" in
    new:2) exec mktemp -d "$root/attempt.XXXXXXXXXX" ;;
    close:2) exec rmdir -- "$root" ;;  # Never recursive; retained attempts survive.
    release:3)
        attempt=$3
        [ "${attempt%/*}" = "$root" ] || refuse 'attempt belongs to a different root'
        case "${attempt##*/}" in attempt.??????????) ;; *) refuse 'invalid attempt name' ;; esac
        [ -d "$attempt" ] && [ ! -L "$attempt" ] || refuse 'attempt missing or linked'
        # Host joins the entire process tree and harvests first. Refuse even a
        # locally owned attempt if the runner started but did not finish bookkeeping.
        if [ -e "$attempt/runner" ] && [ ! -s "$attempt/runner/artifact" ]; then
            refuse 'runner has no terminal record; preserve the attempt'
        fi
        exec rm -rf -- "$attempt" ;;
    *) refuse 'invalid operation or arguments' ;;
esac
