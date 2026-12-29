"""Common UTF-8 output and per-source snapshots."""

import re
import sys
from pathlib import Path

from .names import NameMap


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def write_text(path: Path, text: str, *, ignore_timestamp: bool = False) -> bool:
    """Compare final content so changes to options and local files count too."""
    data = text.encode("utf-8")
    if path.exists():
        old = path.read_bytes()
        if ignore_timestamp:
            pattern = rb"(?m)^# Generated: .*\n"
            if re.sub(pattern, b"", old) == re.sub(pattern, b"", data):
                return False
        elif old == data:
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return True


def snapshot_text(names: NameMap) -> str:
    rows = []
    for name in sorted(names, key=lambda n: (n.lower(), n)):
        titles = {" ".join(g.splitlines()).replace("\t", " ").replace("|", "/") for g in names[name]}
        games = "|".join(sorted(titles))
        rows.append(f"{name}\t{games}" if games else name)
    return "\n".join(rows) + "\n"


def snapshot_load(path: Path) -> NameMap:
    names: NameMap = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            name, _, games = line.partition("\t")
            names[name] = set(filter(None, games.split("|")))
    return names


def snapshot_value(directory: Path | None, filename: str) -> str | None:
    if directory and (directory / filename).is_file():
        return (directory / filename).read_text(encoding="utf-8").strip() or None
    return None
