"""Local-only tests for single-flight dispatch and completion handoff."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/maw-execute-task/scripts/spawn-ticket.py'


class SpawnTicket(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.common = Path(directory.name) / 'shared git dir'
        self.common.mkdir()

    def call(self, operation, *args, task='TASK-123', refused=False):
        result = subprocess.run([sys.executable, '-I', str(SCRIPT), str(self.common), task, operation, *args],
                                capture_output=True, text=True, check=False)
        if refused:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')
            self.assertIn('ticket:', result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_shell_handoff_uses_lf_even_on_windows(self):
        command = [sys.executable, '-I', str(SCRIPT), str(self.common), 'TASK-123']
        with tempfile.TemporaryFile() as output:
            subprocess.run([*command, 'open'], stdout=output, check=True)
            output.seek(0)
            token = output.read().rstrip(b'\n')
        self.assertEqual(len(token), 32)
        self.assertEqual(subprocess.check_output([*command, 'status']), b'pending\n')
        self.call('claim', token.decode('ascii'))

    def test_only_one_live_assignment_and_one_completion(self):
        self.assertEqual(self.call('status'), 'idle')
        self.assertEqual(list(self.common.iterdir()), [])
        token = self.call('open')
        self.assertRegex(token, '^[0-9a-f]{32}$')
        self.assertEqual(self.call('status'), 'pending')
        self.call('open', refused=True)
        self.call('release', token, refused=True)
        self.call('claim', '0' * 32, refused=True)
        self.call('claim', token)
        self.assertEqual(self.call('status'), 'processing')
        self.call('claim', token, refused=True)
        self.call('open', refused=True)
        self.call('release', token)
        self.assertEqual(self.call('status'), 'idle')
        self.call('claim', token, refused=True)

    def test_late_callback_cannot_advance_retry_or_another_task(self):
        first = self.call('open')
        other = self.call('open', task='TASK-124')
        self.call('claim', first)
        self.call('release', first)
        second = self.call('open')
        self.assertNotEqual(first, second)
        for stale in (first, other):
            self.call('claim', stale, refused=True)
            self.call('release', stale, refused=True)
        self.call('claim', second)
        self.call('release', first, refused=True)
        self.call('release', second)
        self.assertEqual(self.call('status', task='TASK-124'), 'pending')

    def test_two_callbacks_racing_to_process_one_result(self):
        token = self.call('open')
        def claim(_):
            return subprocess.run([sys.executable, '-I', str(SCRIPT), str(self.common), 'TASK-123', 'claim', token],
                                  capture_output=True, check=False).returncode
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(claim, range(2))), [0, 1])
        self.assertEqual(self.call('status'), 'processing')

    def test_interrupted_claim_cannot_be_taken_over(self):
        token = self.call('open')
        directory, = self.common.iterdir()
        attempt, = directory.iterdir()
        # The exclusive mkdir is the entire claim, even if the caller dies here.
        (attempt / 'claimed').mkdir()
        self.assertEqual(self.call('status'), 'processing')
        self.call('claim', token, refused=True)
        self.call('open', refused=True)
        retired = attempt.with_suffix('.closing')
        attempt.rename(retired)
        self.call('status', refused=True)
        self.call('release', token, refused=True)
        self.call('open', refused=True)
        self.assertTrue((retired / 'claimed').is_dir())

    def test_invalid_identity_and_interrupted_record_fail_closed(self):
        self.call('open', task='../TASK-123', refused=True)
        self.call('open', task='TASK-1', refused=True)
        self.call('claim', '../invalid', refused=True)
        self.assertEqual(list(self.common.iterdir()), [])
        self.call('open')
        ticket, = self.common.iterdir()
        (ticket / 'unexpected').write_text('preserve', encoding='utf8')
        self.call('status', refused=True)
        self.call('open', refused=True)
        self.assertEqual((ticket / 'unexpected').read_text(encoding='utf8'), 'preserve')


if __name__ == '__main__':
    unittest.main()
