"""Build a combined Mihomo games provider and optional per-OS files."""

import argparse
import sys
from pathlib import Path

from .names import NameMap, filtered_names, read_names
from .platforms import add_platform_argument
from .rules import Catalog, render
from .sources import load_sources
from .storage import log, write_text


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="python -m games_ruleset",
                                 description="Build combined and per-platform Mihomo game providers")
    ap.add_argument("-o", "--output", type=Path, default=Path("all_games.yaml"))
    ap.add_argument("--format", choices=["yaml", "text"], default="yaml")
    ap.add_argument("--no-discord", action="store_true")
    ap.add_argument("--no-nvidia", action="store_true")
    ap.add_argument("--nvidia-apps", action="store_true",
                    help="keep NVIDIA entries marked IsCreativeApplication (VLC, Blender ...)")
    ap.add_argument("--no-xbox", action="store_true")
    ap.add_argument("--no-registry", action="store_true")
    ap.add_argument("--discord-json", type=Path, help="saved detectable.json instead of download")
    ap.add_argument("--save-json", type=Path, help="save downloaded Discord JSON")
    ap.add_argument("--remote", action="store_true",
                    help="download NVIDIA fingerprint.db and Xbox KnownGameList from their servers "
                         "instead of reading local files")
    ap.add_argument("--nvidia-url", help="fingerprint.db link (default: sources/nvidia_url.txt)")
    ap.add_argument("--kgl-rev", type=int, help="Xbox KGL revision to start probing from "
                                                 "(default: sources/xbox_rev.txt)")
    ap.add_argument("--fingerprint", type=Path, action="append", default=[])
    ap.add_argument("--known", type=Path, action="append", default=[])
    ap.add_argument("--rules-in", type=Path, action="append", default=[],
                    help="extra rule files to merge (yaml or text), e.g. steam_games.yaml")
    ap.add_argument("--extra", type=Path, action="append", default=[],
                    help="plain process name list, one per line")
    ap.add_argument("--deny", type=Path, action="append", default=[],
                    help="names to exclude, one per line")
    ap.add_argument("--keep-generic", action="store_true")
    ap.add_argument("--keep-apps", action="store_true",
                    help="keep non-game programs (OBS, Spotify, launchers ...)")
    ap.add_argument("--collapse-ue", action="store_true",
                    help="one regex for all *-Win64/Win32/WinGDK-Shipping.exe")
    ap.add_argument("--anticheat", action="store_true", help="add anti-cheat process rules")
    ap.add_argument("--path-rules", action="store_true",
                    help="add PROCESS-PATH-REGEX for Steam/Epic/Riot folders")
    ap.add_argument("--case-insensitive", action="store_true",
                    help="PROCESS-NAME-REGEX,(?i)^name$ instead of PROCESS-NAME")
    ap.add_argument("--sources-dir", type=Path,
                    help="keep per-source snapshots here (<name>.tsv); used for change "
                         "detection and as fallback when a source is unavailable")
    ap.add_argument("--snapshot-registry", action="store_true",
                    help="also snapshot the GameConfigStore registry (your own PC's games)")
    ap.add_argument("--only-if-changed", action="store_true",
                    help="ignore timestamp-only changes when comparing output files")
    ap.add_argument("--no-timestamp", action="store_true",
                    help="omit the 'Generated' line, so identical input gives an identical file")
    ap.add_argument("--text-output", type=Path,
                    help="also write the same rules in text format to this file")
    ap.add_argument("--comments", action="store_true",
                    help="(yaml) sources [D/N/X/R/S/F] and game names above each rule")
    add_platform_argument(ap)
    ap.add_argument("--split-by-os", action="store_true",
                    help="also write a file per OS, e.g. games-linux.yaml")
    ap.add_argument("--steam", action="store_true",
                    help="include native Linux and macOS launches from the Ludusavi Steam cache")
    ap.add_argument("--offline", action="store_true",
                    help="read only snapshots in --sources-dir and explicit rule/name files")
    args = ap.parse_args(argv)
    if args.offline and not args.sources_dir:
        ap.error("--offline needs --sources-dir")
    if args.offline and (args.remote or args.discord_json or args.fingerprint or args.known):
        ap.error("--offline cannot be combined with live sources")
    if args.text_output and args.text_output == args.output:
        ap.error("--output and --text-output must be different files")
    return args


def read_rule_files(paths: list[Path]) -> tuple[NameMap, dict[str, str]]:
    names: NameMap = {}
    rules = {}
    for path in paths:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line == "payload:":
                continue
            if line.startswith("- "):
                line = line[2:].strip()
            if line.startswith(("'", '"')):
                quote = line[0]
                line = line[1:].rsplit(quote, 1)[0].replace(quote * 2, quote)
            else:
                line = line.partition(" #")[0].strip()
            if line.upper().startswith("PROCESS-NAME,"):
                names.setdefault(line.split(",", 1)[1].strip(), set()).add(f"file:{path.name}")
            elif line:
                rules.setdefault(line, f"from {path.name}")
    return names, rules


def output_paths(args, os: str | None):
    outputs = [(args.output, args.format)]
    if args.text_output:
        outputs.append((args.text_output, "text"))
    for path, fmt in outputs:
        if os:
            path = path.with_name(f"{path.stem}-{os}{path.suffix}")
        yield path, fmt


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    deny = {name.lower() for name in read_names(args.deny)}

    combined = Catalog(comments=args.comments)
    separate = {os: Catalog(comments=args.comments) for os in args.os} if args.split_by_os else {}

    def collect(label, names, targets):
        for target in targets:
            if label not in target.sources:
                target.sources.append(label)
        for name, games in filtered_names(names, deny=deny, keep_generic=args.keep_generic,
                                         keep_apps=args.keep_apps):
            # The combined catalog goes first and chooses a consistent spelling.
            for target in targets:
                name = target.add(name, games, label[0])

    for os, label, names in load_sources(args):
        collect(label, names, [combined, separate[os]] if separate else [combined])
    for os, catalog in separate.items():
        if not catalog.entries:
            log(f"No usable game data for {os}. Leaving existing providers untouched.")
            return 1

    catalogs = {None: combined, **separate}
    imported, extra_rules = read_rule_files(args.rules_in)
    if args.rules_in or args.extra:
        label = "Files " + ", ".join(p.name for p in args.rules_in + args.extra)
        collect(label, imported, catalogs.values())
        collect(label, read_names(args.extra), catalogs.values())
    if not combined.entries and not extra_rules:
        log("No usable game data. Leaving existing providers untouched.")
        return 1

    for os, catalog in catalogs.items():
        platforms = (os,) if os else args.os
        catalog.extra_rules.update(extra_rules)
        rules = catalog.rules(platforms, collapse_ue=args.collapse_ue, anticheat=args.anticheat,
                              path_rules=args.path_rules, case_insensitive=args.case_insensitive,
                              deny=deny)
        for path, fmt in output_paths(args, os):
            text = render(rules, catalog.sources, platforms, fmt, comments=args.comments,
                          timestamp=not args.no_timestamp)
            changed = write_text(path, text, ignore_timestamp=args.only_if_changed and not args.no_timestamp)
            log(f"{path}: {len(rules)} rules ({'updated' if changed else 'unchanged'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
