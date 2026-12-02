#!/usr/bin/env python3
"""``scitex-git`` command line.

- ``scitex-git mirror export``        — build the public tree, scan it, commit it (on a clean scan)
- ``scitex-git mirror check-tracked`` — list tracked paths the publish config denies

The engine is :mod:`scitex_git.mirror`; the config is ``.scitex/git/publish.yaml``.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

import click


def _load(project: str, config: str | None):
    from .mirror import MirrorConfigError, load_config

    try:
        return load_config(Path(project), Path(config) if config else None)
    except MirrorConfigError as e:
        raise click.ClickException(str(e)) from e


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(package_name="scitex-git")
def main() -> None:
    """Git and GitHub utilities from the SciTeX ecosystem."""


@main.group("mirror")
def mirror_grp() -> None:
    """Public mirror of a private repository (config: .scitex/git/publish.yaml).

    GitHub visibility is per repository, not per branch. Keep the repository
    private and publish a separate public repository, exported one way with
    its own history.

    \b
    Examples:
      scitex-git mirror check-tracked
      scitex-git mirror export --out /tmp/tree
      scitex-git mirror export --out /tmp/tree --public-clone ../pub --tag paper-v0.1 --push --yes
    """


@mirror_grp.command("export")
@click.option(
    "--project", default=".", show_default=True, help="Private repository root."
)
@click.option(
    "--config",
    default=None,
    help="Config path (default: <project>/.scitex/git/publish.yaml).",
)
@click.option(
    "--ref", default=None, help="Private commit to export (default: config 'ref')."
)
@click.option(
    "--out",
    required=True,
    type=click.Path(),
    help="New, empty directory for the export.",
)
@click.option(
    "--public-clone",
    default=None,
    type=click.Path(),
    help="Clone of the public repo to commit into.",
)
@click.option(
    "--tag",
    "tags",
    multiple=True,
    help="Annotated tag for the public commit (repeatable).",
)
@click.option(
    "--push", is_flag=True, help="Push the commit and tags to the clone's origin."
)
@click.option(
    "--no-leak-check", is_flag=True, help="Skip the config's leak_check command."
)
@click.option(
    "--dry-run", is_flag=True, help="Build and scan only; never commit or push."
)
@click.option(
    "--yes", "-y", is_flag=True, help="Required to commit (and push) to --public-clone."
)
@click.option("--json", "as_json", is_flag=True, help="Emit the result as JSON.")
def mirror_export(
    project,
    config,
    ref,
    out,
    public_clone,
    tags,
    push,
    no_leak_check,
    dry_run,
    yes,
    as_json,
) -> None:
    """Export tracked files minus the denylist, scan, and commit on a clean scan.

    \b
    Exit codes:
      0  clean scan (and committed, when --public-clone and --yes are given)
      1  findings; nothing was committed
      2  --public-clone without --yes; nothing was committed
    """
    from .mirror import commit_export, export

    cfg = _load(project, config)
    result = export(cfg, out=Path(out), ref=ref, leak_check=not no_leak_check)
    wants_commit = bool(public_clone) and not dry_run
    if wants_commit and result.ok and yes:
        result = commit_export(
            cfg, result, Path(out), Path(public_clone), tags=tuple(tags), push=push
        )
    if as_json:
        click.echo(json.dumps({**asdict(result), "ok": result.ok}, indent=2))
    else:
        click.echo(
            f"[mirror] {result.private_sha[:12]} tags={','.join(result.private_tags) or '-'}: "
            f"{result.exported} exported, {result.denied} denied, {len(result.redacted_files)} redacted"
        )
        for f in result.findings:
            click.echo(f"[mirror] FINDING {f}")
        click.echo(f"[mirror] {len(result.findings)} finding(s)")
        if result.public_sha:
            click.echo(
                f"[mirror] committed {result.public_sha[:12]} tags={','.join(result.public_tags) or '-'}"
                f"{' (pushed)' if result.pushed else ''}"
            )
        elif result.findings:
            click.echo("[mirror] REFUSED: nothing was committed")
        elif wants_commit:
            click.echo("[mirror] REFUSED: committing to the public clone needs --yes")
    if not result.ok:
        sys.exit(1)
    sys.exit(2 if wants_commit and not yes else 0)


@mirror_grp.command("check-tracked")
@click.option(
    "--project", default=".", show_default=True, help="Private repository root."
)
@click.option(
    "--config",
    default=None,
    help="Config path (default: <project>/.scitex/git/publish.yaml).",
)
@click.option("--ref", default="HEAD", show_default=True, help="Commit to check.")
def mirror_check_tracked(project, config, ref) -> None:
    """List tracked paths that the publish config denies (exit 1 if any).

    Useful as a pre-push guard: a denied path that becomes tracked is usually
    an accident. The export drops it either way.
    """
    from .mirror import check_tracked

    paths = check_tracked(_load(project, config), ref)
    for p in paths:
        click.echo(p)
    if paths:
        click.echo(
            f"[mirror] {len(paths)} tracked path(s) are denied by the publish config; they will "
            "not be exported. Untrack them (git rm --cached) and add them to .gitignore.",
            err=True,
        )
    sys.exit(1 if paths else 0)


if __name__ == "__main__":
    main()
