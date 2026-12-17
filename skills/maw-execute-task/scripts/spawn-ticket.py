"""One background dispatch per task across worktrees. No process or verdict inference."""
import argparse
from pathlib import Path
import re
import secrets
import sys


def current(directory):
    if directory.is_symlink() or directory.resolve() != directory:
        raise ValueError('indirect ticket path')
    try:
        records = list(directory.iterdir())
    except FileNotFoundError:
        return None
    if len(records) != 1:
        raise ValueError('incomplete or conflicting ticket; reconcile before dispatch')
    record = records[0]
    if (record.is_symlink() or not record.is_dir() or record.resolve() != record
            or not re.fullmatch(r'[0-9a-f]{32}', record.name)):
        raise ValueError('invalid ticket; preserve for reconciliation')
    marker = record / 'claimed'
    if marker.is_symlink() or (marker.exists() and not marker.is_dir()):
        raise ValueError('invalid claim; reconcile before dispatch')
    return record


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('common', type=Path)
    p.add_argument('task')
    p.add_argument('action', choices=('status', 'open', 'claim', 'release'))
    p.add_argument('token', nargs='?')
    args = p.parse_args()
    # Shell substitution and read strip LF but may leave a CR in the token.
    sys.stdout.reconfigure(newline='\n')
    if not args.common.is_absolute() or not args.common.is_dir() or not re.fullmatch('TASK-[0-9]{3,}', args.task):
        raise ValueError('expected absolute common Git directory and canonical task ID')
    directory = args.common.resolve() / ('maw-' + args.task + '.spawn')
    if args.action in ('open', 'status'):
        if args.token is not None:
            raise ValueError('unexpected token')
        if args.action == 'status':
            record = current(directory)
            if record is None:
                print('idle')
            else:
                print('processing' if (record / 'claimed').is_dir() else 'pending')
            return
        token = secrets.token_hex(16)
        directory.mkdir(mode=0o700)
        (directory / token).mkdir(mode=0o700)
        print(token)
        return

    record = current(directory)
    if record is None or record.name != args.token:
        raise ValueError('stale or foreign attempt')
    marker = record / 'claimed'
    if args.action == 'claim':
        # mkdir is the only claim step. Concurrent renames can both succeed on Windows.
        marker.mkdir(mode=0o700)
    else:
        if not marker.is_dir():
            raise ValueError('unclaimed attempt')
        # Retire this generation before removing the marker: a delayed claim
        # must never recreate it, even while the next attempt is opening.
        retired = record.with_suffix('.closing')
        record.rename(retired)
        (retired / 'claimed').rmdir()
        retired.rmdir()
        directory.rmdir()


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        # Avoid echoing the private token from an OS exception's filename.
        message = type(error).__name__ if isinstance(error, OSError) else str(error)
        raise SystemExit('maw spawn ticket: ' + message)
