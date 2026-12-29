"""
Builds a Mihomo rule-provider (behavior: classical) from Steam app configs:
the same data SteamDB shows on /app/<id>/config/ (installdir + launch options),
fetched directly from Steam PICS with an anonymous login. SteamDB itself is
not scraped (it forbids crawling and sits behind Cloudflare).

Requirements:
    pip install "steam-next[client]"     # maintained fork of ValvePython/steam
    (the original "steam[client]" also works where it installs)

Where app IDs come from (combine freely):
    --appid 1808500 --appid 570         explicit IDs
    --appids-file ids.txt               one ID per line ('#' comments allowed)
    --steam-library "D:/SteamLibrary"   installed games (steamapps/appmanifest_*.acf);
                                        repeat for every library folder
    --all --api-key KEY                 every game on Steam via IStoreService/GetAppList
                                        (key: https://steamcommunity.com/dev/apikey).
                                        ~150k+ apps, takes a while; use --cache.

Examples:
    python -m scripts.steam --appid 1808500
    python -m scripts.steam --steam-library "C:/Program Files (x86)/Steam" --path-rules per-game
    python -m scripts.steam --all --api-key XXXX --cache steam_cache.json --comments

Output can be merged with python -m scripts.discord: write a plain list with
--names-out names.txt and pass it there as --extra names.txt.

Note on Unreal Engine games: the launch exe (e.g. PioneerGame.exe for ARC Raiders)
is often a small stub that starts <Name>-Win64-Shipping.exe, the process that
actually uses the network. Use --path-rules per-game (one rule per game folder, catches
every exe inside) or --ue-shipping (adds the guessed Shipping name).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from games_ruleset.names import is_junk
from games_ruleset.platforms import add_platform_argument
from games_ruleset.rules import Catalog, STEAM_PATH_RULE, render, rx_escape
from games_ruleset.storage import log, write_text
from games_ruleset.steam import launches


# ---------- app ID sources ----------

def ids_from_file(path: Path) -> set[int]:
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line.isdigit():
            out.add(int(line))
    return out


def ids_from_library(root: Path) -> set[int]:
    """Reads appmanifest_<id>.acf from a Steam library (root or its steamapps)."""
    steamapps = root if root.name.lower() == "steamapps" else root / "steamapps"
    libraries = {steamapps}
    vdf = steamapps / "libraryfolders.vdf"
    if vdf.exists():
        for path in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="ignore")):
            libraries.add(Path(path.replace("\\\\", "\\")) / "steamapps")

    ids = set()
    for library in libraries:
        for manifest in library.glob("appmanifest_*.acf"):
            appid = manifest.stem.removeprefix("appmanifest_")
            if appid.isdigit():
                ids.add(int(appid))
    return ids


def ids_from_store(api_key: str) -> set[int]:
    """All games via IStoreService/GetAppList (paginated, needs a Web API key)."""
    ids, last = set(), 0
    while True:
        q = urllib.parse.urlencode({
            "key": api_key, "include_games": "true", "include_dlc": "false",
            "include_software": "false", "include_videos": "false",
            "include_hardware": "false", "max_results": 50000, "last_appid": last,
        })
        url = f"https://api.steampowered.com/IStoreService/GetAppList/v1/?{q}"
        with urllib.request.urlopen(url, timeout=60) as r:
            resp = json.load(r).get("response", {})
        apps = resp.get("apps", [])
        ids.update(a["appid"] for a in apps)
        log(f"  GetAppList: {len(ids)} apps so far")
        if not resp.get("have_more_results"):
            return ids
        last = resp.get("last_appid", apps[-1]["appid"] if apps else last)


# ---------- PICS ----------

def fetch_appinfo(ids: list[int], cache: dict[str, dict], chunk: int, cache_path: Path | None) -> None:
    """Fills cache {appid: {name, type, installdir, launch}} from Steam PICS."""
    todo = [i for i in ids if str(i) not in cache]
    if not todo:
        return
    from steam.client import SteamClient  # imported lazily: only needed for fetching

    client = SteamClient()
    log("Logging in to Steam anonymously ...")
    if client.anonymous_login() != 1:  # EResult.OK
        raise RuntimeError("anonymous login failed")
    try:
        for n in range(0, len(todo), chunk):
            part = todo[n:n + chunk]
            for attempt in range(3):
                try:
                    info = client.get_product_info(apps=part, timeout=60) or {}
                    break
                except Exception as e:  # noqa: BLE001
                    log(f"  retry {attempt + 1}: {e}")
                    time.sleep(5)
                    if not client.logged_on:
                        client.anonymous_login()
            else:
                log(f"  giving up on {len(part)} apps starting at {part[0]}")
                continue
            for appid, a in (info.get("apps") or {}).items():
                common, config = a.get("common") or {}, a.get("config") or {}
                cache[str(appid)] = {
                    "name": common.get("name", ""),
                    "type": str(common.get("type", "")).lower(),
                    "installdir": config.get("installdir", ""),
                    "launch": list((config.get("launch") or {}).values()),
                }
            for appid in part:  # remember apps PICS returned nothing for
                cache.setdefault(str(appid), {"name": "", "type": "", "installdir": "", "launch": []})
            log(f"  PICS: {min(n + chunk, len(todo))}/{len(todo)}")
            if cache_path:
                cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    finally:
        client.logout()


# ---------- extraction ----------

def extract(cache: dict[str, dict], ids: set[int], args) -> tuple[dict[str, set[str]], dict[str, str]]:
    """Returns ({exe: {game names}}, {installdir: game name})."""
    types = None if args.types == "all" else set(args.types.split(","))
    exes: dict[str, set[str]] = {}
    dirs: dict[str, str] = {}
    for appid in sorted(ids):
        a = cache.get(str(appid))
        if not a or (types is not None and a["type"] not in types):
            continue
        name = a["name"] or str(appid)
        found = False
        for base, raw, _ in launches(a, args.os, allow_untagged=True, include_tools=args.launch_types == "all"):
            if not args.keep_generic and is_junk(base):
                continue
            low = base.lower()
            exes.setdefault(base, set()).add(name)
            found = True
            # UE stub usually sits in the game root and starts Binaries/Win64/<Name>-Win64-Shipping.exe
            at_root = "/" not in re.sub(r"^\./+", "", raw.strip().replace("\\", "/"))
            if args.ue_shipping and at_root and low.endswith(".exe") and "-shipping" not in low:
                exes.setdefault(f"{base[:-4]}-Win64-Shipping.exe", set()).add(name + " (UE guess)")
        if a["installdir"] and (found or args.dirs_for_all):
            dirs[a["installdir"]] = name
    return exes, dirs


# ---------- output ----------

def rule_for_dir(d: str) -> str:
    return rf"{STEAM_PATH_RULE}{rx_escape(d)}[\\/]"


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.steam",
                                 description="Steam PICS app config -> Mihomo rule-provider")
    src = ap.add_argument_group("app IDs")
    src.add_argument("--appid", type=int, action="append", default=[])
    src.add_argument("--appids-file", type=Path, action="append", default=[])
    src.add_argument("--steam-library", type=Path, action="append", default=[],
                     help="Steam folder or library folder; reads installed games")
    src.add_argument("--all", action="store_true", help="all Steam games (needs --api-key)")
    src.add_argument("--api-key", help="Steam Web API key for --all")
    ap.add_argument("-o", "--output", type=Path, default=Path("steam_games.yaml"))
    ap.add_argument("--format", choices=["yaml", "text"], default="yaml")
    ap.add_argument("--cache", type=Path, help="JSON cache of fetched app configs (resumable)")
    ap.add_argument("--chunk", type=int, default=200, help="apps per PICS request")
    add_platform_argument(ap, "windows")
    ap.add_argument("--types", default="game", help="app types: game,application,demo,tool... or all")
    ap.add_argument("--launch-types", default="playable", choices=["playable", "all"],
                    help="'playable' skips editor, server and configuration entries")
    ap.add_argument("--keep-generic", action="store_true", help="keep names like game.exe, launcher.exe")
    ap.add_argument("--path-rules", choices=["none", "per-game", "all"], default="none",
                    help="per-game: PROCESS-PATH-REGEX for each game's installdir; "
                         "all: one rule for the whole steamapps/common")
    ap.add_argument("--dirs-for-all", action="store_true",
                    help="per-game path rules also for games without a usable exe")
    ap.add_argument("--ue-shipping", action="store_true",
                    help="also add <Name>-Win64-Shipping.exe guesses (Unreal Engine)")
    ap.add_argument("--case-insensitive", action="store_true")
    ap.add_argument("--comments", action="store_true")
    ap.add_argument("--names-out", type=Path, help="also write a plain exe list (for --extra)")
    args = ap.parse_args()

    ids: set[int] = set(args.appid)
    for f in args.appids_file:
        ids |= ids_from_file(f)
    for lib in args.steam_library:
        found = ids_from_library(lib)
        log(f"{lib}: {len(found)} installed apps")
        ids |= found
    if args.all:
        if not args.api_key:
            ap.error("--all needs --api-key")
        log("Fetching app list from IStoreService/GetAppList ...")
        ids |= ids_from_store(args.api_key)
    if not ids:
        ap.error("no app IDs: use --appid, --appids-file, --steam-library or --all")

    cache: dict[str, dict] = {}
    if args.cache and args.cache.exists():
        cache = json.loads(args.cache.read_text(encoding="utf-8"))
        log(f"Cache: {len(cache)} apps")
    try:
        fetch_appinfo(sorted(ids), cache, args.chunk, args.cache)
    except ImportError:
        log('Missing library: pip install "steam-next[client]"')
        return 1
    except Exception as e:  # noqa: BLE001
        log(f"Steam request failed: {e}")
        if not any(str(i) in cache for i in ids):
            return 1
        log("Continuing with cached data")

    exes, dirs = extract(cache, ids, args)
    catalog = Catalog(comments=args.comments)
    for name, games in exes.items():
        catalog.add(name, games)
    if args.path_rules == "all":
        catalog.extra_rules[STEAM_PATH_RULE] = "all Steam games"
    elif args.path_rules == "per-game":
        for directory in sorted(dirs, key=str.lower):
            if "," not in directory and directory.isprintable():
                catalog.extra_rules[rule_for_dir(directory)] = dirs[directory]
    rules = catalog.rules(args.os, case_insensitive=args.case_insensitive)
    if not rules:
        log("No usable game data.")
        return 1
    sources = [f"Steam PICS app config ({len(ids)} app IDs)"]
    write_text(args.output, render(rules, sources, args.os, args.format, comments=args.comments))
    if args.names_out:
        write_text(args.names_out, "\n".join(sorted(exes, key=str.lower)) + "\n")
    log(f"Apps: {len(ids)}, exe names: {len(exes)}, game folders: {len(dirs)} -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
