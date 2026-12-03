import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/maw-execute-task/scripts/stage-metrics.py'


def assistant(mid, output, tools=(), time='00'):
    return {'type': 'assistant', 'timestamp': f'2026-01-01T00:00:{time}Z', 'message': {
        'id': mid, 'usage': {'input_tokens': 3, 'cache_creation_input_tokens': 2,
                             'cache_read_input_tokens': 9, 'output_tokens': output},
        'content': [{'type': 'tool_use', 'id': tid, 'input': {'secret': 'NOT-FOR-OUTPUT'}} for tid in tools]}}


class StageMetrics(unittest.TestCase):
    def run_cli(self, fmt, rows, previous=None, extra=(), ok=True, clock=None):
        def encode(items):
            return ''.join(json.dumps(item) + '\n' for item in items).encode()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'stage transcript.jsonl'
            path.write_bytes(rows if isinstance(rows, bytes) else encode(rows))
            cmd = [sys.executable, '-I', str(SCRIPT), fmt, str(path), *extra]
            if clock:
                (path.parent / 'runner').mkdir()
                for name, value in zip(('started', 'finished'), clock):
                    (path.parent / 'runner' / name).write_text(value, encoding='ascii')
            if previous is not None:
                baseline = Path(tmp) / 'prior.jsonl'
                baseline.write_bytes(encode(previous))
                cmd.extend(['--previous', str(baseline)])
            r = subprocess.run(cmd, capture_output=True, text=True)
        self.assertNotIn('NOT-FOR-OUTPUT', r.stdout + r.stderr)
        if not ok:
            self.assertNotEqual(r.returncode, 0)
            self.assertFalse(r.stdout)
            return
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_native_parallel_and_cache(self):
        rows = [assistant('a', 8, ['t1']), assistant('a', 8, ['t1', 't2']), assistant('b', 15, time='05')]
        m = self.run_cli('claude-native', rows)
        self.assertEqual([m[k] for k in ('fresh_input_tokens', 'cache_read_tokens', 'input_tokens',
                                         'output_tokens', 'total_tokens', 'tool_calls', 'duration_ms')],
                         [10, 18, 28, 23, 51, 2, 5000])

    def test_continuation_excludes_prior_history_and_idle_gap(self):
        old = [assistant('a', 8, ['t1'])]
        rows = old + [assistant('c', 13, ['t3'], time='50')]
        m = self.run_cli('claude-native', rows, old, ['--duration-ms', '1500'])
        self.assertEqual((m['output_tokens'], m['tool_calls'], m['duration_ms']), (13, 1, 1500))
        self.run_cli('claude-native', rows, [assistant('z', 8)], ok=False)

    def test_stream_terminal_precedence(self):
        rows = [assistant('a', 1, ['t']), {'type': 'result', 'subtype': 'success', 'duration_ms': 4500,
                'usage': {'input_tokens': 7, 'cache_creation_input_tokens': 5,
                          'cache_read_input_tokens': 10, 'output_tokens': 90}}]
        m = self.run_cli('claude-stream', rows)
        self.assertEqual((m['fresh_input_tokens'], m['output_tokens'], m['tool_calls'], m['duration_ms']),
                         (12, 90, 1, 4500))
        self.assertIsNone(self.run_cli('claude-stream', rows[:1])['output_tokens'])

    def test_terminal_handback_and_nested_events_are_not_stage_tools(self):
        a = assistant('a', 8, ['t1'])
        a['message']['content'].append({'type': 'tool_use', 'id': 'h', 'name': 'SubagentHandback'})
        nested = dict(assistant('nested', 22, ['t2']), parent_tool_use_id='p')
        self.assertEqual(self.run_cli('claude-native', [a, nested])['tool_calls'], 1)

    def test_crash_does_not_replace_observed_input_with_zero(self):
        crash = {'type': 'result', 'subtype': 'error_during_execution', 'usage': {
            key: 0 for key in assistant('a', 8)['message']['usage']}}
        m = self.run_cli('claude-stream', [assistant('a', 8), crash])
        self.assertEqual(m['input_tokens'], 14)
        self.assertIsNone(m['output_tokens'])

    def test_result_only_wrapper_and_measured_duration(self):
        result = {'type': 'result', 'usage': {'input_tokens': 7, 'output_tokens': 11}, 'duration_ms': 800}
        m = self.run_cli('claude-stream', [result], extra=['--duration-ms', '989'])
        self.assertEqual((m['duration_ms'], m['output_tokens'], m['cache_read_tokens'], m['tool_calls']),
                         (989, 11, None, None))

    def test_codex_does_not_sum_cumulative_turns_or_guess_new_item_types(self):
        rows = [{'type': 'item.completed', 'item': {'id': 'i', 'type': 'unknown_future_item'}},
                {'type': 'turn.completed', 'usage': {'input_tokens': 100, 'output_tokens': 10}}]
        m = self.run_cli('codex-exec', rows)
        self.assertEqual((m['input_tokens'], m['fresh_input_tokens'], m['tool_calls']), (100, None, None))
        self.run_cli('codex-exec', rows + rows, ok=False)

    def test_missing_is_not_zero(self):
        a = assistant('a', 0)
        del a['message']['usage']['cache_read_input_tokens']
        m = self.run_cli('claude-native', [a, assistant('b', 3)])
        self.assertIsNone(m['cache_read_tokens'])
        self.assertIsNone(m['total_tokens'])
        self.assertEqual(m['output_tokens'], 3)

    def test_malformed_and_wrong_format(self):
        self.run_cli('claude-native', b'{NOT-FOR-OUTPUT', ok=False)
        self.run_cli('codex-exec', [assistant('a', 9)], ok=False)

    def test_codex_uses_only_valid_runner_clock(self):
        rows = [{'type': 'turn.failed'}]
        for clock, duration in [(('2026-01-01T23:59:58Z', '2026-01-02T00:00:02Z'), 4000),
                                (('invalid', 'bad'), None), (None, None)]:
            m = self.run_cli('codex-exec', rows, extra=['--runner-clock'], clock=clock)
            self.assertEqual(m['duration_ms'], duration)
            self.assertIsNone(m['input_tokens'])

    def test_codex_turn_and_tool_lifecycle(self):
        item = {'id': 'i', 'type': 'command_execution'}
        rows = [{'type': 'turn.started'}, {'type': 'item.started', 'item': item},
                {'type': 'item.completed', 'item': item},
                {'type': 'item.completed', 'item': {'id': 'msg', 'type': 'agent_message'}},
                {'type': 'turn.completed', 'usage': {'input_tokens': 100, 'cached_input_tokens': 70,
                                                     'output_tokens': 10, 'reasoning_output_tokens': 3}}]
        m = self.run_cli('codex-exec', rows)
        self.assertEqual((m['fresh_input_tokens'], m['cache_read_tokens'], m['output_tokens'], m['total_tokens'],
                          m['tool_calls'], m['duration_ms']), (30, 70, 10, 110, 1, None))
        self.assertIsNone(self.run_cli('codex-exec', rows[:-1])['input_tokens'])


if __name__ == '__main__':
    unittest.main()
