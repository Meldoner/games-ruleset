"""Exercise the individual entry points with local fixtures."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def run_cli(self, source, *args):
        path = self.root / "output.yaml"
        command = [sys.executable, "-m", f"scripts.{source}",
                   "--comments", "-o", path, *args]
        run = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=15)
        self.assertEqual(run.returncode, 0, run.stderr)
        text = path.read_text(encoding="utf-8")
        return yaml.safe_load(text)["payload"], text

    def test_diagnostics_help(self):
        run = subprocess.run([sys.executable, "-m", "scripts.diagnostics", "--help"],
                             cwd=ROOT, capture_output=True, timeout=15)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(b"--selftest", run.stdout)

    def test_discord(self):
        apps = [{"name": "Demo title", "executables": [
            {"name": "WinOnly.exe", "os": "win32"},
            {"name": "MacOnly.app", "os": "darwin"},
            {"name": "bin/Native", "os": "linux"},
            {"name": "LaunchHelper", "os": "linux", "is_launcher": True},
        ]}]
        source = self.root / "apps.json"
        source.write_text(json.dumps(apps), encoding="utf-8")
        rules, text = self.run_cli("discord", "--input", source, "--os", "linux,mac")
        self.assertIn("PROCESS-NAME,Native", rules)
        self.assertNotIn("PROCESS-NAME,WinOnly.exe", rules)
        self.assertNotIn("PROCESS-NAME,LaunchHelper", rules)
        self.assertIn("Contents/MacOS", text)
        self.assertIn("# Demo title", text)
        rules, _ = self.run_cli("discord", "--input", source, "--os", "linux", "--include-launchers")
        self.assertIn("PROCESS-NAME,LaunchHelper", rules)

    def test_local_windows_database(self):
        db = self.root / "fingerprint.db"
        db.write_text("<FingerprintDB><Fingerprint><DisplayName>Test game</DisplayName>"
                      "<Exe>MyGame.exe</Exe></Fingerprint></FingerprintDB>", encoding="utf-8")
        rules, text = self.run_cli("local", "--fingerprint", db, "--no-xbox", "--no-registry",
                                   "--names-out", self.root / "names.txt")
        self.assertIn("# Source: NVIDIA fingerprint.db (xml", text)
        self.assertEqual(rules, ["PROCESS-NAME,MyGame.exe"])
        self.assertEqual((self.root / "names.txt").read_text().strip(), "MyGame.exe")

    def test_steam_pics_cache(self):
        cache = {"123": {"name": "Sample game", "type": "game", "installdir": "Sample", "launch": [
            {"config": {"oslist": "windows"}, "executable": "WinOnly.exe"},
            {"config": {"oslist": "linux"}, "executable": "bin/Native", "type": "none"},
            {"config": {"oslist": "macos"}, "executable": "MacOnly.app"},
            {"executable": "NoPlatform.exe"},
            {"executable": "NoPlatform.x86_64"},
            {"config": {"oslist": "android"}, "executable": "MobileOnly"},
        ]}}
        (self.root / "cache.json").write_text(json.dumps(cache), encoding="utf-8")
        rules, text = self.run_cli("steam", "--cache", self.root / "cache.json", "--appid", "123", "--os", "linux")
        self.assertEqual(rules, ["PROCESS-NAME,Native", "PROCESS-NAME,NoPlatform.x86_64"])
        self.assertIn("# Sample game", text)
