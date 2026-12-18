"""Offline routing fixtures: only checkpoints already validated by the host."""
import hashlib
import json
import re
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/maw-execute-task/scripts/adaptive-route.py'
HELPER = SCRIPT.with_name('stage-system.py')
CONTEXT_ID = 'a' * 32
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

        self.contexts = {}
        self.system_sha = subprocess.check_output(
            [sys.executable, '-I', str(HELPER), 'digest'], text=True).strip()

    def read_context(self, role, *, extra=(), nonce=CONTEXT_ID, task='TASK-007',
                     root=None, helper=HELPER, sha=None):
        sha = sha or self.system_sha
        args = [sys.executable, '-I', str(helper), 'host-page', sha, task, role, nonce]
        for domain in extra:
            args += ['--domain', domain]
        pages, text = [], {}
        while True:
            page = len(pages) + 1
            r = subprocess.run([*args, str(page)], cwd=root or self.root, capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertLessEqual(len(r.stdout), 8192)
            result = r.stdout.decode('utf-8')
            match = re.fullmatch(
                r'MAW BEGIN (\d+)/(\d+) ([0-9a-f]{4}) (.+?)\n(.*?)\n'
                r'MAW MID ([0-9a-f]{4})\n(.*?)\nMAW END ([0-9a-f]{4})\n', result, re.S)
            self.assertIsNotNone(match, result[:90])
            index, total, start, source, first, middle, last, end = match.groups()
            self.assertEqual(int(index), page)
            self.assertLessEqual(page, int(total))
            pages.append(start + middle + end)
            text[source] = text.get(source, '') + first + last
            if page == int(total):
                break
        return {'system_sha256': sha, 'extra_domains': list(extra), 'pages': pages}, text

    def snapshot_for(self, role, context):
        snapshot = {'task': 'TASK-007', 'context': context}
        if role != 'planner':
            snapshot.update(inputs=self.inputs, targets=self.targets)
        return snapshot

    def run_route(self, *args, refused=False, snapshot=None, context_id=CONTEXT_ID):
        if '--host-stage' in args:
            role = args[args.index('--host-stage') + 1]
            if context_id:
                args = (*args, '--context-id', context_id)
            if snapshot is None and role in ('planner', 'implementer', 'fixer'):
                if role not in self.contexts:
                    self.contexts[role] = self.read_context(role)[0]
                snapshot = self.snapshot_for(role, self.contexts[role])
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

    def test_host_admission_requires_context_even_without_an_overlay(self):
        for role, prefix in [('planner', PLAN[:1]), ('implementer', PLAN), ('fixer', PLAN + CODE)]:
            args = ['full', 'bounded', '--engineer', '--accepted', *prefix, '--host-stage', role]
            if role != 'planner':
                args += ['--write-basis', 'reviewed']
            raw = {'task': 'TASK-007', 'inputs': self.inputs, 'targets': self.targets}
            with self.subTest(role=role):
                self.run_route(*args, snapshot=raw, refused=True)

    def create_overlay(self):
        self.overlay = self.root / 'maw/project-context'
        for name in ('domains', 'agents', 'archive'):
            (self.overlay / name).mkdir(parents=True)
        for name in ['README.md', 'domains/core.md', 'domains/render-gpu.md', 'domains/extra.md',
                     'agents/planner.md', 'agents/implementer.md', 'agents/fixer.md', 'archive/core.md']:
            (self.overlay / name).write_text(name + ' {PCTX}', encoding='utf-8')
        self.spec('# TASK-007\nDomains: core, render-gpu\n\n## Description\nDomains: ignored\n')

    def spec(self, value):
        data = value.encode('utf-8')
        (self.task / 'task.md').write_bytes(data)
        self.inputs['task.md'] = hashlib.sha256(data).hexdigest()

    def test_paged_context_is_complete_ordered_and_stage_specific(self):
        self.create_overlay()
        long_line = '🙂Ж' * 2500
        data = 'head\r\n' + long_line + '\r\n' + 'last {PCTX}\r\n'
        (self.overlay / 'domains/core.md').write_bytes(data.encode('utf-8'))
        for role in ('planner', 'implementer', 'fixer'):
            context, files = self.read_context(role)
            self.assertEqual(list(files), ['scripts/engineering_character.md', f'agents/{role}.md',
                                          'maw/project-context/README.md', 'maw/project-context/domains/core.md',
                                          'maw/project-context/domains/render-gpu.md',
                                          f'maw/project-context/agents/{role}.md'])
            self.assertEqual(files['maw/project-context/domains/core.md'],
                             data.replace('\r\n', '\n').replace('{PCTX}', self.overlay.resolve().as_posix()))
            self.assertEqual(files[f'agents/{role}.md'],
                             (SCRIPT.parent.parent / 'agents' / (role + '.md')).read_text(encoding='utf-8'))
            self.assertEqual(hashlib.sha256(files['scripts/engineering_character.md'].encode()).hexdigest(),
                             self.system_sha)
            self.assertGreater(len(context['pages']), len(files))

    def test_incomplete_or_replayed_pages_never_admit_a_writer(self):
        self.create_overlay()
        role = 'implementer'
        args = ['full', 'bounded', '--accepted', *PLAN, '--engineer', '--host-stage', role,
                '--write-basis', 'reviewed']
        context, _ = self.read_context(role)
        snapshot = self.snapshot_for(role, context)
        admitted = self.run_route(*args, snapshot=snapshot)
        self.assertEqual(admitted['executor'], 'host')
        pages = context['pages']
        self.assertEqual(admitted['context']['pages'], len(pages))
        self.assertEqual(len(admitted['context']['sha256']), 64)
        self.assertNotIn(pages[0], json.dumps(admitted))
        missing_middle = pages[0][:4] + pages[0][8:]
        for bad in ([], pages[:-1], [missing_middle, *pages[1:]], [pages[1], *pages[1:]],
                    pages[::-1], pages + [pages[-1]], [self.system_sha], 'not a list'):
            with self.subTest(pages=str(bad)[:36]):
                self.run_route(*args, snapshot=self.snapshot_for(role, dict(context, pages=bad)), refused=True)
        for bad_id in (None, 'b' * 32):
            self.run_route(*args, snapshot=snapshot, context_id=bad_id, refused=True)
        self.run_route(*args, snapshot=self.snapshot_for(role, self.read_context('planner')[0]), refused=True)
        self.run_route(*args, snapshot=self.snapshot_for(role, dict(context, system_sha256='0'*64)), refused=True)
        self.run_route(*args, snapshot=dict(snapshot, context={}), refused=True)
        self.run_route(*args, snapshot=dict(snapshot, context=dict(context, unexpected=True)), refused=True)
        self.run_route(*args, '--context-id', CONTEXT_ID, snapshot=snapshot, refused=True)
        self.run_route('full', 'local', '--context-id', CONTEXT_ID, refused=True)

    def test_context_drift_requires_a_new_read(self):
        self.create_overlay()
        args = ['full', 'bounded', '--accepted', *PLAN, *CODE, '--engineer', '--host-stage', 'fixer',
                '--write-basis', 'reviewed']
        context, _ = self.read_context('fixer')
        snapshot = self.snapshot_for('fixer', context)
        original = self.run_route(*args, snapshot=snapshot)
        for rel in ('README.md', 'domains/core.md', 'domains/render-gpu.md', 'agents/fixer.md'):
            path = self.overlay / rel
            before = path.read_bytes()
            path.write_bytes(before + b' changed')
            self.run_route(*args, snapshot=snapshot, refused=True)
            path.write_bytes(before)
            self.assertEqual(self.run_route(*args, snapshot=snapshot), original)
        (self.overlay / 'agents/planner.md').write_bytes(b'unrelated')
        self.assertEqual(self.run_route(*args, snapshot=snapshot), original)
        (self.overlay / 'agents/fixer.md').unlink()
        self.run_route(*args, snapshot=snapshot, refused=True)
        fresh, files = self.read_context('fixer')
        self.assertNotIn('maw/project-context/agents/fixer.md', files)
        self.run_route(*args, snapshot=self.snapshot_for('fixer', fresh))
        (self.overlay / 'domains/core.md').unlink()
        self.run_route(*args, snapshot=self.snapshot_for('fixer', fresh), refused=True)

    def test_host_planner_is_scoped_to_task_worktree_and_triggered_domains(self):
        self.create_overlay()
        args = ['full', 'bounded', '--engineer', '--accepted', 'premise-challenge', '--host-stage', 'planner']
        ctx, files = self.read_context('planner', extra=['extra'])
        self.assertIn('maw/project-context/domains/extra.md', files)
        snap = self.snapshot_for('planner', ctx)
        self.run_route(*args, snapshot=snap)
        self.run_route(*args, snapshot=self.snapshot_for('planner', dict(ctx, extra_domains=[])), refused=True)
        (self.overlay / 'domains/extra.md').write_bytes(b'modified')
        self.run_route(*args, snapshot=snap, refused=True)
        self.spec('# Task with no declared domains\n')
        ctx, files = self.read_context('planner')
        self.assertFalse(any('/domains/' in key for key in files))
        snap = self.snapshot_for('planner', ctx)
        self.run_route(*args, snapshot=snap)
        shutil.copytree(self.task, self.task.parent / 'TASK-008')
        self.run_route(*args, snapshot=dict(snap, task='TASK-008'), refused=True)
        shutil.copytree(self.root / 'maw', self.root / 'other/maw')
        other, _ = self.read_context('planner', root=self.root / 'other')
        self.run_route(*args, snapshot=self.snapshot_for('planner', other), refused=True)
        self.spec('# Task with amended text\n')
        self.run_route(*args, snapshot=snap, refused=True)

    def test_explicit_domain_needs_the_worktree_overlay(self):
        self.spec('Domains: core\n')
        result = subprocess.run([sys.executable, '-I', str(HELPER), 'host-page', self.system_sha,
                                 'TASK-007', 'implementer', CONTEXT_ID, '1'], cwd=self.root, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b'')

    def test_context_is_bound_to_the_installed_role_and_system(self):
        installed = self.root / 'copy with spaces' / 'maw-execute-task'
        shutil.copytree(HELPER.parent.parent, installed)
        helper = installed / 'scripts/stage-system.py'
        route = installed / 'scripts/adaptive-route.py'
        args = ['full', 'bounded', '--engineer', '--accepted', 'premise-challenge', '--host-stage',
                'planner', '--context-id', CONTEXT_ID]
        def admit(ctx):
            return subprocess.run([sys.executable, '-I', str(route), *args], cwd=self.root,
                                  input=json.dumps(self.snapshot_for('planner', ctx)).encode(),
                                  capture_output=True)

        self.assertNotEqual(admit(self.read_context('planner')[0]).returncode, 0)
        ctx, _ = self.read_context('planner', helper=helper)
        self.assertEqual(admit(ctx).returncode, 0)
        for rel in ('scripts/engineering_character.md', 'agents/planner.md'):
            path = installed / rel
            original = path.read_bytes()
            path.write_bytes(original.replace(b' ', b'  ', 1))
            self.assertNotEqual(admit(ctx).returncode, 0)
            path.write_bytes(original)
            self.assertEqual(admit(ctx).returncode, 0)

    def test_host_context_refuses_unreadable_or_ambiguous_inputs_before_output(self):
        self.create_overlay()
        def refused(task='TASK-007', page='1', role='planner'):
            r = subprocess.run([sys.executable, '-I', str(HELPER), 'host-page', self.system_sha,
                                task, role, CONTEXT_ID, page], cwd=self.root, capture_output=True)
            self.assertNotEqual(r.returncode, 0, r.stdout[:80])
            self.assertEqual(r.stdout, b'')
        refused(task='../TASK-007')
        refused(role='qa')
        refused(page='0')
        refused(page='9000')
        for invalid in ('../README', 'missing', 'core,', 'core\nDomains: render-gpu'):
            self.spec('Domains: ' + invalid)
            refused()
        self.spec('Domains: core')
        f = self.overlay / 'README.md'
        for data in (b'', b'\xff', b' \n'):
            f.write_bytes(data)
            refused()
        f.unlink()
        refused()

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
