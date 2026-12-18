"""Check one adaptive decision and optional host write inputs, never a verdict."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

PLAN = ('clarifier', 'premise-challenge', 'planner', 'plan-reviewer-1', 'plan-reviewer-2')
CODE = ('implementer', 'code-reviewer', 'fixer', 'qa')
AUTHORS = ('planner', 'implementer', 'fixer')


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('duplicate snapshot field')
    return fields


def worker_profiles(path, engineer):
    # Only distinguish pins from delegation defaults. Step 0.6 still resolves
    # task overrides, clamps the effective profile and verifies the launcher.
    data = json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_fields)
    if not isinstance(data, dict) or data.get('adaptive_sequential') is not True:
        raise ValueError('adaptive routing is not enabled')
    if data.get('orchestrator_role', 'dispatcher') != ('engineer' if engineer else 'dispatcher'):
        raise ValueError('orchestrator role mismatch')
    agents = data.get('agents', {})
    fallback = data.get('worker_fallback', {})
    if not isinstance(agents, dict) or not isinstance(fallback, dict) or (fallback and not engineer):
        raise ValueError('invalid worker configuration')
    required = {'provider', 'model', 'effort'}
    for stem, profile in fallback.items():
        if stem not in AUTHORS or stem in agents:
            raise ValueError('expected an unpinned author role')
        if (not isinstance(profile, dict) or not required.issubset(profile)
                or set(profile) - required - {'launcher'}
                or not all(isinstance(v, str) and v.strip() for v in profile.values())
                or profile['provider'] not in ('claude', 'codex')):
            raise ValueError('invalid worker profile: ' + stem)
        if 'launcher' in profile and (profile['provider'] != 'claude' or not Path(profile['launcher']).is_absolute()):
            raise ValueError('worker launcher requires claude and an absolute path')
    return agents, fallback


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


def verify_host(stage, context_id, basis, accepted):
    snapshot = json.load(sys.stdin.buffer, object_pairs_hook=unique_fields)
    fields = {'task', 'context'}
    if stage != 'planner':
        fields.update(('inputs', 'targets'))
    if not isinstance(snapshot, dict) or set(snapshot) != fields:
        raise ValueError('expected ' + ', '.join(sorted(fields)))
    task = snapshot['task']
    if not isinstance(task, str) or not re.fullmatch('TASK-[0-9]{3,}', task):
        raise ValueError('invalid task ID')
    context = snapshot['context']
    if (not isinstance(context, dict) or set(context) - {'system_sha256', 'extra_domains', 'pages'}
            or not isinstance(context.get('system_sha256'), str)
            or not re.fullmatch('[a-f0-9]{64}', context['system_sha256'])
            or not isinstance(context.get('pages'), list)):
        raise ValueError('expected a pinned system digest and host context pages')
    domains = context.get('extra_domains', [])
    if not isinstance(domains, list) or not all(isinstance(d, str) for d in domains):
        raise ValueError('expected a list of additional domain names')
    if stage != 'planner':
        verify_snapshot(snapshot, basis, stage, accepted)

    helper = Path(__file__).resolve().with_name('stage-system.py')
    result = subprocess.run(
        [sys.executable, '-I', str(helper), 'verify-host', context['system_sha256'], task,
         stage, context_id, *('--domain=' + d for d in domains)],
        input=json.dumps(context['pages']).encode(), capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode('utf-8', 'replace').strip())
    summary = json.loads(result.stdout)
    if (not isinstance(summary, dict) or set(summary) != {'sha256', 'pages', 'sources'}
            or summary['pages'] != len(context['pages']) or not summary['pages']
            or not isinstance(summary['sha256'], str) or not re.fullmatch('[a-f0-9]{64}', summary['sha256'])
            or not isinstance(summary['sources'], list)
            or summary['sources'][:2] != ['scripts/engineering_character.md', f'agents/{stage}.md']):
        raise ValueError('invalid host context verification result')
    return summary


def verify_snapshot(snapshot, basis, stage, accepted):
    task, inputs, targets = snapshot['task'], snapshot['inputs'], snapshot['targets']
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
    p.add_argument('--settings', type=Path, action='append')
    p.add_argument('--worker-only', action='append', choices=AUTHORS, default=[])
    p.add_argument('--host-stage', action='append', choices=AUTHORS, default=[])
    p.add_argument('--write-basis', action='append', choices=('literal', 'reviewed'), default=[])
    p.add_argument('--context-id', action='append', default=[])
    p.add_argument('--host-planned', action='store_true')
    p.add_argument('--critical-history', action='store_true')
    p.add_argument('--qa-repair', action='store_true')
    p.add_argument('--operation', action='append', choices=('inspect', 'probe', 'restore'))
    args = p.parse_args()

    if len(args.context_id) != int(bool(args.host_stage)):
        p.error('supply exactly one --context-id for a host assignment only')
    fallback = {}
    if args.settings:
        if len(args.settings) != 1 or not args.settings[0].is_absolute():
            p.error('supply exactly one absolute settings path')
        try:
            agents, fallback = worker_profiles(args.settings[0], args.engineer)
        except (OSError, ValueError) as error:
            p.error(str(error))
        args.worker_only.extend(stem for stem, profile in agents.items() if profile != {})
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
    if args.operation:
        if len(args.operation) != 1 or args.host_stage or args.write_basis or not remaining:
            p.error('diagnostics must be a single non-stage operation with work pending')
        operation = args.operation[0]
        if operation != 'inspect' and (not args.engineer or plan_only or args.fixed or args.qa_repair):
            p.error('only inspection is available on this route')
        print(json.dumps({'mode': mode, 'next': operation, 'executor': 'host', 'pending': next_stage,
                          'stages': stages, 'risk': risk, 'product_write': False}))
        return
    executor = 'worker' if remaining else 'wrap-up'
    if args.host_stage:
        if (not args.engineer or plan_only or args.fixed or risk == 'critical'
                or args.qa_repair or next_stage in args.worker_only):
            p.error('this route requires a fresh worker')
        if args.host_stage != [next_stage]:
            p.error('exactly one host assignment must match the next stage')
        basis = None
        if next_stage in ('implementer', 'fixer'):
            basis = 'literal' if mode == 'small-fix' else 'reviewed'
            if args.write_basis != [basis]:
                p.error('host writing requires the matching write basis: ' + basis)
        try:
            context = verify_host(next_stage, args.context_id[0], basis, args.accepted)
        except (OSError, ValueError, RuntimeError) as error:
            p.error('invalid host assignment: ' + str(error))
        executor = 'host'
    if args.write_basis and (not args.host_stage or next_stage not in ('implementer', 'fixer')):
        p.error('write basis applies only to a host writer')
    decision = {'mode': mode, 'next': next_stage, 'stages': stages, 'executor': executor}
    if executor == 'host':
        decision['context'] = context
    if executor == 'worker' and next_stage in fallback:
        decision['worker_profile'] = 'worker_fallback.' + next_stage
    print(json.dumps(decision))


if __name__ == '__main__':
    main()
