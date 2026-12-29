"""Shared Mihomo process rules and classical YAML/text serialization."""

import datetime as dt
import re
from dataclasses import dataclass

# Unreal Engine shipping builds: <Name>-Win64-Shipping.exe, 32-bit and Game Pass (GDK) variants.
UE_SHIPPING_RE = r"(?i)-win(?:64|32|gdk)-shipping\.exe$"
UE_SHIPPING_RULE = f"PROCESS-NAME-REGEX,{UE_SHIPPING_RE}"

# Anti-cheat services and launchers (process names on Windows).
# Some names are from memory, not a database: check them in Task Manager.
ANTICHEAT_NAMES = [
    # Easy Anti-Cheat
    "start_protected_game.exe", "EasyAntiCheat.exe", "EasyAntiCheat_EOS.exe", "BattleBitEAC.exe",
    # BattlEye
    "BEService.exe", "BEService_x64.exe", "TslGame_BE.exe",
    "EscapeFromTarkov_BE.exe", "EscapeFromTarkovArena_BE.exe",
    # PUBG
    "TslGame_ZK.exe",
    # Riot Vanguard
    "vgc.exe", "vgm.exe", "vgtray.exe",
    # FACEIT
    "faceitservice.exe", "faceitclient.exe",
    # Anti-Cheat Expert
    "SGuard64.exe", "SGuardSvc64.exe", "SGuardUpdate64.exe", "ACE-Service64.exe",
    # EA Javelin
    "EAAntiCheat.GameService.exe", "EAAntiCheat.GameServiceLauncher.exe",
    # nProtect GameGuard / XIGNCODE3
    "GameMon.des", "GameMon64.des", "xcoronahost.xem",
]

STEAM_PATH_RULE = r"PROCESS-PATH-REGEX,(?i)[\\/]steamapps[\\/]common[\\/]"
WINDOWS_PATH_RULES = [
    r"PROCESS-PATH-REGEX,(?i)[\\/]Epic Games[\\/]",
    r"PROCESS-PATH-REGEX,(?i)[\\/]Riot Games[\\/]",
]


def rx_escape(s: str) -> str:
    """Escape regex metacharacters without changing spaces or punctuation."""
    return re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", s)


def make_rule(exe: str, case_insensitive: bool) -> str:
    if case_insensitive:
        return f"PROCESS-NAME-REGEX,(?i)^{rx_escape(exe)}$"
    return f"PROCESS-NAME,{exe}"


def yaml_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


@dataclass(slots=True)
class Entry:
    name: str
    games: set[str] | None = None
    tags: str = ""

    def comment(self) -> str:
        tag = f"[{self.tags}] " if self.tags else ""
        games = sorted(self.games or ())
        more = f" (+{len(games) - 3})" if len(games) > 3 else ""
        return (tag + ", ".join(games[:3]) + more).strip()


class Catalog:
    """One spelling per process, retaining provenance for optional YAML comments."""

    def __init__(self, *, comments: bool = False) -> None:
        self.comments = comments
        self.sources: list[str] = []
        self.entries: dict[str, Entry] = {}
        self.extra_rules: dict[str, str] = {}

    def add(self, name: str, games: set[str], tag: str = "") -> str:
        """Return the chosen spelling so all platform files agree with the union."""
        key = name.lower()
        if key not in self.entries:
            self.entries[key] = Entry(name)
        entry = self.entries[key]
        if self.comments:
            if tag and tag not in entry.tags:
                entry.tags += tag
            if entry.games is None:
                entry.games = set()
            entry.games.update(games - {"Xbox KnownGameList", "NVIDIA fingerprint"})
        return entry.name

    def rules(self, platforms: tuple[str, ...], *, collapse_ue: bool = False,
              anticheat: bool = False, path_rules: bool = False,
              case_insensitive: bool = False,
              deny: set[str] | None = None) -> dict[str, str]:
        rules: dict[str, str] = {}
        windows = "windows" in platforms
        if path_rules:
            rules[STEAM_PATH_RULE] = "Steam library folder"
            if windows:
                for rule in WINDOWS_PATH_RULES:
                    rules[rule] = "game library folder"
        shipping = windows and collapse_ue
        if shipping:
            rules[UE_SHIPPING_RULE] = "Unreal Engine shipping builds"
        skip = set()
        if windows and anticheat:
            for name in ANTICHEAT_NAMES:
                key = name.lower()
                if not deny or key not in deny:
                    rules[make_rule(name, case_insensitive)] = "anti-cheat"
                skip.add(key)
        rules.update(self.extra_rules)
        bundles = []
        for key, entry in sorted(self.entries.items()):
            if key in skip or (shipping and re.search(UE_SHIPPING_RE, key)):
                continue
            if key.endswith(".app") and "macos" in platforms:
                bundles.append(entry)
                continue
            rule = make_rule(entry.name, case_insensitive)
            rules.setdefault(rule, entry.comment() if self.comments else "")

        # A .app is a directory. The binary in Contents/MacOS may have a different
        # name. Group literal bundle names to avoid thousands of separate regexes.
        for start in range(0, len(bundles), 64):
            group = bundles[start:start + 64]
            names = "|".join(rx_escape(e.name[:-4]) for e in group)
            rule = rf"PROCESS-PATH-REGEX,(?i)^/(?:.*/)?(?:{names})\.app/Contents/MacOS/[^/]+$"
            rules[rule] = " / ".join(e.comment() for e in group) if self.comments else ""
        return rules


def render(rules: dict[str, str], sources: list[str], platforms: tuple[str, ...],
           fmt: str, *, comments: bool = False, timestamp: bool = True) -> str:
    lines = ["# Mihomo rule-provider (behavior: classical)",
             "# Platforms: " + ", ".join(platforms)]
    lines.extend(f"# Source: {source}" for source in sources)
    if timestamp:
        lines.append(f"# Generated: {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M UTC}")
    lines.append(f"# Rules: {len(rules)}")
    if fmt == "yaml":
        lines.append("payload:")
        for rule, comment in rules.items():
            if comments and comment:
                lines.append("  # " + " ".join(comment.splitlines()))
            lines.append(f"  - {yaml_quote(rule)}")
    else:
        lines.extend(rules)
    return "\n".join(lines) + "\n"
