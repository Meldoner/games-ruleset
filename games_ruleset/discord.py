"""Fetch Discord's detectable applications and partition executables in one pass."""

import json
from pathlib import Path

from .names import NameMap, normalize_exe
from .platforms import platform_name
from .remote import http_get
from .storage import log, write_text

DISCORD_URL = "https://discord.com/api/v9/applications/detectable"


def fetch_discord() -> list[dict]:
    return json.loads(http_get(DISCORD_URL, timeout=60))


def discord_names(platforms: tuple[str, ...], source: Path | None, save: Path | None,
                  include_launchers: bool = False) -> dict[str, NameMap]:
    apps = json.loads(source.read_bytes()) if source else fetch_discord()
    if not isinstance(apps, list):
        raise ValueError("expected a list of Discord applications")
    result: dict[str, NameMap] = {os: {} for os in platforms}
    used_apps = skipped_launchers = 0
    for app in apps:
        game = str(app.get("name") or app.get("id") or "?")
        used = False
        for exe in app.get("executables") or []:
            os = platform_name(exe.get("os") or "")
            if os not in result:
                continue
            if exe.get("is_launcher") and not include_launchers:
                skipped_launchers += 1
                continue
            name = normalize_exe(exe.get("name") or "")
            if name:
                result[os].setdefault(name, set()).add(game)
                used = True
        if used:
            used_apps += 1
    if save and not source:
        write_text(save, json.dumps(apps, ensure_ascii=False))
    log(f"Discord: {used_apps}/{len(apps)} apps, {skipped_launchers} launchers skipped")
    return result
