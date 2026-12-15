#!/usr/bin/env python3
"""Scans that must all come back empty before an export is committed.

Every finding is ``"<path>:<line> <rule>"`` (or a one-line reason for a
whole-tree check). The matched value is never reported: a scan that found a
secret must not be the thing that prints it.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from ._config import MirrorConfig
from ._tree import denied

#: RFC 1918 and RFC 6598 (carrier-grade NAT, used by tailnets) IPv4 ranges.
PRIVATE_IPV4 = re.compile(
    r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])"
    r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}(?![\d.])"
)
#: An e-mail address with a 2-6 letter TLD (so ``fn@pkg.session`` in code is not one).
EMAIL = re.compile(
    r"\b[A-Za-z0-9._%+-]+@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,6})\b(?![.\w-])"
)
#: SSH remote users (``git@github.com:owner/repo``) are not e-mail addresses.
SSH_REMOTE_USER = re.compile(r"^git@")
#: Domains that are always fine to publish (RFC 2606 placeholders, git noreply).
DEFAULT_EMAIL_ALLOW = (
    "example.com",
    "example.org",
    "example.net",
    "users.noreply.github.com",
)
SKIP_SUFFIXES = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
    ".sqlite",
    ".db",
    ".pickle",
    ".pkl",
    ".zip",
    ".gz",
    ".sif",
}


def _files(out: Path):
    for f in sorted(out.rglob("*")):
        if f.is_file() and not f.is_symlink():
            yield f, f.relative_to(out).as_posix()


def scan_paths(cfg: MirrorConfig, out: Path) -> list:
    denylist = cfg.path_denylist()
    overlays = set(cfg.overlay)
    return [
        f"{rel} denied-path"
        for f in sorted(out.rglob("*"))
        if f.is_symlink() or f.is_file()
        for rel in [f.relative_to(out).as_posix()]
        if rel not in overlays and denied(cfg, rel, denylist)
    ]


def scan_license(cfg: MirrorConfig, out: Path) -> list:
    if not cfg.license:
        return []
    if any(
        (out / n).is_file() for n in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING")
    ):
        return []
    return ["LICENSE missing from the export (.scitex/git/publish.yaml declares a license)"]


def scan_secrets(cfg: MirrorConfig, out: Path) -> list:
    tool = cfg.scan.secrets
    if tool == "auto":
        tool = (
            "gitleaks"
            if shutil.which("gitleaks")
            else "detect-secrets"
            if shutil.which("detect-secrets")
            else None
        )
    if tool is None or not shutil.which(tool):
        return [
            f"secret scanner unavailable ({cfg.scan.secrets}); install gitleaks or detect-secrets"
        ]
    if tool == "gitleaks":
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "report.json"
            cmd = [
                "gitleaks",
                "dir",
                "--no-banner",
                "--redact",
                "--report-format",
                "json",
                "--report-path",
                str(report),
            ]
            if cfg.scan.gitleaks_config:
                cmd += ["--config", str(cfg.root / cfg.scan.gitleaks_config)]
            proc = subprocess.run([*cmd, str(out)], capture_output=True, text=True)
            if proc.returncode not in (0, 1) or not report.exists():
                return [f"gitleaks failed to run (exit {proc.returncode})"]
            hits = json.loads(
                report.read_text() or "[]"
            )  # stx-allow: STX-IO006, STX-IO017 (scanner report)
        return [
            f"{Path(h['File']).resolve().relative_to(out.resolve())}:{h['StartLine']} gitleaks:{h['RuleID']}"
            for h in hits
        ]
    proc = subprocess.run(
        ["detect-secrets", "scan", "--all-files", "."],
        cwd=out,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return [f"detect-secrets failed to run (exit {proc.returncode})"]
    results = json.loads(proc.stdout).get(
        "results", {}
    )  # stx-allow: STX-IO006 (scanner output)
    return [
        f"{path}:{h['line_number']} detect-secrets:{h['type']}"
        for path, hs in results.items()
        for h in hs
    ]


def _allowed(cfg: MirrorConfig, text: str) -> bool:
    return any(rx.search(text) for rx in cfg.scan.allow)


def scan_internal(cfg: MirrorConfig, out: Path) -> list:
    """Private IPs, declared internal names, and e-mail addresses outside the allowlist."""
    patterns = [("private-ip", PRIVATE_IPV4)] + [
        ("internal", rx) for rx in cfg.scan.internal_patterns
    ]
    email_allow = DEFAULT_EMAIL_ALLOW + cfg.scan.email_allow_domains
    findings = []
    for f, rel in _files(out):
        if f.suffix.lower() in SKIP_SUFFIXES:
            continue
        try:
            text = f.read_text()  # stx-allow: STX-IO017 (scanning the export tree)
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for name, rx in patterns:
                if any(not _allowed(cfg, m.group(0)) for m in rx.finditer(line)):
                    findings.append(f"{rel}:{n} {name}")
            for m in EMAIL.finditer(line):
                domain = m.group(1).lower()
                if SSH_REMOTE_USER.match(m.group(0)) or _allowed(cfg, m.group(0)) or any(
                    domain == d or domain.endswith("." + d) for d in email_allow
                ):
                    continue
                findings.append(f"{rel}:{n} email")
    return findings


def scan_leak_check(cfg: MirrorConfig, out: Path) -> list:
    if not cfg.scan.leak_check:
        return []
    # Run in a disposable copy: a leak check may write into its working tree
    # (staged files, bytecode caches), and the export must stay exactly the
    # scanned selection.
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "export"
        shutil.copytree(out, work, symlinks=True)  # stx-allow: STX-IO018 (scratch copy)
        proc = subprocess.run(
            cfg.scan.leak_check, shell=True, cwd=work, capture_output=True, text=True
        )
    if proc.returncode == 0:
        return []
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-5:]
    return [
        f"leak check '{cfg.scan.leak_check}' failed (exit {proc.returncode}): "
        + " | ".join(tail)
    ]


def scan_all(cfg: MirrorConfig, out: Path, *, leak_check: bool = True) -> list:
    findings = (
        scan_paths(cfg, out)
        + scan_license(cfg, out)
        + scan_secrets(cfg, out)
        + scan_internal(cfg, out)
    )
    if leak_check:
        findings += scan_leak_check(cfg, out)
    return findings
