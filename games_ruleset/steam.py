"""Read Steam launch options from the Ludusavi cache or local Steam PICS data."""

import re
from collections.abc import Iterator

from .names import NameMap, normalize_exe
from .platforms import platform_name

CACHE_URL = "https://raw.githubusercontent.com/mtkennerly/ludusavi-manifest/data/data/steam-game-cache.yaml"
NATIVE_PLATFORMS = ("linux", "macos")
SKIP_LAUNCH_TYPES = {"editor", "server", "config", "manual", "benchmark", "openvroverlay"}
NON_BINARY = (".sh", ".bat", ".cmd", ".command", ".dmg", ".zip", ".jar", ".py",
              ".txt", ".pdf", ".html", ".url", ".desktop")


def launches(app: dict, platforms: tuple[str, ...], *, allow_untagged: bool = False,
             include_tools: bool = False) -> Iterator[tuple[str, str, set[str]]]:
    """Yield the executable, original path and matching platforms for each launch."""
    for entry in app.get("launch") or []:
        if not isinstance(entry, dict):
            continue
        if not include_tools and str(entry.get("type")).lower() in SKIP_LAUNCH_TYPES:
            continue
        raw = entry.get("executable")
        name = normalize_exe(raw) if isinstance(raw, str) else None
        if not name:
            continue
        lower = name.lower()
        if lower.endswith(NON_BINARY):
            continue

        oslist = (entry.get("config") or {}).get("oslist") or ""
        targets = set(platforms)
        if oslist or not allow_untagged:
            targets.intersection_update(platform_name(part) for part in oslist.split(","))
        if lower.endswith(".exe"):
            targets &= {"windows"}
        elif lower.endswith(".app"):
            targets &= {"macos"}
        else:
            targets.discard("windows")
        if targets:
            yield name, raw, targets


def cache_entries(data: bytes) -> Iterator[tuple[int, dict]]:
    """Each top-level numeric key starts an independent Steam app.

    Parse one entry at a time to avoid building an object tree for the entire
    cache (including tens of thousands of unrelated Steam Cloud records).
    """
    import yaml

    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    start = None
    for match in re.finditer(rb"(?m)^[0-9]+:|\Z", data):
        if start is not None:
            block = data[start:match.start()]
            if b"launch:" in block and b"oslist:" in block:
                yield from yaml.load(block, Loader=loader).items()
        start = match.start()


def collect_native(data: bytes, platforms: tuple[str, ...]) -> dict[str, NameMap]:
    """Only explicitly tagged native launches can enter the non-Windows lists."""
    result: dict[str, NameMap] = {os: {} for os in platforms}
    for appid, app in cache_entries(data):
        title = str(app.get("installDir") or f"Steam {appid}")
        for name, _, targets in launches(app, platforms):
            for os in targets:
                result[os].setdefault(name, set()).add(title)
    return result
