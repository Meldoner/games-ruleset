"""
Builds a Mihomo rule-provider (behavior: classical) from executable names
of games in Discord's public "detectable applications" list.

Source: https://discord.com/api/v9/applications/detectable
Mihomo rules: https://wiki.metacubex.one/en/config/rules/

Only the Python standard library is used.

Examples:
    python -m scripts.discord                       # -> games.yaml
    python -m scripts.discord -o games.txt --format text
    python -m scripts.discord --os all --comments
    python -m scripts.discord --input detectable.json --extra my_games.txt
    python -m scripts.discord --path-rules --case-insensitive
    python -m scripts.discord --collapse-ue   # one regex for Unreal *-Shipping.exe
    python -m scripts.discord --anticheat     # + EAC, BattlEye, Vanguard, FACEIT, ...

Config usage:
    find-process-mode: always   # or strict
    rule-providers:
      games:
        type: file              # or http with url:
        behavior: classical
        format: yaml            # text, if --format text
        path: ./ruleset/games.yaml
    rules:
      - RULE-SET,games,PROXY
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from games_ruleset.discord import DISCORD_URL, discord_names
from games_ruleset.names import filtered_names, read_names
from games_ruleset.platforms import add_platform_argument
from games_ruleset.rules import Catalog, render
from games_ruleset.storage import log, write_text


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.discord",
                                 description="Discord detectable -> Mihomo rule-provider")
    ap.add_argument("-o", "--output", type=Path, default=Path("games.yaml"))
    ap.add_argument("--format", choices=["yaml", "text"], default="yaml",
                    help="rule-provider format (default: yaml)")
    ap.add_argument("--input", type=Path,
                    help="use a saved detectable.json instead of downloading")
    ap.add_argument("--save-json", type=Path,
                    help="save the downloaded JSON (for reuse with --input)")
    add_platform_argument(ap, "windows")
    ap.add_argument("--include-launchers", action="store_true",
                    help="include executables marked is_launcher")
    ap.add_argument("--no-denylist", action="store_true",
                    help="do not filter generic names (game.exe, java.exe, ...)")
    ap.add_argument("--deny", type=Path, action="append", default=[],
                    help="file with extra names to exclude, one per line")
    ap.add_argument("--extra", type=Path, action="append", default=[],
                    help="file with extra exe names to add, one per line")
    ap.add_argument("--comments", action="store_true",
                    help="(yaml) add game names as comments above each rule")
    ap.add_argument("--collapse-ue", action="store_true",
                    help="replace all *-Win64/Win32/WinGDK-Shipping.exe names with one "
                         "PROCESS-NAME-REGEX rule (Unreal Engine games)")
    ap.add_argument("--anticheat", action="store_true",
                    help="add built-in anti-cheat process rules (EAC, BattlEye, Vanguard, "
                         "FACEIT, ACE, Javelin, GameGuard, XIGNCODE)")
    ap.add_argument("--case-insensitive", action="store_true",
                    help="emit PROCESS-NAME-REGEX,(?i)^name$ instead of PROCESS-NAME "
                         "(slower with thousands of rules)")
    ap.add_argument("--path-rules", action="store_true",
                    help="also add PROCESS-PATH-REGEX rules for Steam/Epic/Riot folders")
    args = ap.parse_args()

    source = str(args.input or DISCORD_URL)
    try:
        parts = discord_names(args.os, args.input, args.save_json, args.include_launchers)
    except (OSError, ValueError) as error:
        log(f"Discord: {error}")
        return 1
    deny = {name.lower() for name in read_names(args.deny)}
    catalog = Catalog(comments=args.comments)
    for part in [*parts.values(), read_names(args.extra)]:
        for name, games in filtered_names(part, deny=deny, keep_generic=args.no_denylist, keep_apps=True):
            catalog.add(name, games)
    rules = catalog.rules(args.os, collapse_ue=args.collapse_ue, anticheat=args.anticheat,
                          path_rules=args.path_rules, case_insensitive=args.case_insensitive,
                          deny=deny)
    if not rules:
        log("No usable game data.")
        return 1
    write_text(args.output, render(rules, [source], args.os, args.format, comments=args.comments))
    log(f"Wrote {len(rules)} rules to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
