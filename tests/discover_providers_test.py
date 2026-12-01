"""CLI fixtures for the read-only local provider inventory."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "skills/maw-execute-task/scripts/discover-providers.py"


class ProviderInventoryTest(unittest.TestCase):
    def test_shell_and_windows_defaults_without_running_wrappers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "claude-test").write_text(
                'touch should-not-exist\nmodel="${CUSTOM_MODEL:-model-x}"\n'
                'export ANTHROPIC_MODEL="$model"\n'
                'export ANTHROPIC_DEFAULT_OPUS_MODEL="$(unknown)"\n'
                'export ANTHROPIC_BASE_URL="http://127.0.0.1:8095/private?secret=hidden"\n'
                'export ANTHROPIC_API_KEY="do-not-emit"\n', encoding="utf-8")
            (root / "claudex.cmd").write_text(
                'IF NOT DEFINED route SET "route=model-y"\n'
                'set "ANTHROPIC_MODEL=%ROUTE%"\n', encoding="utf-8")
            (root / "claudex-cctg.cmd").write_text('"%~dp0claudex.cmd" %*\n', encoding="utf-8")
            (root / "claude-test.before-040").write_text('ANTHROPIC_MODEL=wrong\n', encoding="utf-8")
            log = root / "router.log"
            log.write_text('prefix model-x -> local status=ok\nmodel-x -> local\nunknown -> ignored\n', encoding="utf-8")
            config = root / "settings.json"
            config.write_text(json.dumps({"subagentPromptCacheTtl": "1h", "modelSettings": {"model-x": {"token": "hidden"}}, "secret": "hidden"}), encoding="utf-8")
            command = [sys.executable, str(SCRIPT), "--bin-dir", str(root)]
            out = subprocess.check_output(command, cwd=root, text=True)
            data = json.loads(out)
            self.assertNotIn("observed", data)
            self.assertNotIn("settings", data)
            self.assertNotIn("hidden", out)
            self.assertNotIn("do-not-emit", out)
            self.assertFalse((root / "should-not-exist").exists())
            launchers = data["launchers"]
            self.assertEqual(set(launchers), {"claude-test", "claudex.cmd", "claudex-cctg.cmd"})
            self.assertEqual(launchers["claude-test"], {
                "models": {"main": "model-x"}, "unresolved": ["opus"],
                "origin": "http://127.0.0.1:8095", "delegates_to": None,
                "availability": "not_probed",
            })
            self.assertEqual(launchers["claudex-cctg.cmd"]["models"], {"main": "model-y"})
            out = subprocess.check_output(command + ["--router-log", str(log), "--settings", str(config)], cwd=root, text=True)
            self.assertNotIn("hidden", out)
            data = json.loads(out)
            self.assertEqual(data["observed"], [{"model": "model-x", "backend": "local", "requests": 2}])
            self.assertEqual(data["settings"], {"subagentPromptCacheTtl": "1h", "modelSettingsIds": ["model-x"]})

    def test_custom_basename_glob_and_delegation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ds-coder").write_text('ANTHROPIC_MODEL=example-model\n', encoding="utf-8")
            (root / "ds-alias").write_text('exec "$dir/ds-coder" "$@"\n', encoding="utf-8")
            (root / "claude-other").write_text('ANTHROPIC_MODEL=other\n', encoding="utf-8")
            command = [sys.executable, str(SCRIPT), "--bin-dir", tmp]
            self.assertEqual(set(json.loads(subprocess.check_output(command))["launchers"]), {"claude-other"})
            result = json.loads(subprocess.check_output(command + ["--launcher-glob", "ds-*"]))
            self.assertEqual(set(result["launchers"]), {"ds-alias", "ds-coder"})
            self.assertEqual(result["launchers"]["ds-alias"]["models"], {"main": "example-model"})
            bad = subprocess.run(command + ["--launcher-glob", "../*"], capture_output=True)
            self.assertEqual(bad.returncode, 2)

    def test_ambiguous_defaults_and_cycle_do_not_produce_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "claude-x").write_text('ANTHROPIC_MODEL=x\nANTHROPIC_MODEL=y\nexec "$dir/claude-y" "$@"\n', encoding="utf-8")
            (root / "claude-y").write_text('exec "$dir/claude-x" "$@"\n', encoding="utf-8")
            data = json.loads(subprocess.check_output([sys.executable, str(SCRIPT), "--bin-dir", tmp]))
            self.assertEqual(data["launchers"]["claude-x"]["unresolved"], ["main"])
            self.assertEqual(data["launchers"]["claude-y"]["models"], {})


if __name__ == "__main__":
    unittest.main()
