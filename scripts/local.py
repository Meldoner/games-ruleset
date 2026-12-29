"""
Collects game executable names from local Windows game-detection databases
and builds a Mihomo rule-provider (behavior: classical).

Sources (run on Windows; each can be disabled or pointed to a file manually):
  1. NVIDIA fingerprint.db   - game database of GeForce Experience / NVIDIA App.
                               XML (<FingerprintDB><Fingerprint>...); if the local
                               file is compressed or binary, exe names are extracted
                               heuristically.
  2. KnownGameList.bin       - Microsoft list used by Xbox Game Bar / Game Mode.
                               Undocumented binary: exe names are extracted as
                               UTF-16 / ASCII strings.
  3. Registry GameConfigStore - games Windows has already detected on this PC
                               (HKCU\\System\\GameConfigStore\\Children, MatchedExeFullPath).

Files are found automatically in the usual folders; if not, pass them explicitly:
    python -m scripts.local --fingerprint "C:/path/fingerprint.db" --known "C:/path/KnownGameList.bin"

Examples:
    python -m scripts.local                      # -> local_games.yaml
    python -m scripts.local --comments --collapse-ue
    python -m scripts.local --names-out names.txt   # for python -m scripts.discord --extra
    python -m scripts.local --list-sources          # only show which files were found

Only the Python standard library is used.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from games_ruleset.names import filtered_names
from games_ruleset.rules import Catalog, render
from games_ruleset.sources import local_nvidia, local_xbox
from games_ruleset.storage import log, write_text
from games_ruleset.windows import fingerprint_candidates, known_list_candidates, read_gameconfigstore


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.local",
                                 description="NVIDIA fingerprint.db + Xbox KnownGameList.bin -> Mihomo rules")
    ap.add_argument("--fingerprint", type=Path, action="append", default=[],
                    help="path to NVIDIA fingerprint.db (auto-detected if omitted)")
    ap.add_argument("--known", type=Path, action="append", default=[],
                    help="path to KnownGameList.bin (auto-detected if omitted)")
    ap.add_argument("--no-nvidia", action="store_true")
    ap.add_argument("--nvidia-apps", action="store_true",
                    help="keep NVIDIA entries marked IsCreativeApplication (VLC, Blender ...)")
    ap.add_argument("--no-xbox", action="store_true")
    ap.add_argument("--no-registry", action="store_true", help="skip GameConfigStore registry")
    ap.add_argument("--list-sources", action="store_true", help="only print found files and exit")
    ap.add_argument("-o", "--output", type=Path, default=Path("local_games.yaml"))
    ap.add_argument("--format", choices=["yaml", "text"], default="yaml")
    ap.add_argument("--comments", action="store_true", help="(yaml) game names above rules")
    ap.add_argument("--collapse-ue", action="store_true",
                    help="one regex rule instead of all *-Win64-Shipping.exe names")
    ap.add_argument("--keep-generic", action="store_true", help="keep names like game.exe")
    ap.add_argument("--names-out", type=Path, help="also write a plain exe list")
    args = ap.parse_args()

    if args.list_sources:
        fps = [] if args.no_nvidia else (args.fingerprint or fingerprint_candidates())
        kgl = [] if args.no_xbox else (args.known or known_list_candidates())
        print("NVIDIA fingerprint:", *(fps or ["not found"]), sep="\n  ")
        print("Xbox KnownGameList:", *(kgl or ["not found"]), sep="\n  ")
        return 0

    catalog = Catalog(comments=args.comments)

    def collect(label, names):
        catalog.sources.append(label)
        for name, games in filtered_names(names, keep_generic=args.keep_generic, keep_apps=True):
            catalog.add(name, games)

    if not args.no_nvidia:
        for label, names in local_nvidia(args.fingerprint, args.nvidia_apps):
            collect(label, names)
    if not args.no_xbox:
        for label, names in local_xbox(args.known):
            collect(label, names)
    if not args.no_registry and (registry := read_gameconfigstore()):
        collect(r"Registry HKCU\System\GameConfigStore", registry)

    if not catalog.entries:
        log("Nothing collected.")
        return 1
    platforms = ("windows",)
    rules = catalog.rules(platforms, collapse_ue=args.collapse_ue)
    write_text(args.output, render(rules, catalog.sources, platforms, args.format, comments=args.comments))
    if args.names_out:
        names = [r.removeprefix("PROCESS-NAME,") for r in rules if r.startswith("PROCESS-NAME,")]
        write_text(args.names_out, "\n".join(names) + "\n")
    log(f"Wrote {len(rules)} rules to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
