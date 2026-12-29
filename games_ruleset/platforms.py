"""Canonical platform names shared by Discord, Steam and the command line."""

import argparse

PLATFORMS = ("windows", "linux", "macos")
ALIASES = {
    **{name: name for name in PLATFORMS},
    "win32": "windows", "win": "windows", "win64": "windows",
    "darwin": "macos", "mac": "macos", "osx": "macos", "macosx": "macos",
}


def platform_name(value: str) -> str | None:
    return ALIASES.get(value.strip().lower())


def parse_platforms(value: str) -> tuple[str, ...]:
    if value.strip().lower() == "all":
        return PLATFORMS
    names = {platform_name(part) for part in value.split(",")}
    if None in names:
        raise argparse.ArgumentTypeError("expected windows, linux, macos or all")
    return tuple(name for name in PLATFORMS if name in names)


def add_platform_argument(parser: argparse.ArgumentParser, default: str = "all") -> None:
    parser.add_argument("--os", "--platforms", type=parse_platforms, default=default,
                        help="windows, linux, macos, comma-separated, or all (default: %(default)s)")
