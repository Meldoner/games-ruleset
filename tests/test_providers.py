"""Check the actual providers after a release build, including offline replay."""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from games_ruleset.platforms import PLATFORMS

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "ruleset"


class ProviderTests(unittest.TestCase):
    def read_pair(self, stem):
        raw = (OUT / f"{stem}.yaml").read_bytes()
        rules = yaml.load(raw, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))["payload"]
        text = (OUT / f"{stem}.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(rules, [line for line in text if not line.startswith("#")])
        self.assertIn(f"# Rules: {len(rules)}", text)
        self.assertEqual(len(rules), len({rule.lower() for rule in rules}))
        for rule in rules:
            self.assertEqual(rule.count(","), 1, rule)
            kind, pattern = rule.split(",")
            if kind.endswith("-REGEX"):
                re.compile(pattern)
        return set(rules)

    def test_published_rules_are_complete(self):
        combined = self.read_pair("games")
        win, linux, mac = [self.read_pair(f"games-{os}") for os in PLATFORMS]
        self.assertEqual(combined, win | linux | mac)
        self.assertTrue(any(rule.lower().endswith(".exe") for rule in win))
        self.assertFalse(any(rule.lower().endswith(".exe") for rule in linux | mac))
        self.assertTrue(any(rule.endswith(".x86_64") for rule in linux))
        self.assertTrue(any("Contents/MacOS/" in rule for rule in mac))
        for name in ("steam", "wine", "java", "runner", "python3", "game", "%command%"):
            self.assertNotIn(f"process-name,{name}", {r.lower() for r in combined})

    def test_snapshots_reproduce_all_eight_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            command = [sys.executable, "-m", "games_ruleset", "--offline", "--sources-dir", "sources",
                       "--no-registry", "--steam", "--split-by-os", "--no-timestamp",
                       "--path-rules", "--anticheat", "--collapse-ue",
                       "-o", target / "games.yaml", "--text-output", target / "games.txt"]
            run = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            outputs = list(target.iterdir())
            self.assertEqual(len(outputs), 8)
            for path in outputs:
                self.assertTrue(path.read_bytes() == (OUT / path.name).read_bytes(), path.name)
