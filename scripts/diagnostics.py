"""
Downloads the NVIDIA and Xbox game databases directly from their servers,
so the ruleset can be built without NVIDIA App / Game Bar (e.g. in GitHub Actions).

NVIDIA  fingerprint.db
    https://wpc-download.gfe.nvidia.com/static/<hash>/fingerprint.db
    The <hash> changes with every new database. The current link (and its sha256) comes
    from the public manifest https://ops-gx.nvidia.com/v3/applications/ontology/ontology.json
    (the same request NVIDIA App makes). The last used link is kept in
    sources/nvidia_url.txt as a fallback.

Xbox    KnownGameList
    https://dlassets-ssl.xboxlive.com/public/content/kgl/Version/<rev>/kgl.<rev>.compressed
    <rev> grows (not every number exists). The latest one is found by probing numbers
    after the last known revision (sources/xbox_rev.txt). The file is packed with the
    Windows Compression API (XPRESS = MS-XCA Plain LZ77) and contains JSON. It is
    unpacked in pure Python (works on Linux); on Windows cabinet.dll is the fallback.
    Check the pure-Python unpacker against Windows:  python -m scripts.diagnostics --selftest

Usable on its own for a quick check:
    python -m scripts.diagnostics            # prints what it finds, downloads nothing big twice
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from games_ruleset.remote import (
    KGL_DEFAULT_REV, KGL_URL, NVIDIA_DEFAULT_URL, _is_json, http_get, kgl_latest,
    kgl_parse, ms_decompress, ms_decompress_py, ms_decompress_win, nvidia_current,
    nvidia_download, nvidia_parse, nvidia_url_from_local,
)
from games_ruleset.storage import log


def kgl_sample(raw: bytes, n: int = 2) -> str:
    """First entries of the JSON, for checking the schema."""
    doc = json.loads(raw.decode("utf-8-sig"))
    entries = doc.get("entries") if isinstance(doc, dict) else None
    if isinstance(entries, list):
        return json.dumps({"version": doc.get("version"), "entries[:n]": entries[:n]},
                          ensure_ascii=False, indent=1)[:3000]
    return json.dumps(doc, ensure_ascii=False)[:3000]


def selftest(path: str | None) -> int:
    """Windows: compares the pure-Python unpacker with cabinet.dll on a real KGL file."""
    import hashlib
    import time
    if path:
        data = Path(path).read_bytes()
    else:
        rev = kgl_latest(KGL_DEFAULT_REV)
        data = http_get(KGL_URL.format(rev=rev))
        Path(f"kgl.{rev}.compressed").write_bytes(data)
    log(f"input: {len(data)} B, header {data[:24].hex(' ')}")
    t = time.time()
    try:
        py = ms_decompress_py(data, validate=_is_json)
        log(f"python: {len(py)} B sha256={hashlib.sha256(py).hexdigest()[:16]} ({time.time() - t:.1f}s)")
    except Exception as e:  # noqa: BLE001
        py = None
        log(f"python: FAILED {e}")
    if os.name == "nt":
        win = ms_decompress_win(data)
        log(f"windows: {len(win)} B sha256={hashlib.sha256(win).hexdigest()[:16]}")
        log("RESULT: " + ("OK, identical" if py == win else "MISMATCH, please send the .compressed file"))
        return 0 if py == win else 1
    log("RESULT: " + ("OK (valid JSON)" if py else "FAILED"))
    return 0 if py else 1


def find_nvidia_endpoint() -> int:
    """Windows: searches NVIDIA App files for the request that returns DAO metadata
    (the source of the static/<hash>/ link). Read-only; prints candidate strings."""
    roots = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "NVIDIA Corporation" / "NVIDIA app",
             Path(os.environ.get("LOCALAPPDATA", "")) / "NVIDIA Corporation" / "NVIDIA app"]
    pat = re.compile(r"wpc|\bdao\b|/dao|ontology|fingerprint|metadata", re.I)
    ascii_re = re.compile(rb"[\x20-\x7e]{6,400}")
    u16_re = re.compile(rb"(?:[\x20-\x7e]\x00){6,400}")
    seen: dict[str, str] = {}
    exts = {".dll", ".exe", ".js", ".json", ".html", ".cfg", ".xml", ".txt", ".ini"}
    for root in roots:
        if not root.is_dir():
            continue
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in exts or "CefCache" in p.parts:
                continue
            try:
                if p.stat().st_size > 80 * 1024 * 1024:
                    continue
                data = p.read_bytes()
            except OSError:
                continue
            for rx, enc in ((ascii_re, "ascii"), (u16_re, "utf-16-le")):
                for m in rx.finditer(data):
                    t = m.group().decode(enc, "ignore").strip()
                    if pat.search(t) and ("/" in t or "http" in t or "%s" in t or "{" in t):
                        seen.setdefault(t[:300], p.name)
    lines = [f"{v}: {k}" for k, v in sorted(seen.items(), key=lambda kv: (kv[1], kv[0]))]
    Path("nvidia_endpoint.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"{len(lines)} candidate strings saved to nvidia_endpoint.txt")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.diagnostics",
                                 description="Check the NVIDIA and Xbox game databases")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--find-nvidia-endpoint", action="store_true", help="inspect NVIDIA App files on Windows")
    mode.add_argument("--selftest", nargs="?", const="", metavar="FILE",
                      help="test Xbox decompression with a local file or a fresh download")
    mode.add_argument("--write-nvidia-url", type=Path, metavar="FILE", help="save the local NVIDIA database URL")
    args = ap.parse_args()
    if args.find_nvidia_endpoint:
        return find_nvidia_endpoint()
    if args.selftest is not None:
        return selftest(args.selftest)
    if args.write_nvidia_url:
        url = nvidia_url_from_local()
        if not url:
            log("NVIDIA App DAO metadata not found; link not updated")
            return 1
        dst = args.write_nvidia_url
        old = dst.read_text(encoding="utf-8").strip() if dst.exists() else ""
        if old != url:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(url + "\n", encoding="utf-8", newline="\n")
            log(f"NVIDIA link updated: {old or '(none)'} -> {url}")
        else:
            log("NVIDIA link unchanged")
        return 0
    sha = None
    try:
        cur = nvidia_current()
        url, sha = cur["url"], cur.get("sha256")
        log(f"NVIDIA manifest: version {cur.get('version')}")
    except Exception as e:  # noqa: BLE001
        log(f"NVIDIA manifest failed ({e}), using fallback link")
        url = nvidia_url_from_local() or NVIDIA_DEFAULT_URL
    log(f"NVIDIA url: {url}")
    try:
        part, mode = nvidia_parse(nvidia_download(url, sha))
        log(f"NVIDIA: {len(part)} exe names ({mode})")
    except Exception as e:  # noqa: BLE001
        log(f"NVIDIA failed: {e}")
    rev = kgl_latest(KGL_DEFAULT_REV)
    log(f"Xbox latest revision: {rev}")
    if rev:
        try:
            raw = ms_decompress(http_get(KGL_URL.format(rev=rev)))
            Path(f"kgl.{rev}.json").write_bytes(raw)
            log(f"Xbox: {len(raw)} bytes JSON saved to kgl.{rev}.json")
            log(kgl_sample(raw))
            log(f"Xbox: {len(kgl_parse(raw))} exe names")
        except Exception as e:  # noqa: BLE001
            log(f"Xbox failed: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
