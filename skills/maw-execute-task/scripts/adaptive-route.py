"""Check one adaptive decision and optional host write inputs, never a verdict."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

PLAN = ('clarifier', 'premise-challenge', 'planner', 'plan-reviewer-1', 'plan-reviewer-2')
CODE = ('implementer', 'code-reviewer', 'fixer', 'qa')


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('duplicate snapshot field')
    return fields


def verify_file(path, expected, allow_new=False):
    if path.resolve() != path or path.is_symlink():
        raise ValueError('indirect path in write snapshot')
    if expected == 'absent' and allow_new and not path.exists():
        return
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('expected a regular, unlinked file')
    if not isinstance(expected, str) or not re.fullmatch('[a-f0-9]{64}', expected):
        raise ValueError('invalid SHA-256 digest')
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('write snapshot changed: ' + path.name)


def verify_snapshot(basis, stage, accepted):
    snapshot = json.load(sys.stdin.buffer, object_pairs_hook=unique_fields)
    if not isinstance(snapshot, dict) or set(snapshot) != {'task', 'inputs', 'targets'}:
        raise ValueError('expected task, inputs and targets')
    task, inputs, targets = snapshot['task'], snapshot['inputs'], snapshot['targets']
    if not isinstance(task, str) or not re.fullmatch('TASK-[0-9]{3,}', task):
        raise ValueError('invalid task ID')
    required = {'task.md'}
    if basis == 'reviewed':
        required.update(('TASK_FINAL.md', 'PLAN_FINAL.md' if 'plan-reviewer-2' in accepted else 'PLAN_V2.md'))
    if stage == 'fixer':
        required.update(('IMPL_SUMMARY.md', 'IMPL_REVIEW.md'))
    if not isinstance(inputs, dict) or not required.issubset(inputs):
        raise ValueError('missing task, plan or review binding')
    root = Path.cwd().resolve()
    folder = root / 'maw' / 'tasks' / 'in_progress' / task
    for name, digest in inputs.items():
        if not re.fullmatch(r'[A-Za-z0-9_-]+\.md', name):
            raise ValueError('expected a task artifact basename')
        verify_file(folder / name, digest)
    if not isinstance(targets, dict) or not targets or (basis == 'literal' and len(targets) != 1):
        raise ValueError('invalid target count')
    for name, digest in targets.items():
        parts = name.split('/')
        if (':' in name or '\\' in name or parts[0].lower() == 'maw'
                or any(not part or part.endswith((' ', '.')) or part.lower() == '.git' for part in parts)):
            raise ValueError('expected a relative product path')
        verify_file(root / name, digest, allow_new=basis == 'reviewed')


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument('mode', choices=('full', 'small-fix', 'brainstorm', 'deep-research'))
    p.add_argument('risk', choices=('local', 'bounded', 'critical'))
    p.add_argument('--thin', action='store_true')
    p.add_argument('--fixed', action='store_true')
    p.add_argument('--require', nargs='+', action='append', choices=PLAN + CODE, default=[])
    p.add_argument('--accepted', nargs='+', action='append', choices=PLAN + CODE, default=[])
    p.add_argument('--clean-plan', action='store_true')
    p.add_argument('--clean-review', action='store_true')
    p.add_argument('--engineer', action='store_true')
    authors = ('planner', 'implementer', 'fixer')
    p.add_argument('--worker-only', action='append', choices=authors, default=[])
    p.add_argument('--host-stage', action='append', choices=authors, default=[])
    p.add_argument('--write-basis', action='append', choices=('literal', 'reviewed'), default=[])
    p.add_argument('--host-planned', action='store_true')
    p.add_argument('--critical-history', action='store_true')
    p.add_argument('--qa-repair', action='store_true')
    args = p.parse_args()

    mode = args.mode
    risk = 'critical' if args.critical_history else args.risk
    plan_only = mode in ('brainstorm', 'deep-research')
    args.accepted = [stage for group in args.accepted for stage in group]
    keep = set(args.accepted).union(*args.require)
    if args.clean_plan and 'plan-reviewer-1' not in args.accepted:
        p.error('clean plan requires an accepted first review')
    if args.clean_review and 'code-reviewer' not in args.accepted:
        p.error('clean review requires an accepted code review')

    if args.host_planned:
        if 'planner' not in args.accepted:
            p.error('host plan provenance requires an accepted plan')
        if plan_only or args.fixed or risk == 'critical':
            p.error('independent planning required; invalidate the host plan and its consumers')
    if args.qa_repair:
        if 'code-reviewer' not in args.accepted:
            p.error('QA repair requires the accepted code review')
        keep.add('fixer')

    if not plan_only:
        needs_plan = args.thin or risk != 'local' or keep.intersection(PLAN)
        if args.fixed and mode == 'small-fix' and needs_plan:
            p.error('fixed small-fix cannot cover this scope; stop for a routing decision')
        if not args.fixed:
            mode = 'full' if needs_plan else 'small-fix'

    stages = list(PLAN if mode != 'small-fix' else ())
    if 'clarifier' in stages and (mode == 'deep-research' or not (args.thin or 'clarifier' in keep)):
        stages.remove('clarifier')
    if not plan_only:
        if (mode == 'full' and not args.fixed and risk != 'critical'
                and args.clean_plan and 'plan-reviewer-2' not in keep):
            stages.remove('plan-reviewer-2')
        stages.extend(CODE)
        if not args.fixed and args.clean_review and 'fixer' not in keep:
            stages.remove('fixer')

    if not keep.issubset(stages):
        p.error('mode excludes a required or accepted stage')
    if stages[:len(args.accepted)] != args.accepted:
        p.error('checkpoints do not form a valid prefix; reconcile dependencies before dispatch')
    remaining = stages[len(args.accepted):]
    next_stage = remaining[0] if remaining else 'wrap-up'
    executor = 'worker' if remaining else 'wrap-up'
    if args.host_stage:
        if (not args.engineer or plan_only or args.fixed or risk == 'critical'
                or args.qa_repair or next_stage in args.worker_only):
            p.error('this route requires a fresh worker')
        if args.host_stage != [next_stage]:
            p.error('exactly one host assignment must match the next stage')
        if next_stage in ('implementer', 'fixer'):
            basis = 'literal' if mode == 'small-fix' else 'reviewed'
            if args.write_basis != [basis]:
                p.error('host writing requires the matching write basis: ' + basis)
            try:
                verify_snapshot(basis, next_stage, args.accepted)
            except (OSError, ValueError, RuntimeError) as error:
                p.error('invalid write snapshot: ' + str(error))
        executor = 'host'
    if args.write_basis and (not args.host_stage or next_stage not in ('implementer', 'fixer')):
        p.error('write basis applies only to a host writer')
    print(json.dumps({'mode': mode, 'next': next_stage, 'stages': stages, 'executor': executor}))


if __name__ == '__main__':
    main()
