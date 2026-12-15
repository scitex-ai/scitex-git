#!/usr/bin/env python3
"""One-way export of a private repository to its public mirror.

GitHub visibility is per repository, not per branch. A project that must keep
some material private (held-out data, internal infrastructure notes, licensed
third-party files) keeps its repository private and publishes a separate
public repository with its own history. ``export`` builds that public tree
from the private repository's tracked files, scans it, and only on a clean
scan records it as one new commit in a clone of the public repository::

    from scitex_git.mirror import export, load_config
    result = export(load_config(project_root), out=Path("/tmp/tree"),
                    public_clone=Path("/tmp/public"), push=True)

The configuration lives in ``.scitex/git/publish.yaml`` (see ``_config``).
"""

from __future__ import annotations

import fnmatch
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ._config import CONFIG_RELPATH, MirrorConfig, MirrorConfigError, load_config
from ._scan import scan_all
from ._tree import build, git, select

__all__ = [
    "CONFIG_RELPATH",
    "ExportResult",
    "MirrorConfig",
    "MirrorConfigError",
    "check_tracked",
    "commit_export",
    "export",
    "load_config",
]


@dataclass
class ExportResult:
    private_sha: str
    private_tags: list
    exported: int
    denied: int
    redacted_files: list
    findings: list = field(default_factory=list)
    public_sha: str | None = None
    public_tags: list = field(default_factory=list)
    pushed: bool = False

    @property
    def ok(self) -> bool:
        return not self.findings


def check_tracked(cfg: MirrorConfig, ref: str = "HEAD") -> list:
    """Tracked paths at ``ref`` that the publish config denies.

    Not an error by itself (the export drops them), but a denied path that
    becomes tracked is usually an accident; a pre-push hook can run this.
    """
    sha = git(cfg.root, "rev-parse", ref).strip()
    return [p for p in select(cfg, sha)[1] if p != CONFIG_RELPATH.as_posix()]


def _commit(
    cfg: MirrorConfig,
    result: ExportResult,
    out: Path,
    clone: Path,
    tags: list,
    push: bool,
) -> None:
    import shutil

    for child in clone.iterdir():
        if child.name == ".git":
            continue
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
    shutil.copytree(
        out, clone, symlinks=True, dirs_exist_ok=True
    )  # stx-allow: STX-IO018 (export tree)
    message = (
        f"Export {cfg.ref} at {result.private_sha[:12]}\n\n"
        f"Private commit: {result.private_sha}\n"
        f"Private tags: {', '.join(result.private_tags) or 'none'}\n"
        f"Exported files: {result.exported}; denied: {result.denied}\n"
        f"Redacted (content differs from the private commit): {', '.join(result.redacted_files) or 'none'}\n"
        "One-way export by `scitex-git mirror export`."
    )
    # --force: the export set is exactly what must be committed, including
    # files the private side tracks despite an ignore rule (git add -f).
    git(clone, "add", "-A", "--force")
    if not git(clone, "status", "--porcelain").strip():
        result.findings.append(
            "export is identical to the public HEAD; nothing to commit"
        )
        return
    git(clone, "commit", "-q", "-m", message)
    result.public_sha = git(clone, "rev-parse", "HEAD").strip()
    if push and cfg.push_via == "pr":
        result.public_sha = _land_via_pr(clone, result, message)
    for tag in tags:
        git(clone, "tag", "-a", tag, result.public_sha, "-m", message)
        result.public_tags.append(tag)
    if push:
        if cfg.push_via == "direct":
            branch = git(clone, "rev-parse", "--abbrev-ref", "HEAD").strip()
            git(clone, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        for tag in tags:
            git(clone, "push", "-q", "origin", f"refs/tags/{tag}")
        result.pushed = True


def _land_via_pr(clone: Path, result: ExportResult, message: str) -> str:
    """Land the export commit through a pull request on the public repository.

    For hosts or organisations that forbid pushing to the default branch: the
    commit goes to ``export/<private-sha12>``, a PR is opened and merged by
    GitHub with a rebase (history stays linear), the branch is deleted, and
    the merged commit is checked to carry exactly the exported tree. Needs
    the ``gh`` CLI, authenticated for the public repository.
    """
    import shutil
    import subprocess

    if shutil.which("gh") is None:
        raise RuntimeError("push_via: pr needs the GitHub CLI (gh) on PATH")
    base = git(clone, "rev-parse", "--abbrev-ref", "HEAD").strip()
    branch = f"export/{result.private_sha[:12]}"
    tree = git(clone, "rev-parse", "HEAD^{tree}").strip()
    git(clone, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")

    def gh(*args: str) -> str:
        proc = subprocess.run(["gh", *args], cwd=clone, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"gh {' '.join(args[:2])} failed: {proc.stderr.strip()}")
        return proc.stdout.strip()

    title, _, body = message.partition("\n\n")
    url = gh("pr", "create", "--base", base, "--head", branch, "--title", title, "--body", body)
    gh("pr", "merge", url, "--rebase", "--delete-branch")
    git(clone, "fetch", "-q", "origin", base)
    merged = git(clone, "rev-parse", f"origin/{base}").strip()
    if git(clone, "rev-parse", f"{merged}^{{tree}}").strip() != tree:
        raise RuntimeError(f"merged commit {merged[:12]} does not carry the exported tree")
    git(clone, "reset", "-q", "--hard", merged)
    return merged


def export(
    cfg: MirrorConfig,
    *,
    out: Path,
    ref: str | None = None,
    public_clone: Path | None = None,
    tags: tuple = (),
    push: bool = False,
    leak_check: bool = True,
) -> ExportResult:
    """Build, scan and (on a clean scan, given a clone) commit one export."""
    sha = git(cfg.root, "rev-parse", ref or cfg.ref).strip()
    private_tags = git(cfg.root, "tag", "--points-at", sha).split()
    kept, dropped = select(cfg, sha)
    redacted = build(cfg, sha, kept, Path(out))
    result = ExportResult(sha, private_tags, len(kept), len(dropped), redacted)
    result.findings = scan_all(cfg, Path(out), leak_check=leak_check)
    if result.findings or public_clone is None:
        return result
    return commit_export(cfg, result, Path(out), Path(public_clone), tags=tags, push=push)


def commit_export(
    cfg: MirrorConfig,
    result: ExportResult,
    out: Path,
    public_clone: Path,
    *,
    tags: tuple = (),
    push: bool = False,
) -> ExportResult:
    """Record a clean export as one commit (plus tags) in ``public_clone``.

    Refuses (adds a finding, commits nothing) if the export has findings or a
    wanted tag already exists in the clone: tags are never moved.
    """
    if result.findings:
        return result
    carried = [t for t in result.private_tags if any(fnmatch.fnmatch(t, p) for p in cfg.tags)]
    wanted = list(dict.fromkeys([*carried, *tags]))
    existing = set(git(Path(public_clone), "tag", "-l").split())
    clash = [t for t in wanted if t in existing]
    if clash:
        result.findings.append(f"public clone already has tag(s) {clash}; tags are never moved")
        return result
    _commit(cfg, result, Path(out), Path(public_clone), wanted, push)
    return result
