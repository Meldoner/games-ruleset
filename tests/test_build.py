import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

import yaml

from games_ruleset.__main__ import main
from games_ruleset import discord, remote, windows
from games_ruleset.platforms import PLATFORMS, parse_platforms
from games_ruleset.rules import STEAM_PATH_RULE, UE_SHIPPING_RULE

APPS = [{"name": "Test game", "executables": [
    {"os": "win32", "name": r">bin\Arena.exe"},
    {"os": "win32", "name": "arena.EXE"},
    {"os": "win32", "name": "Arena-Win64-Shipping.exe"},
    {"os": "win32", "name": "Origin.exe"},
    {"os": "linux", "name": ">bin/hoi4"},
    {"os": "linux", "name": "Portal.x86_64"},
    {"os": "linux", "name": "Both"},
    {"os": "linux", "name": "wine64"},
    {"os": "linux", "name": "start-helper", "is_launcher": True},
    {"os": "darwin", "name": "Mac/O'Brien (2)+.app"},
    {"os": "darwin", "name": "Full.app/Contents/MacOS/MacGame"},
    {"os": "darwin", "name": "both"},
    {"os": "darwin", "name": "Steam.app"},
    {"os": "android", "name": "unrelated"},
]}]

STEAM = b"""---
10:
  installDir: A game
  launch:
    - config: {oslist: linux}
      executable: bin/Pilot.x86
    - config: {oslist: macos}
      type: none
      executable: Pilot.app
    - config: {oslist: linux}
      type: editor
      executable: editor-tool
    - executable: NoPlatform
11:
  launch:
    - config: {oslist: windows}
      executable: NoLeak.exe
    - config: {oslist: linux}
      executable: NoLeakEither.exe
    - config: {oslist: macos}
      executable: start.sh
    - config: {oslist: 'linux,macos'}
      executable: PilotShared
"""


class BuildTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.snap = self.root / "sources"
        self.path = self.root / "games.yaml"
        self.txt = self.root / "games.txt"
        self.args = ["-o", str(self.path), "--text-output", str(self.txt),
                     "--sources-dir", str(self.snap), "--no-timestamp",
                     "--no-registry", "--no-nvidia", "--no-xbox"]
        self.fetch = patch.object(discord, "fetch_discord", return_value=APPS).start()
        self.addCleanup(patch.stopall)

    def build(self, *args, expected=0):
        with redirect_stderr(io.StringIO()) as log:
            code = main([*self.args, *args])
        self.assertEqual(expected, code, log.getvalue())

    def rules(self, suffix=""):
        base = self.root / f"games{suffix}"
        data = base.with_suffix(".yaml").read_bytes()
        self.assertNotIn(b"\r", data)
        payload = yaml.safe_load(data)["payload"]
        text = base.with_suffix(".txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(payload, [line for line in text if not line.startswith("#")])
        self.assertEqual(len(payload), len({r.lower() for r in payload}))
        return set(payload)

    def test_split_is_exact_union_without_platform_leaks(self):
        self.build("--split-by-os", "--anticheat", "--collapse-ue", "--path-rules", "--comments")
        self.fetch.assert_called_once_with()
        win, linux, mac = [self.rules("-" + os) for os in PLATFORMS]
        self.assertEqual(self.rules(), win | linux | mac)
        self.assertIn("PROCESS-NAME,Arena.exe", win)
        self.assertIn("PROCESS-NAME,EasyAntiCheat.exe", win)
        self.assertIn(UE_SHIPPING_RULE, win)
        self.assertNotIn("PROCESS-NAME,Arena-Win64-Shipping.exe", win)
        self.assertNotIn("PROCESS-NAME,Origin.exe", win)
        self.assertEqual(linux, {STEAM_PATH_RULE, "PROCESS-NAME,hoi4",
                                 "PROCESS-NAME,Portal.x86_64", "PROCESS-NAME,Both"})
        self.assertIn("PROCESS-NAME,MacGame", mac)
        self.assertIn("PROCESS-NAME,Both", mac)
        self.assertFalse(any(".exe" in rule for rule in mac | linux))
        bundles = [r.split(",", 1)[1] for r in mac if "Contents/MacOS" in r]
        self.assertEqual(len(bundles), 1)
        self.assertRegex("/Applications/O'Brien (2)+.app/Contents/MacOS/Other", bundles[0])
        self.assertNotRegex("/Applications/Steam.app/Contents/MacOS/steam_osx", bundles[0])
        self.assertNotRegex("/Applications/O'Brien (2)+.app/Contents/Resources/Other", bundles[0])

    def test_native_selection_skips_windows_discovery(self):
        self.args = self.args[:-3]
        with patch.object(windows, "fingerprint_candidates") as nv, \
                patch.object(windows, "known_list_candidates") as xbox, \
                patch.object(windows, "read_gameconfigstore") as registry:
            self.build("--os", "linux,Mac", "--anticheat")
            for loader in (nv, xbox, registry):
                loader.assert_not_called()
        self.assertEqual(parse_platforms("darwin, WIN32,linux,mac"), PLATFORMS)
        self.assertFalse(any(".exe" in rule for rule in self.rules()))
        self.assertFalse((self.snap / "discord.tsv").exists())

    def test_steam_cache_is_parsed_once_and_snapshots_work_offline(self):
        with patch.object(remote, "http_get", return_value=STEAM) as get:
            self.build("--steam", "--split-by-os")
            before = {p: p.read_bytes() for p in self.root.glob("games.*")}
            self.build("--offline", "--steam", "--split-by-os")
            get.assert_called_once()
            self.fetch.assert_called_once()
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertIn("PROCESS-NAME,Pilot.x86", self.rules("-linux"))
        self.assertNotIn("PROCESS-NAME,Pilot.x86", self.rules("-macos"))
        self.assertIn("PROCESS-NAME,PilotShared", self.rules("-macos") & self.rules("-linux"))
        self.assertNotRegex("\n".join(self.rules()), r"NoLeak|NoPlatform|editor-tool|start\.sh")

    def test_missing_platform_uses_only_its_own_snapshot(self):
        self.build("--split-by-os")
        # A shared name can take the Linux spelling in the combined build.
        # The snapshot itself must remain byte-identical across partial updates.
        snapshot = self.snap / "discord-macos.tsv"
        previous = snapshot.read_bytes()
        mac_rules = {r.lower() for r in self.rules("-macos")}
        self.fetch.return_value = [{"executables": [{"name": "Native", "os": "linux"}]}]
        self.build("--split-by-os")
        self.assertEqual(previous, snapshot.read_bytes())
        self.assertEqual(mac_rules, {r.lower() for r in self.rules("-macos")})
        self.assertEqual(self.rules("-linux"), {"PROCESS-NAME,Native"})
        self.fetch.side_effect = OSError("down")
        self.build("--split-by-os")
        self.assertEqual(self.rules("-linux"), {"PROCESS-NAME,Native"})
        self.assertEqual(previous, snapshot.read_bytes())
        self.assertEqual(mac_rules, {r.lower() for r in self.rules("-macos")})

    def test_failed_build_preserves_existing_providers(self):
        self.path.write_bytes(b"previous")
        self.fetch.return_value = [{"executables": [{"name": "Only.exe", "os": "win32"}]}]
        self.build("--split-by-os", "--path-rules", expected=1)
        self.assertEqual(self.path.read_bytes(), b"previous")
        self.assertFalse(self.txt.exists())

    def test_extra_rules_and_missing_output_override_unchanged_sources(self):
        extra = self.root / "extra.yaml"
        extra.write_text("payload:\n  - 'PROCESS-NAME,O''Brien' # comment\n  - 'DOMAIN,example.org'\n",
                         encoding="utf-8")
        args = ["--os", "linux", "--only-if-changed", "--rules-in", str(extra)]
        self.build(*args)
        self.assertIn("PROCESS-NAME,O'Brien", self.rules())
        self.assertIn("DOMAIN,example.org", self.rules())
        self.txt.unlink()
        self.build(*args)
        self.assertIn("PROCESS-NAME,O'Brien", self.rules())
        extra.write_text("PROCESS-NAME,Replacement\n", encoding="utf-8")
        self.build(*args)
        self.assertIn("PROCESS-NAME,Replacement", self.rules())
        self.assertNotIn("PROCESS-NAME,O'Brien", self.rules())

    def test_saved_json_and_explicit_deny(self):
        path = self.root / "apps.json"
        path.write_text(json.dumps(APPS), encoding="utf-8")
        deny = self.root / "deny.txt"
        deny.write_text("HOI4\nEasyAntiCheat.exe\n", encoding="utf-8")
        self.build("--discord-json", str(path), "--anticheat", "--deny", str(deny), "--case-insensitive")
        self.fetch.assert_not_called()
        rules = self.rules()
        self.assertNotRegex("\n".join(rules), r"hoi4|EasyAntiCheat\.exe")
        self.assertIn(r"PROCESS-NAME-REGEX,(?i)^Portal\.x86_64$", rules)


class SourceTests(unittest.TestCase):
    def test_xbox_probe_handles_gaps_and_missing_start(self):
        def available(url):
            return int(re.search(r"/Version/(\d+)/", url)[1]) in {12, 14, 19}

        with patch.object(remote, "http_exists", side_effect=available):
            self.assertEqual(remote.kgl_latest(10, max_gap=3), 14)
            self.assertEqual(remote.kgl_latest(15, max_gap=2), 14)

    def test_remote_and_local_nvidia_share_parser(self):
        data = (b"<FingerprintDB><Fingerprint><DisplayName>Game</DisplayName>"
                b"<Exe>One.exe</Exe></Fingerprint><Fingerprint>"
                b"<IsCreativeApplication>true</IsCreativeApplication>"
                b"<Exe>Other.exe</Exe></Fingerprint></FingerprintDB>")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fingerprint.db"
            path.write_bytes(data)
            self.assertEqual(remote.nvidia_parse(data), windows.parse_fingerprint(path))
            self.assertEqual(remote.nvidia_parse(data)[0], {"One.exe": {"Game"}})
