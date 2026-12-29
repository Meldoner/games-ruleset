"""Load each source once per build. Snapshots belong to a single source and OS."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterator

from . import discord, remote, steam, windows
from .names import NameMap
from .storage import log, snapshot_load, snapshot_text, snapshot_value, write_text


def local_nvidia(paths: list[Path], include_apps: bool) -> Iterator[tuple[str, NameMap]]:
    for path in paths or windows.fingerprint_candidates()[:1]:
        try:
            names, mode = windows.parse_fingerprint(path, include_apps)
            yield f"NVIDIA {path.name} ({mode})", names
        except OSError as error:
            log(f"Cannot read {path}: {error}")


def local_xbox(paths: list[Path]) -> Iterator[tuple[str, NameMap]]:
    for path in paths or windows.known_list_candidates()[:1]:
        try:
            yield f"Xbox {path.name}", windows.parse_known_list(path)
        except OSError as error:
            log(f"Cannot read {path}: {error}")


def merge_files(files: Iterator[tuple[str, NameMap]]) -> NameMap:
    names: NameMap = {}
    for _, part in files:
        for name, games in part.items():
            names.setdefault(name, set()).update(games)
    return names


def nvidia_names(args) -> NameMap:
    if not args.remote:
        return merge_files(local_nvidia(args.fingerprint, args.nvidia_apps))

    url, sha = args.nvidia_url, None
    if not url:
        try:
            current = remote.nvidia_current()
            url, sha = current["url"], current.get("sha256")
        except (OSError, ValueError) as error:
            log(f"NVIDIA: manifest unavailable ({error}), using last known URL")
            url = snapshot_value(args.sources_dir, "nvidia_url.txt") or remote.NVIDIA_DEFAULT_URL
    names, mode = remote.nvidia_parse(remote.nvidia_download(url, sha), args.nvidia_apps)
    log(f"NVIDIA: {mode}")
    if names and args.sources_dir:
        write_text(args.sources_dir / "nvidia_url.txt", url + "\n")
    return names


def xbox_names(args) -> NameMap:
    if not args.remote:
        return merge_files(local_xbox(args.known))

    start = args.kgl_rev or int(snapshot_value(args.sources_dir, "xbox_rev.txt") or remote.KGL_DEFAULT_REV)
    rev = remote.kgl_latest(start)
    if not rev:
        raise RuntimeError(f"no Xbox revision found near {start}")
    raw = remote.http_get(remote.KGL_URL.format(rev=rev))
    names = remote.kgl_parse(remote.ms_decompress(raw))
    log(f"Xbox: revision {rev}")
    if names and args.sources_dir:
        write_text(args.sources_dir / "xbox_rev.txt", f"{rev}\n")
    return names


def snapshot(args, key: str, os: str, names: NameMap) -> NameMap:
    if not args.sources_dir:
        return names
    # Keep the original Windows filenames for compatibility.
    suffix = "" if os == "windows" else f"-{os}"
    path = args.sources_dir / f"{key}{suffix}.tsv"
    if not names and path.is_file():
        log(f"Using snapshot {path}")
        return snapshot_load(path)
    if names and (key != "registry" or args.snapshot_registry):
        write_text(path, snapshot_text(names))
    return names


def load_sources(args) -> Iterator[tuple[str, str, NameMap]]:
    """Schedule each download once and yield results in source priority order."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = []

        def schedule(key, label, platforms, load):
            job = None if args.offline else pool.submit(load)
            jobs.append((key, label, platforms, job))

        if not args.no_discord:
            schedule("discord", "Discord detectable", args.os,
                     lambda: discord.discord_names(args.os, args.discord_json, args.save_json))
        if "windows" in args.os:
            if not args.no_nvidia:
                schedule("nvidia", "NVIDIA fingerprint.db", ("windows",),
                         lambda: {"windows": nvidia_names(args)})
            if not args.no_xbox:
                schedule("xbox", "Xbox KnownGameList", ("windows",),
                         lambda: {"windows": xbox_names(args)})
            if not args.no_registry:
                schedule("registry", "Registry GameConfigStore", ("windows",),
                         lambda: {"windows": windows.read_gameconfigstore()})
        native = tuple(os for os in args.os if os in steam.NATIVE_PLATFORMS)
        if args.steam and native:
            schedule("steam", "Steam via Ludusavi", native,
                     lambda: steam.collect_native(remote.http_get(steam.CACHE_URL), native))

        for key, label, platforms, job in jobs:
            try:
                live = job.result() if job else {}
            except Exception as error:
                log(f"{label}: {error}")
                live = {}
            for os in platforms:
                names = snapshot(args, key, os, live.get(os, {}))
                log(f"{label} ({os}): {len(names)} names")
                if names:
                    yield os, label, names
