"""Normalization and filtering of executable and app bundle names."""

import re
from collections.abc import Iterator
from pathlib import Path

NameMap = dict[str, set[str]]

GENERIC_NAMES = {
    "game.exe", "launcher.exe", "client.exe", "start.exe", "setup.exe", "main.exe",
    "app.exe", "run.exe", "play.exe", "update.exe", "updater.exe", "java.exe",
    "javaw.exe", "python.exe", "pythonw.exe", "node.exe", "nw.exe", "electron.exe",
    "chrome.exe", "msedge.exe", "firefox.exe", "explorer.exe", "cmd.exe",
    "powershell.exe", "conhost.exe", "rundll32.exe", "svchost.exe", "dosbox.exe",
    "scummvm.exe", "love.exe", "steam.exe", "steamwebhelper.exe",
    "unitycrashhandler64.exe", "unitycrashhandler32.exe", "crashreportclient.exe",
    "unins000.exe", "uninstall.exe", "vcredist_x64.exe", "vcredist_x86.exe",
    "dxsetup.exe", "dxwebsetup.exe", "applicationframehost.exe",
}

# Non-game programs that show up in Discord/NVIDIA/Xbox lists (recording, streaming,
# chat, media, creative tools, store launchers). Routing them through a game proxy
# is usually unwanted. Disable with --keep-apps, extend with --deny FILE.
NON_GAME_APPS = {
    # streaming / recording / overlays
    "obs.exe", "obs32.exe", "obs64.exe", "streamlabs obs.exe", "streamlabs desktop.exe",
    "xsplit.core.exe", "medal.exe", "outplayed.exe", "nvcontainer.exe", "nvidia share.exe",
    "nvidia broadcast.exe", "action.exe", "bandicam.exe", "fraps.exe", "shadowplay.exe",
    "gamebar.exe", "gamebarftserver.exe", "overwolf.exe", "rtss.exe", "msiafterburner.exe",
    # chat / calls
    "discord.exe", "discordptb.exe", "discordcanary.exe", "telegram.exe", "skype.exe",
    "slack.exe", "teams.exe", "ms-teams.exe", "zoom.exe", "ts3client_win64.exe",
    "ts3client_win32.exe", "teamspeak.exe", "mumble.exe", "whatsapp.exe", "viber.exe",
    # media
    "spotify.exe", "vlc.exe", "mpc-hc.exe", "mpc-hc64.exe", "mpc-be64.exe", "potplayer.exe",
    "potplayermini.exe", "potplayermini64.exe", "foobar2000.exe", "aimp.exe", "itunes.exe",
    "music.ui.exe", "wmplayer.exe", "netflix.exe", "kodi.exe", "plex.exe",
    # creative / dev tools
    "photoshop.exe", "illustrator.exe", "afterfx.exe", "adobe premiere pro.exe",
    "blender.exe", "gimp-2.10.exe", "krita.exe", "resolve.exe", "audacity.exe",
    "fl64.exe", "ableton live 11 suite.exe", "code.exe", "devenv.exe", "idea64.exe",
    "pycharm64.exe", "rider64.exe", "unity.exe", "unity hub.exe", "unrealeditor.exe",
    "ue4editor.exe", "godot.exe", "notepad++.exe", "sublime_text.exe", "figma.exe",
    # store launchers (big downloads should not go through a game proxy)
    "epicgameslauncher.exe", "eadesktop.exe", "origin.exe", "battle.net.exe",
    "galaxyclient.exe", "upc.exe", "ubisoftconnect.exe", "riotclientservices.exe",
    "steamservice.exe", "playnite.desktopapp.exe", "itch.exe", "xboxpcapp.exe",
    # system / misc
    "wallpaper32.exe", "wallpaper64.exe", "lively.exe", "msedgewebview2.exe",
    "searchhost.exe", "textinputhost.exe", "taskmgr.exe", "notepad.exe", "mspaint.exe",
}


# Also check stems so that e.g. Launcher.x86_64 and Steam.app are filtered.
NATIVE_SUFFIX = re.compile(r"(?:\.bin)?\.(?:app|x86(?:_64)?|x64|amd64|i[36]86|appimage|bin)$", re.I)
GENERIC_STEMS = {name.removesuffix(".exe") for name in GENERIC_NAMES} | {
    "sh", "bash", "zsh", "dash", "fish", "env", "open", "xdg-open", "wine", "wine64",
    "wineserver", "proton", "mono", "dotnet", "python3", "ruby", "java", "javaw",
    "nwjs", "runner", "mac_runner", "mac_steam", "mac", "macos", "linux", "osx",
    "rungame", "startgame", "launch", "steamshim_parent", "steam_appid", "dowser",
    "chromium", "safari", "google chrome", "opera", "brave", "steam_osx", "steamwebhelper",
    "sdlapp", "cider", "ags", "winsetup", "ddc", "ddc_xdg", "udkgame", "parent",
    "config", "settings", "install", "server", "editor", "test", "demo", "player",
    "terminal", "finder", "system", "helper", "curl", "wget", "ssh", "git", "make",
    "aws", "wc", "dig", "bc", "tr", "dd", "zig", "mc", "hex", "bg", "fm",
    "javaapplauncher", "javaapplicationstub", "wineskinlauncher", "steamlauncher",
    "steamosx", "steam-mac", "steam_mac", "steam_build_mac", "steamtest", "macosx",
    "gamelauncher", "linuxlauncher", "launchconfig", "launch_config", "launch_game",
    "launchlinux", "launchscript", "launch64", "game.macos", "game.run", "game.unx",
    "game.x86_94", "paradox launcher", "linuxsteamlauncher", "steamworksexample",
}
APP_STEMS = {name.removesuffix(".exe") for name in NON_GAME_APPS}


def normalize_exe(name: str) -> str | None:
    """Extract a process or bundle basename regardless of the build host OS."""
    name = name.strip().lstrip(">").strip().strip('"').replace("\\", "/").rstrip("/")
    base = name.rsplit("/", 1)[-1].strip()
    if (not base or base in {".", ".."} or "://" in name or "," in base
            or not base.isprintable() or len(base) > 255):
        return None
    return base


def is_junk(name: str) -> bool:
    key = name.lower()
    if key.endswith(".exe"):
        stem = key[:-4]
        return len(stem) < 2 or stem.isdigit() or key in GENERIC_NAMES
    stem = NATIVE_SUFFIX.sub("", key)
    return (len(stem) < 2 or stem.isdigit() or stem in GENERIC_STEMS
            or re.fullmatch(r"python\d+(?:\.\d+)?", stem) is not None
            or key == "%command%" or "???" in key
            or key.endswith((".cfg", ".icns", ".xdg", ".deb", ".ios")))


def is_non_game(name: str) -> bool:
    key = name.lower()
    return key in NON_GAME_APPS or NATIVE_SUFFIX.sub("", key) in APP_STEMS


def read_names(paths: list[Path]) -> NameMap:
    """Read plain name lists, with one optional # comment per line."""
    names: NameMap = {}
    for path in paths:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name = normalize_exe(line.partition("#")[0])
            if name:
                names.setdefault(name, set()).add(f"extra:{path.name}")
    return names


def filtered_names(names: NameMap, *, deny: set[str] | None = None,
                   keep_generic: bool = False, keep_apps: bool = False) -> Iterator[tuple[str, set[str]]]:
    for raw in sorted(names):
        name = normalize_exe(raw)
        if not name or (deny and name.lower() in deny):
            continue
        if not keep_generic and is_junk(name):
            continue
        if not keep_apps and is_non_game(name):
            continue
        yield name, names[raw]
