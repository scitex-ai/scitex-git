#!/usr/bin/env python3
"""Build the public tree from the private repository's tracked files."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from ._config import CONFIG_RELPATH, MirrorConfig


def git(root: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed in {root}: {proc.stderr.strip()}")
    return proc.stdout


def tracked_entries(root: Path, sha: str) -> list:
    """``(mode, blob, path)`` for every file tracked at ``sha``."""
    out = git(root, "ls-tree", "-r", "-z", "--full-tree", sha)
    entries = []
    for rec in out.split("\0"):
        if not rec:
            continue
        meta, path = rec.split("\t", 1)
        mode, kind, blob = meta.split()
        if kind == "blob":  # submodule gitlinks ("commit") are never exported
            entries.append((mode, blob, path))
    return entries


def denied(cfg: MirrorConfig, path: str, denylist: list) -> bool:
    # The publish config describes the private side (the names it redacts,
    # the paths it denies), so it is never exported.
    if path == CONFIG_RELPATH.as_posix():
        return True
    if cfg.include and not any(rx.search(path) for rx in cfg.include):
        return True
    return any(rx.search(path) for rx in denylist)


def select(cfg: MirrorConfig, sha: str) -> tuple:
    """Split the tracked entries at ``sha`` into (exported, denied paths)."""
    denylist = cfg.path_denylist()
    kept, dropped = [], []
    for entry in tracked_entries(cfg.root, sha):
        (dropped if denied(cfg, entry[2], denylist) else kept).append(entry)
    return kept, sorted(e[2] for e in dropped)


def _blobs(root: Path, blobs: list) -> dict:
    """Contents of ``blobs`` via one ``git cat-file --batch``."""
    proc = subprocess.run(
        ["git", "-C", str(root), "cat-file", "--batch"],
        input=("\n".join(blobs) + "\n").encode(),
        capture_output=True,
        check=True,
    )
    data, pos, out = proc.stdout, 0, {}
    for blob in blobs:
        header_end = data.index(b"\n", pos)
        _sha, _kind, size = data[pos:header_end].split()
        start = header_end + 1
        out[blob] = data[start : start + int(size)]
        pos = start + int(size) + 1
    return out


def redact_bytes(cfg: MirrorConfig, raw: bytes) -> bytes:
    if not cfg.redact or b"\0" in raw[:8192]:
        return raw
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw
    for r in cfg.redact:
        text = r.pattern.sub(r.replace, text)
    return text.encode("utf-8")


def build(cfg: MirrorConfig, sha: str, entries: list, out: Path) -> list:
    """Write ``entries`` (redacted) and the overlays into the new directory ``out``.

    Returns the paths whose content redaction changed.
    """
    out.mkdir(parents=True, exist_ok=False)
    contents = _blobs(cfg.root, sorted({b for _m, b, _p in entries}))
    changed = []
    for mode, blob, path in entries:
        dest = out / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        raw = contents[blob]
        if mode == "120000":
            os.symlink(raw.decode(), dest)
            continue
        new = redact_bytes(cfg, raw)
        if new != raw:
            changed.append(path)
        dest.write_bytes(new)  # stx-allow: STX-IO016 (export tree, not research data)
        if mode == "100755":
            dest.chmod(0o755)
    for target, source in cfg.overlay.items():
        raw = subprocess.run(
            ["git", "-C", str(cfg.root), "show", f"{sha}:{source}"],
            capture_output=True,
            check=True,
        ).stdout
        dest = out / target
        if dest.is_symlink():
            dest.unlink()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(redact_bytes(cfg, raw))  # stx-allow: STX-IO016 (export tree)
    return changed
