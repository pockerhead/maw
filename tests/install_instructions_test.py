"""Black-box checks for project instructions. Never install into the checkout."""
from pathlib import Path
import codecs
import os
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
BEGIN = b'<!-- MAW:BEGIN -->'
END = b'<!-- MAW:END -->'


class Installer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='maw instructions ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.agents = self.root / 'AGENTS.md'
        self.claude = self.root / 'CLAUDE.md'

    def install(self, *args, fail=False):
        result = subprocess.run(['sh', (REPO / 'install.sh').as_posix(), *args],
                                cwd=self.root, capture_output=True, timeout=90,
                                env=dict(os.environ, MAW_PYTHON=sys.executable, FORCE_REMOTE='0'))
        if fail:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout + result.stderr

    def test_codex_creates_a_short_discoverable_block(self):
        self.install('--codex')
        self.assertTrue(self.agents.is_file())
        content = self.agents.read_bytes()
        self.assertTrue(content.startswith(BEGIN))
        self.assertEqual(content.count(END), 1)
        self.assertLess(len(content), 1024)
        for word in (b'.agents/skills/maw-execute-task/SKILL.md', b'maw/settings.json', b'auto_invoke_guard',
                     b'adaptive_sequential', b'orchestrator_role', b'engineer', b'PCTX', b'QA'):
            self.assertIn(word, content)
        self.assertFalse(self.claude.exists())
        self.assertFalse((self.root / 'maw').exists())

    def test_no_instructions_opts_out(self):
        self.agents.write_bytes(b'local rules')
        self.install('--all', '--no-instructions')
        self.assertEqual(self.agents.read_bytes(), b'local rules')
        self.assertFalse(self.claude.exists())
        for surface in ('.agents', '.claude'):
            self.assertTrue((self.root / surface / 'skills/maw-execute-task/SKILL.md').is_file())

    def test_scoped_updates_preserve_the_projects_own_rules(self):
        old = codecs.BOM_UTF8 + '---\r\nteam: test\r\n---\r\n'.encode()
        before = '# Наш проект\r\n\r\n## Правила\r\nНе трогать.\nLast line'.encode()
        self.agents.write_bytes(old + before)
        self.claude.write_bytes(b'@AGENTS.md\n\nMy rules.\n')
        self.install('--all')
        codex = self.agents.read_bytes()
        claude = self.claude.read_bytes()
        self.assertTrue(codex.startswith(old + BEGIN))
        self.assertTrue(codex.endswith(END + b'\r\n\r\n' + before))
        self.assertNotIn(b'\n', codex[:-len(before)].replace(b'\r\n', b''))
        self.assertTrue(claude.startswith(BEGIN))
        self.assertIn(b'.claude/skills/maw-execute-task/SKILL.md', claude)
        self.assertIn(b'Claude Code', claude)
        self.assertIn(b'Codex', codex)
        self.assertNotIn(b'.claude/', codex)
        self.assertNotIn(b'.agents/', claude)
        self.assertTrue(claude.endswith(END + b'\n\n@AGENTS.md\n\nMy rules.\n'))
        self.assertNotIn(b'@.claude/skills/', claude)
        stamps = [p.stat().st_mtime_ns for p in (self.agents, self.claude)]
        self.install('--all')
        self.assertEqual(self.agents.read_bytes(), codex)
        self.assertEqual(self.claude.read_bytes(), claude)
        self.assertEqual(stamps, [p.stat().st_mtime_ns for p in (self.agents, self.claude)])
        self.agents.write_bytes(codex.replace(b'auto_invoke_guard', b'previous-version'))
        self.claude.write_bytes(b'other project edits')
        self.install('--codex')
        self.assertEqual(self.agents.read_bytes(), codex)
        self.assertEqual(self.claude.read_bytes(), b'other project edits')

    def test_claude_only_does_not_change_codex(self):
        self.agents.write_bytes(b'personal instructions\n')
        self.install('--claude')
        self.assertEqual(self.agents.read_bytes(), b'personal instructions\n')
        self.assertEqual(self.claude.read_bytes().count(BEGIN), 1)
        self.assertFalse((self.root / '.agents').exists())

    def test_large_file_relocates_one_block_and_warns_about_override(self):
        override = self.root / 'AGENTS.override.md'
        override.write_bytes(b'local mode')
        big = b'project line\n' * 3000
        self.agents.write_bytes(big + BEGIN + b'\nold\n' + END + b'\nlast')
        log = self.install('--codex')
        data = self.agents.read_bytes()
        self.assertTrue(data.startswith(BEGIN))
        self.assertEqual(data.count(BEGIN), 1)
        self.assertEqual(data.count(END), 1)
        self.assertIn(END, data[:32768])
        self.assertIn(b'from disk before editing', data[:32768])
        self.assertTrue(data.endswith(big + b'last'))
        self.assertIn(b'project_doc_max_bytes', log)
        self.assertIn(b'AGENTS.override.md', log)
        self.assertEqual(override.read_bytes(), b'local mode')

    def test_conflict_on_second_target_stops_before_writing_either_surface(self):
        self.agents.write_bytes(b'first target')
        self.claude.write_bytes(BEGIN + b'\nno closing marker')
        log = self.install('--all', fail=True)
        self.assertIn(b'--no-instructions', log)
        self.assertEqual(self.agents.read_bytes(), b'first target')
        self.assertEqual(self.claude.read_bytes(), BEGIN + b'\nno closing marker')
        self.assertFalse((self.root / '.agents').exists())
        self.assertFalse((self.root / '.claude').exists())

    def test_rejects_ambiguous_or_binary_files(self):
        pair = BEGIN + b'\nold\n' + END + b'\n'
        for data in (b'\xff', b'x\0x', BEGIN, END, pair + pair, END + b'\n' + BEGIN,
                     b'---\n' + pair + b'---\n', b'### Example\n```md\n' + pair + b'```\n'):
            with self.subTest(data=data):
                self.agents.write_bytes(data)
                self.helper(fail=True)
                self.assertEqual(self.agents.read_bytes(), data)

    def helper(self, *args, fail=False):
        result = subprocess.run([sys.executable, '-I', str(REPO / 'install-instructions.py'),
                                 '1', '1', *args], cwd=self.root, capture_output=True)
        if fail:
            self.assertNotEqual(result.returncode, 0)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip().decode()

    def test_detects_changes_since_preflight(self):
        self.claude.write_bytes(b'first')
        stamp = self.helper()
        self.claude.write_bytes(b'user typed this while installing')
        self.helper('--apply', stamp, fail=True)
        self.assertEqual(self.claude.read_bytes(), b'user typed this while installing')
        self.assertFalse(self.agents.exists())

    def test_auto_detect_writes_each_discovered_surface(self):
        for name in ('claude', 'codex'):
            stub = self.root / name
            stub.write_bytes(b'#!/bin/sh\nexit 1\n')
            stub.chmod(0o755)
        env = dict(os.environ, MAW_PYTHON=sys.executable, FORCE_REMOTE='0')
        env['PATH'] = str(self.root) + os.pathsep + env['PATH']
        subprocess.run(['sh', (REPO / 'install.sh').as_posix()], cwd=self.root, env=env,
                       check=True, capture_output=True, timeout=90)
        self.assertIn(b'.agents/skills/maw-execute-task/SKILL.md', self.agents.read_bytes())
        self.assertIn(b'.claude/skills/maw-execute-task/SKILL.md', self.claude.read_bytes())

    def test_opt_out_does_not_remove_existing_guidance_or_require_valid_markers(self):
        old = BEGIN + b'\nprivate\n' + END + b'\n'
        self.agents.write_bytes(old)
        self.claude.write_bytes(BEGIN)
        self.install('--all', '--no-instructions')
        self.assertEqual(self.agents.read_bytes(), old)
        self.assertEqual(self.claude.read_bytes(), BEGIN)

    def test_existing_read_only_rules_are_protected(self):
        self.agents.write_bytes(b'local rules')
        self.agents.chmod(0o444)
        try:
            self.helper(fail=True)
            self.assertEqual(self.agents.read_bytes(), b'local rules')
        finally:
            self.agents.chmod(0o644)

    def test_crlf_block_refresh_keeps_existing_content_and_permissions(self):
        # The managed block can be the last thing in a file without a final newline.
        self.agents.write_bytes(BEGIN + b'\r\nold\r\n' + END)
        self.agents.chmod(0o600)
        mode = self.agents.stat().st_mode
        self.helper('--apply', self.helper())
        data = self.agents.read_bytes()
        self.assertTrue(data.endswith(END))
        self.assertNotIn(b'\n', data.replace(b'\r\n', b''))
        self.assertEqual(mode, self.agents.stat().st_mode)

    def test_does_not_follow_links(self):
        original = self.root / 'outside'
        original.write_bytes(b'original')
        try:
            self.agents.symlink_to(original)
        except OSError:
            self.skipTest('symlinks unavailable')
        self.helper(fail=True)
        self.assertTrue(self.agents.is_symlink())
        self.assertEqual(original.read_bytes(), b'original')

    def test_does_not_replace_hard_links(self):
        original = self.root / 'outside'
        original.write_bytes(b'original')
        os.link(original, self.agents)
        self.helper(fail=True)
        self.assertTrue(self.agents.samefile(original))
        self.assertEqual(original.read_bytes(), b'original')


if __name__ == '__main__':
    unittest.main()
