#!/usr/bin/env python3
"""``scitex-git`` command line.

- ``scitex-git mirror export``        — build the public tree, scan it, commit it (on a clean scan)
- ``scitex-git mirror validate``      — list tracked paths the publish config denies
- ``scitex-git list-python-apis``     — public Python API
- ``scitex-git mirror``, ``mcp list-tools`` (no MCP server)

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


def _version() -> str:
    try:
        from importlib.metadata import version

        return version("scitex-git")
    except Exception:  # pragma: no cover
        return "unknown"


def _show_recursive_help(ctx: click.Context) -> None:
    """Print help for the root group and every (sub)command."""

    def walk(cmd: click.Command, cctx: click.Context, path: str) -> None:
        click.echo("=" * 60)
        click.echo(f"Command: {path}")
        click.echo("=" * 60)
        click.echo(cctx.get_help())
        click.echo()
        if isinstance(cmd, click.Group):
            for name in sorted(cmd.list_commands(cctx)):
                sub = cmd.get_command(cctx, name)
                if sub is not None and not sub.hidden:
                    walk(sub, click.Context(sub, parent=cctx, info_name=name), f"{path} {name}")

    walk(ctx.command, ctx, "scitex-git")


@click.group(
    context_settings={"help_option_names": ["-h", "--help"]},
    invoke_without_command=True,
)
@click.version_option(_version(), "-V", "--version", prog_name="scitex-git")
@click.option("--help-recursive", is_flag=True, help="Show help for all subcommands.")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON (propagates to subcommands that honour it).")
@click.pass_context
def main(ctx: click.Context, help_recursive: bool, as_json: bool) -> None:
    """Git and GitHub utilities from the SciTeX ecosystem.

    \b
    Config: <project>/.scitex/git/publish.yaml (or --config) for `mirror`;
    package-level settings under ~/.scitex/git/.

    \b
    Example:
      $ scitex-git mirror export --out /tmp/tree
    """
    ctx.ensure_object(dict)
    ctx.obj["as_json"] = as_json
    if help_recursive:
        _show_recursive_help(ctx)
        ctx.exit(0)
    elif ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


@main.group("mirror")
def mirror_grp() -> None:
    """Public mirror of a private repository (config: .scitex/git/publish.yaml).

    GitHub visibility is per repository, not per branch. Keep the repository
    private and publish a separate public repository, exported one way with
    its own history.

    \b
    Examples:
      scitex-git mirror validate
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

    \b
    Example:
      $ scitex-git mirror export --out /tmp/tree
      $ scitex-git mirror export --out /tmp/tree --public-clone ../pub --tag paper-v0.1 --push --yes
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


@mirror_grp.command("validate")
@click.option(
    "--project", default=".", show_default=True, help="Private repository root."
)
@click.option(
    "--config",
    default=None,
    help="Config path (default: <project>/.scitex/git/publish.yaml).",
)
@click.option("--ref", default="HEAD", show_default=True, help="Commit to check.")
def mirror_validate(project, config, ref) -> None:
    """List tracked paths that the publish config denies (exit 1 if any).

    Useful as a pre-push guard: a denied path that becomes tracked is usually
    an accident. The export drops it either way.

    \b
    Example:
      $ scitex-git mirror validate --project .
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


@main.command("list-python-apis")
@click.option("-v", "--verbose", count=True, help="-v names, -vv +signatures, -vvv +docs.")
@click.option("--json", "as_json", is_flag=True, help="Output as JSON.")
@click.pass_context
def list_python_apis(ctx: click.Context, verbose: int, as_json: bool) -> None:
    """List the public Python API of scitex-git.

    \b
    Example:
      $ scitex-git list-python-apis -vv
    """
    import inspect

    import scitex_git

    as_json = as_json or bool((ctx.obj or {}).get("as_json"))
    apis = []
    for name in sorted(getattr(scitex_git, "__all__", [])):
        obj = getattr(scitex_git, name, None)
        if obj is None:
            continue
        entry = {"name": name, "type": type(obj).__name__}
        if callable(obj):
            try:
                entry["signature"] = str(inspect.signature(obj))
            except (TypeError, ValueError):
                pass
        doc = (inspect.getdoc(obj) or "").strip()
        if doc:
            entry["doc"] = doc.split("\n")[0]
        apis.append(entry)
    if as_json:
        click.echo(json.dumps({"module": "scitex_git", "apis": apis}, indent=2))
        return
    for api in apis:
        sig = api.get("signature", "") if verbose >= 2 else ""
        click.echo(f"{api['name']}{sig}")
        if verbose >= 3 and api.get("doc"):
            click.echo(f"    {api['doc']}")


@main.group("mcp", invoke_without_command=True)
@click.pass_context
def mcp(ctx: click.Context) -> None:
    """MCP (Model Context Protocol) commands. scitex-git ships no MCP server.

    \b
    Example:
      $ scitex-git mcp list-tools
    """
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


@mcp.command("list-tools")
@click.option("--json", "as_json", is_flag=True, help="Output as JSON.")
@click.pass_context
def mcp_list_tools(ctx: click.Context, as_json: bool) -> None:
    """List MCP tools exposed by scitex-git (currently none).

    \b
    Example:
      $ scitex-git mcp list-tools --json
    """
    if as_json or bool((ctx.obj or {}).get("as_json")):
        click.echo(json.dumps({"total": 0, "tools": []}, indent=2))
        return
    click.echo("scitex-git MCP: 0 tools (no MCP server)")


# Ecosystem surfaces provided by scitex-dev when it is installed (audit §1a):
# `skills {list,get,install}` and `install-/print-shell-completion`.
try:
    from scitex_dev.cli import attach_shell_completion, skills_click_group

    main.add_command(skills_click_group(package="scitex-git"), name="skills")
    attach_shell_completion(main, prog_name="scitex-git")
except ImportError:  # pragma: no cover - scitex-dev is an optional extra
    pass


# audit §4: the root --help opens with "<cli> (vX.Y.Z) — <description>".
main.help = f"scitex-git (v{_version()}) — " + (main.help or "").lstrip()


if __name__ == "__main__":
    main()
