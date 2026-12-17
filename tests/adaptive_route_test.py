"""Offline routing fixtures: only checkpoints already validated by the host."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/maw-execute-task/scripts/adaptive-route.py'
R1 = ['premise-challenge', 'planner', 'plan-reviewer-1']
PLAN = R1 + ['plan-reviewer-2']
CODE = ['implementer', 'code-reviewer']


class AdaptiveRoute(unittest.TestCase):
    def setUp(self):
        checkout = tempfile.TemporaryDirectory()
        self.addCleanup(checkout.cleanup)
        self.root = Path(checkout.name)
        self.task = self.root / 'maw/tasks/in_progress/TASK-007'
        self.task.mkdir(parents=True)
        self.inputs = {}
        for name in ('task.md', 'TASK_FINAL.md', 'PLAN_V2.md', 'PLAN_FINAL.md', 'IMPL_REVIEW.md', 'IMPL_SUMMARY.md'):
            (self.task / name).write_bytes(name.encode())
            self.inputs[name] = hashlib.sha256(name.encode()).hexdigest()
        (self.root / 'file with spaces').write_bytes(b'old')
        self.targets = {'file with spaces': hashlib.sha256(b'old').hexdigest()}

    def run_route(self, *args, refused=False, snapshot=None):
        if snapshot is None:
            snapshot = {'task': 'TASK-007', 'inputs': self.inputs, 'targets': self.targets}
        result = subprocess.run([sys.executable, '-I', str(SCRIPT), *args], cwd=self.root,
                                input=json.dumps(snapshot), capture_output=True, text=True, check=False)
        if refused:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')
            self.assertIn('error:', result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_existing_full_can_narrow_only_on_verified_local_scope(self):
        self.assertEqual(self.run_route('full', 'local')['mode'], 'small-fix')
        self.assertEqual(self.run_route('full', 'local', '--thin')['next'], 'clarifier')
        self.assertEqual(self.run_route('full', 'local', '--fixed')['next'], 'premise-challenge')
        self.assertEqual(self.run_route('full', 'local', '--require', 'planner')['next'], 'premise-challenge')

    def test_external_reader_discovered_before_first_edit(self):
        self.assertEqual(self.run_route('small-fix', 'local')['next'], 'implementer')
        self.assertEqual(self.run_route('small-fix', 'critical')['next'], 'premise-challenge')
        self.run_route('small-fix', 'critical', '--fixed', refused=True)
        self.run_route('small-fix', 'bounded', '--fixed', '--require', 'planner', refused=True)

    def test_second_review_needs_positive_exemption(self):
        args = ['--accepted', *R1]
        self.assertEqual(self.run_route('full', 'bounded', *args)['next'], 'plan-reviewer-2')
        for extra in [[], ['--fixed'], ['--require', 'plan-reviewer-2']]:
            risk = 'critical' if not extra else 'bounded'
            self.assertEqual(self.run_route('full', risk, *args, '--clean-plan', *extra)['next'], 'plan-reviewer-2')
        self.assertEqual(self.run_route('full', 'bounded', *args, '--clean-plan')['next'], 'implementer')

    def test_resume_only_missing_qa_and_never_repeat_completed_work(self):
        args = ['full', 'bounded', '--clean-plan', '--clean-review', '--accepted', *R1, *CODE]
        self.assertEqual(self.run_route(*args)['next'], 'qa')
        self.assertEqual(self.run_route(*args, 'qa')['next'], 'wrap-up')
        self.assertEqual(self.run_route('full', 'local', '--accepted', *PLAN, *CODE, 'fixer')['next'], 'qa')

    def test_fixer_is_not_skipped_on_verdict_alone(self):
        args = ['small-fix', 'local', '--accepted', *CODE]
        self.assertEqual(self.run_route(*args)['next'], 'fixer')
        self.assertEqual(self.run_route(*args, '--clean-review')['next'], 'qa')
        self.assertEqual(self.run_route(*args, '--clean-review', '--require', 'fixer')['next'], 'fixer')
        self.assertEqual(self.run_route(*args, '--clean-review', '--fixed')['next'], 'fixer')

    def test_plan_only_never_reaches_writers(self):
        for mode in ('brainstorm', 'deep-research'):
            self.assertEqual(self.run_route(mode, 'local', '--accepted', *R1, '--clean-plan')['next'], 'plan-reviewer-2')
            self.assertEqual(self.run_route(mode, 'critical', '--accepted', *PLAN)['next'], 'wrap-up')
            self.run_route(mode, 'local', '--require', 'implementer', refused=True)
        self.assertEqual(self.run_route('deep-research', 'bounded', '--thin')['next'], 'premise-challenge')

    def test_qa_repair_restores_fixer_after_clean_review(self):
        args = ['small-fix', 'local', '--require', 'fixer', '--accepted', *CODE]
        self.assertEqual(self.run_route(*args)['next'], 'fixer')
        self.assertEqual(self.run_route(*args, 'fixer')['next'], 'qa')
        self.assertEqual(self.run_route(*args, 'fixer', 'qa')['next'], 'wrap-up')

    def test_repeated_options_cannot_drop_requirements_or_progress(self):
        args = ['full', 'local', '--require', 'planner', '--require', 'qa']
        self.assertEqual(self.run_route(*args)['next'], 'premise-challenge')
        args = ['small-fix', 'local', '--accepted', 'implementer', '--accepted', 'code-reviewer']
        self.assertEqual(self.run_route(*args, '--clean-review')['next'], 'qa')

    def test_engineer_requires_explicit_seat_and_matching_next_stage(self):
        base = ['full', 'bounded', '--accepted', 'premise-challenge']
        self.assertEqual(self.run_route(*base)['executor'], 'worker')
        self.assertEqual(self.run_route(*base, '--engineer')['executor'], 'worker')
        self.run_route(*base, '--host-stage', 'planner', refused=True)
        self.run_route(*base, '--engineer', '--host-stage', 'implementer', '--write-basis', 'reviewed', refused=True)
        self.run_route(*base, '--engineer', '--host-stage', 'planner', '--fixed', refused=True)
        self.assertEqual(self.run_route(*base, '--engineer', '--host-stage', 'planner')['executor'], 'host')

    def test_pinned_or_disputed_stages_stay_delegated(self):
        base = ['full', 'bounded', '--engineer', '--worker-only', 'planner', '--worker-only', 'implementer']
        plan = [*base, '--accepted', 'premise-challenge']
        self.assertEqual(self.run_route(*plan)['executor'], 'worker')
        self.run_route(*plan, '--host-stage', 'planner', refused=True)
        self.run_route(*base, '--accepted', *PLAN, '--host-stage', 'implementer',
                       '--write-basis', 'reviewed', refused=True)
        self.assertEqual(self.run_route(*base, '--accepted', *PLAN, *CODE, '--clean-review')['next'], 'qa')

    def test_host_author_and_basis_must_be_unambiguous(self):
        args = ['full', 'local', '--engineer', '--host-stage', 'implementer', '--write-basis', 'literal']
        self.run_route(*args, '--host-stage', 'implementer', refused=True)
        self.run_route(*args, '--write-basis', 'literal', refused=True)

    def test_engineer_writes_only_after_matching_gate(self):
        write = ['--engineer', '--host-stage', 'implementer']
        local = ['full', 'local', *write]
        planned = ['full', 'bounded', '--accepted', *R1, '--clean-plan', *write]
        for args, basis, wrong in [(local, 'literal', 'reviewed'), (planned, 'reviewed', 'literal')]:
            self.run_route(*args, refused=True)
            self.run_route(*args, '--write-basis', wrong, refused=True)
            self.assertEqual(self.run_route(*args, '--write-basis', basis)['executor'], 'host')
        self.run_route('full', 'bounded', '--accepted', *R1, *write, '--write-basis', 'reviewed', refused=True)
        self.run_route('full', 'local', '--write-basis', 'literal', refused=True)

    def test_write_admission_checks_the_accepted_plan_and_live_tree(self):
        args = ['full', 'bounded', '--engineer', '--accepted', *R1, '--clean-plan',
                '--host-planned', '--host-stage', 'implementer', '--write-basis', 'reviewed']
        del self.inputs['PLAN_FINAL.md']
        self.assertEqual(self.run_route(*args)['executor'], 'host')
        for path in [self.task / 'task.md', self.task / 'TASK_FINAL.md', self.task / 'PLAN_V2.md',
                     self.root / 'file with spaces']:
            with self.subTest(path=path):
                original = path.read_bytes()
                path.write_bytes(b'drift')
                self.run_route(*args, refused=True)
                path.write_bytes(original)
                self.assertEqual(path.read_bytes(), original)
        self.run_route(*args, refused=True, snapshot={})
        del self.inputs['PLAN_V2.md']
        self.run_route(*args, refused=True)

    def test_local_and_planned_writes_have_different_scope(self):
        local = ['full', 'local', '--engineer', '--host-stage', 'implementer', '--write-basis', 'literal']
        planned = ['full', 'bounded', '--engineer', '--accepted', *PLAN,
                   '--host-stage', 'implementer', '--write-basis', 'reviewed']
        self.targets['new-file'] = 'absent'
        self.run_route(*local, refused=True)
        self.assertEqual(self.run_route(*planned)['executor'], 'host')
        (self.root / 'new-file').write_bytes(b'foreign')
        self.run_route(*planned, refused=True)
        self.assertEqual((self.root / 'new-file').read_bytes(), b'foreign')
        for name in ['../escape', 'maw/other', '.git/config', '/outside', 'C:/outside']:
            self.targets = {name: 'absent'}
            self.run_route(*planned, refused=True)
        self.targets = {}
        self.run_route(*local, refused=True)

    def test_fixer_requires_current_review_and_implementation(self):
        args = ['full', 'bounded', '--engineer', '--accepted', *PLAN, *CODE,
                '--host-stage', 'fixer', '--write-basis', 'reviewed']
        for name in ['IMPL_SUMMARY.md', 'IMPL_REVIEW.md', 'PLAN_FINAL.md']:
            original = self.inputs.pop(name)
            self.run_route(*args, refused=True)
            self.inputs[name] = original

    def test_engineer_still_needs_independent_judges(self):
        for prefix, stage in [([], 'premise-challenge'), (R1[:2], 'plan-reviewer-1'),
                              (R1, 'plan-reviewer-2'), (PLAN + CODE[:1], 'code-reviewer'),
                              (PLAN + CODE + ['fixer'], 'qa')]:
            args = ['full', 'bounded', '--engineer'] + (['--accepted', *prefix] if prefix else [])
            result = self.run_route(*args)
            self.assertEqual((result['next'], result['executor']), (stage, 'worker'))
            self.run_route(*args, '--host-stage', stage, refused=True)
        for mode in ('brainstorm', 'deep-research'):
            self.run_route(mode, 'bounded', '--accepted', 'premise-challenge', '--engineer',
                           '--host-stage', 'planner', refused=True)

    def test_critical_escalation_survives_resume(self):
        for risk, flags in [('critical', []), ('local', ['--critical-history'])]:
            args = ['full', risk, '--engineer', *flags]
            self.assertEqual(self.run_route(*args, '--accepted', *R1, '--clean-plan')['next'], 'plan-reviewer-2')
            self.run_route(*args, '--accepted', 'premise-challenge', '--host-stage', 'planner', refused=True)
            self.run_route(*args, '--accepted', *PLAN, '--host-stage', 'implementer',
                           '--write-basis', 'reviewed', refused=True)
            self.run_route(*args, '--accepted', *PLAN, *CODE, '--host-stage', 'fixer',
                           '--write-basis', 'reviewed', refused=True)
        self.run_route('full', 'critical', '--engineer', '--accepted', *PLAN,
                       '--host-planned', refused=True)

    def test_author_repair_cannot_replace_fresh_qa_repair(self):
        args = ['full', 'bounded', '--engineer', '--accepted', *PLAN, *CODE]
        host = ['--host-stage', 'fixer', '--write-basis', 'reviewed']
        self.assertEqual(self.run_route(*args, *host)['executor'], 'host')
        self.run_route(*args, *host, '--qa-repair', refused=True)
        repair = self.run_route(*args, '--clean-review', '--qa-repair')
        self.assertEqual((repair['next'], repair['executor']), ('fixer', 'worker'))
        self.assertEqual(self.run_route(*args, 'fixer', '--qa-repair')['next'], 'qa')
        self.run_route('full', 'local', '--engineer', '--qa-repair', refused=True)

    def test_diagnostics_do_not_advance_or_lower_critical_stage(self):
        args = ['full', 'local', '--critical-history', '--engineer', '--worker-only', 'implementer',
                '--accepted', *PLAN]
        baseline = self.run_route(*args)
        for action in ('inspect', 'probe', 'restore'):
            decision = self.run_route(*args, '--operation', action)
            self.assertEqual((decision['next'], decision['executor']), (action, 'host'))
            self.assertEqual(decision['pending'], 'implementer')
            self.assertEqual(decision['risk'], 'critical')
            self.assertIs(decision['product_write'], False)
            self.assertEqual(decision['stages'], baseline['stages'])
        self.assertEqual(self.run_route(*args), baseline)
        self.assertEqual(baseline['executor'], 'worker')
        before_review = self.run_route('full', 'critical', '--accepted', *R1, '--operation', 'inspect')
        self.assertEqual(before_review['pending'], 'plan-reviewer-2')

    def test_diagnostics_cannot_issue_writes_or_bypass_gates(self):
        for flags in [['--operation', 'change-oracle'], ['--operation', 'probe'],
                      ['--engineer', '--operation', 'inspect', '--host-stage', 'planner'],
                      ['--engineer', '--operation', 'probe', '--write-basis', 'literal'],
                      ['--engineer', '--operation', 'restore', '--fixed'],
                      ['--engineer', '--operation', 'restore', '--operation', 'inspect'],
                      ['--operation', 'inspect', '--accepted', *PLAN, *CODE, 'fixer', 'qa']]:
            self.run_route('full', 'critical', *flags, refused=True)
        self.run_route('brainstorm', 'local', '--engineer', '--operation', 'probe', refused=True)
        self.run_route('full', 'critical', '--engineer', '--accepted', *PLAN, *CODE,
                       '--qa-repair', '--operation', 'restore', refused=True)

    def test_worker_profile_is_not_a_host_pin(self):
        path = self.root / 'settings.json'
        profile = {'provider': 'claude', 'model': 'sonnet', 'effort': 'high', 'launcher': str(self.root / 'approved')}
        settings = {'adaptive_sequential': True, 'orchestrator_role': 'engineer',
                    'worker_fallback': {'planner': profile}}
        path.write_text(json.dumps(settings), encoding='utf8')
        args = ['full', 'bounded', '--engineer', '--settings', str(path), '--accepted', 'premise-challenge']
        host = self.run_route(*args, '--host-stage', 'planner')
        self.assertEqual(host['executor'], 'host')
        self.assertNotIn('worker_profile', host)
        worker = self.run_route(*args, '--worker-only', 'planner')
        self.assertEqual(worker['executor'], 'worker')
        self.assertEqual(worker['worker_profile'], 'worker_fallback.planner')
        self.run_route(*args, '--worker-only', 'planner', '--host-stage', 'planner', refused=True)
        settings['agents'] = {'planner': profile}
        path.write_text(json.dumps(settings), encoding='utf8')
        self.run_route(*args, refused=True)
        del settings['worker_fallback']
        path.write_text(json.dumps(settings), encoding='utf8')
        self.run_route(*args, '--host-stage', 'planner', refused=True)

    def test_worker_settings_are_not_selected_by_worktree_cwd(self):
        local = self.root / 'maw/settings.json'
        original = self.root / 'main/maw/settings.json'
        original.parent.mkdir(parents=True)
        settings = {'adaptive_sequential': True, 'orchestrator_role': 'engineer'}
        local.write_text(json.dumps(dict(settings, agents={'planner': {'effort': 'high'}})), encoding='utf8')
        original.write_text(json.dumps(dict(settings, agents={'planner': {}})), encoding='utf8')
        args = ['full', 'bounded', '--engineer', '--accepted', 'premise-challenge', '--settings']
        with self.subTest(path='relative'):
            self.run_route(*args, 'maw/settings.json', refused=True)
        with self.subTest(path='original'):
            host = self.run_route(*args, str(original), '--host-stage', 'planner')
            self.assertEqual(host['executor'], 'host')
        self.run_route(*args, str(local), '--host-stage', 'planner', refused=True)
        self.run_route(*args, str(original), '--settings', str(local), refused=True)

    def test_invalid_fallback_rejected_before_author_selection(self):
        path = self.root / 'settings.json'
        profile = {'provider': 'claude', 'model': 'sonnet', 'effort': 'high'}
        args = ['full', 'bounded', '--engineer', '--settings', str(path)]
        for value in [None, {'qa': profile}, {'planner': {'provider': 'claude'}},
                      {'planner': dict(profile, launcher='relative')},
                      {'planner': dict(profile, provider='codex', launcher='/opt/tool')},
                      {'planner': dict(profile, model='')}, {'planner': dict(profile, unknown=True)}]:
            with self.subTest(value=value):
                path.write_text(json.dumps({'adaptive_sequential': True, 'orchestrator_role': 'engineer',
                                            'worker_fallback': value}), encoding='utf8')
                self.run_route(*args, refused=True)
        path.write_text(json.dumps({'worker_fallback': {'planner': profile}}), encoding='utf8')
        self.run_route(*args, refused=True)

    def test_inconsistent_resume_or_unknown_inputs_fail_closed(self):
        for args in [['bad', 'local'], ['full', 'unknown'], ['full', 'local', '--clean-review'],
                     ['full', 'critical', '--accepted', *R1, *CODE],
                     ['full', 'bounded', '--accepted', 'planner'],
                     ['small-fix', 'local', '--accepted', *CODE, 'qa'],
                     ['small-fix', 'local', '--accepted', 'implementer', 'implementer'],
                     ['full', 'bounded', '--accepted', 'invented-role']]:
            with self.subTest(args=args):
                self.run_route(*args, refused=True)


if __name__ == '__main__':
    unittest.main()
