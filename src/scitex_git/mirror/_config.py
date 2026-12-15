#!/usr/bin/env python3
"""``.scitex/git/publish.yaml`` — the declarative public/private split of a project.

GitHub visibility is per repository, not per branch, so a project that keeps
some material private publishes a separate public repository exported one way
from its private one. This file declares that export::

    public_repo: owner/name-public       # target (informational; the clone is given)
    push_via: direct                     # or pr: land each export through a merged PR
    ref: origin/develop                  # private commit exported by default
    tags: ["paper-v*", "abstract-*"]     # private tags carried over to the public commit
    include: []                          # path regexes; empty means every tracked file
    exclude: ["^docs/internal/"]         # path regexes never exported
    exclude_from: [config/heldout_paths.txt]   # files with one path regex per line
    overlay: {README.md: docs/public_README.md}  # export path <- file at ref
    redact:                              # applied to every exported text file
      - {pattern: '(?i)\\bdb-host-01\\b', replace: db-host}
    license: {code: AGPL-3.0, text: CC-BY-4.0}   # LICENSE must exist in the export
    scan:
      secrets: auto                      # gitleaks, else detect-secrets; neither => refuse
      gitleaks_config: config/gitleaks.toml
      internal_patterns: ['\\bdb-host-\\d+\\b']  # regexes that must not appear
      allow: ['10\\.0\\.2\\.15']         # matched text that is fine to publish
      email_allow_domains: [example.com]
      leak_check: make check-leaks       # optional command, run in the export tree

All regexes are Python ``re`` syntax. Paths are matched with ``re.search``
against repository-relative POSIX paths.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

CONFIG_RELPATH = Path(".scitex") / "git" / "publish.yaml"


class MirrorConfigError(ValueError):
    """The mirror configuration is missing or malformed."""


@dataclass(frozen=True)
class Redaction:
    pattern: re.Pattern
    replace: str


@dataclass(frozen=True)
class ScanConfig:
    secrets: str = "auto"
    gitleaks_config: str | None = None
    internal_patterns: tuple = ()
    allow: tuple = ()
    email_allow_domains: tuple = ()
    leak_check: str | None = None


@dataclass(frozen=True)
class MirrorConfig:
    root: Path
    public_repo: str | None = None
    push_via: str = "direct"
    ref: str = "HEAD"
    tags: tuple = ()
    include: tuple = ()
    exclude: tuple = ()
    exclude_from: tuple = ()
    overlay: dict = field(default_factory=dict)
    redact: tuple = ()
    license: dict = field(default_factory=dict)
    scan: ScanConfig = field(default_factory=ScanConfig)

    def path_denylist(self) -> list:
        """Every exclude regex, including those read from ``exclude_from`` files."""
        pats = list(self.exclude)
        for rel in self.exclude_from:
            f = self.root / rel
            if not f.is_file():
                raise MirrorConfigError(f"exclude_from file not found: {rel}")
            for (
                line
            ) in f.read_text().splitlines():  # stx-allow: STX-IO017 (config file)
                s = line.strip()
                if s and not s.startswith("#"):
                    pats.append(_compile(s, f"exclude_from {rel}"))
        return pats


def _compile(pattern: str, where: str) -> re.Pattern:
    try:
        return re.compile(pattern)
    except re.error as e:
        raise MirrorConfigError(f"bad regex in {where}: {pattern!r} ({e})") from e


def _strs(data: dict, key: str) -> tuple:
    value = data.get(key) or []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise MirrorConfigError(f"'{key}' must be a list of strings")
    return tuple(value)


def _push_via(value) -> str:
    if value not in ("direct", "pr"):
        raise MirrorConfigError("push_via must be 'direct' or 'pr'")
    return value


def load_config(root: Path, path: Path | None = None) -> MirrorConfig:
    """Read and validate ``<root>/.scitex/git/publish.yaml`` (or ``path``)."""
    root = Path(root).resolve()
    cfg_path = Path(path) if path else root / CONFIG_RELPATH
    if not cfg_path.is_file():
        raise MirrorConfigError(f"no publish config at {cfg_path}")
    data = (
        yaml.safe_load(cfg_path.read_text()) or {}
    )  # stx-allow: STX-IO017 (config file)
    if not isinstance(data, dict):
        raise MirrorConfigError("publish config must be a mapping")
    unknown = set(data) - {
        "public_repo",
        "push_via",
        "ref",
        "tags",
        "include",
        "exclude",
        "exclude_from",
        "overlay",
        "redact",
        "license",
        "scan",
    }
    if unknown:
        raise MirrorConfigError(f"unknown keys: {sorted(unknown)}")

    redact = []
    for i, r in enumerate(data.get("redact") or []):
        if not isinstance(r, dict) or set(r) != {"pattern", "replace"}:
            raise MirrorConfigError(
                f"redact[{i}] needs exactly 'pattern' and 'replace'"
            )
        redact.append(
            Redaction(_compile(r["pattern"], f"redact[{i}]"), str(r["replace"]))
        )

    overlay = data.get("overlay") or {}
    if not isinstance(overlay, dict):
        raise MirrorConfigError("'overlay' must map export paths to source paths")

    s = data.get("scan") or {}
    unknown = set(s) - {
        "secrets",
        "gitleaks_config",
        "internal_patterns",
        "allow",
        "email_allow_domains",
        "leak_check",
    }
    if unknown:
        raise MirrorConfigError(f"unknown scan keys: {sorted(unknown)}")
    secrets = s.get("secrets", "auto")
    if secrets not in ("auto", "gitleaks", "detect-secrets"):
        raise MirrorConfigError(
            "scan.secrets must be auto, gitleaks or detect-secrets"
        )
    scan = ScanConfig(
        secrets=secrets,
        gitleaks_config=s.get("gitleaks_config"),
        internal_patterns=tuple(
            _compile(p, "scan.internal_patterns") for p in _strs(s, "internal_patterns")
        ),
        allow=tuple(_compile(p, "scan.allow") for p in _strs(s, "allow")),
        email_allow_domains=tuple(d.lower() for d in _strs(s, "email_allow_domains")),
        leak_check=s.get("leak_check"),
    )
    return MirrorConfig(
        root=root,
        public_repo=data.get("public_repo"),
        push_via=_push_via(data.get("push_via", "direct")),
        ref=data.get("ref", "HEAD"),
        tags=_strs(data, "tags"),
        include=tuple(_compile(p, "include") for p in _strs(data, "include")),
        exclude=tuple(_compile(p, "exclude") for p in _strs(data, "exclude")),
        exclude_from=_strs(data, "exclude_from"),
        overlay={str(k): str(v) for k, v in overlay.items()},
        redact=tuple(redact),
        license=dict(data.get("license") or {}),
        scan=scan,
    )
