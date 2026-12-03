#!/usr/bin/env python3
"""``scitex-git mirror`` against real temporary git repositories.

Each test builds a real private repository, a real bare "public" remote and
a clone of it, then exports between them. Nothing is mocked: git, the secret
scanner and the leak-check command are the real programs.
"""

from __future__ import annotations

import random
import shutil
import string
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner
from scitex_git.mirror import MirrorConfigError, check_tracked, export, load_config

pytestmark = pytest.mark.skipif(
    not (shutil.which("gitleaks") or shutil.which("detect-secrets")),
    reason="needs a real secret scanner (gitleaks or detect-secrets)",
)

CONFIG = r"""
public_repo: example/demo-public
ref: HEAD
tags: ['paper-v*']
exclude: ['^private/', '^notes/internal\.md$', '^tools/(?!keep/)']
exclude_from: [config/heldout.txt]
overlay: {README.md: docs/public_README.md}
redact:
  - {pattern: '(?i)\bdb-host-01\b', replace: db-host}
license: {code: AGPL-3.0, text: CC-BY-4.0}
scan:
  internal_patterns: ['\bdb-host-\d+\b', '\bbuild-node-\d+\b']
  allow: ['10\.0\.2\.15']
  email_allow_domains: [uni.edu]
"""

EXPECTED_FILES = [
    "LICENSE",
    "README.md",
    "config/heldout.txt",
    "data/cohort_a/x.csv",
    "docs/public_README.md",
    "link",
    "paper/authors.tex",
    "src/app.py",
    "tools/keep/run.sh",
]


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def _commit_all(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(
        repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "commit",
        "-q",
        "-m",
        message,
    )
    return _git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture
def repos(tmp_path):
    """A private repo with publishable and private files, plus a public remote and clone."""
    priv = tmp_path / "private"
    priv.mkdir()
    _git(priv, "init", "-q", "-b", "develop")
    _write(priv, ".scitex/git/publish.yaml", CONFIG)
    _write(priv, "LICENSE", "AGPL-3.0 text\n")
    _write(priv, "README.md", "Private README: dev happens on build-node-7.\n")
    _write(priv, "docs/public_README.md", "# Demo (public mirror)\n")
    _write(
        priv,
        "src/app.py",
        'DSN = "postgresql://u@db-host-01:5432/x"\nGW = "10.0.2.15"\n# @pkg.session decorator\n',
    )
    _write(priv, "paper/authors.tex", "Email: someone@uni.edu\n")
    _write(priv, "tools/keep/run.sh", "git clone git@github.com:owner/repo.git\n")
    _write(priv, "tools/drop.sh", "echo private\n")
    _write(priv, "private/answers.json", '{"q1": 42}\n')
    _write(priv, "notes/internal.md", "internal\n")
    _write(priv, "config/heldout.txt", "# held-out\n^data/cohort_b\n")
    _write(priv, "data/cohort_b/x.csv", "1,2\n")
    _write(priv, "data/cohort_a/x.csv", "1,2\n")
    (priv / "link").symlink_to("src/app.py")
    sha = _commit_all(priv, "init")
    _git(priv, "tag", "-a", "paper-v0.1", "-m", "draft")
    _git(priv, "tag", "-a", "other-tag", "-m", "not carried")

    bare = tmp_path / "public.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    # --template= keeps host-installed hooks (e.g. a "no push to main" pre-push)
    # out of the clone, so the test exercises this code, not the host setup.
    clone = tmp_path / "public"
    subprocess.run(
        ["git", "clone", "-q", "--template=", str(bare), str(clone)], check=True, capture_output=True
    )
    _git(clone, "config", "user.name", "t")
    _git(clone, "config", "user.email", "t@example.com")
    return priv, sha, bare, clone


@pytest.fixture
def clean_export(repos, tmp_path):
    """A first export of the unchanged private repo, committed and pushed."""
    priv, sha, bare, clone = repos
    out = tmp_path / "tree"
    result = export(load_config(priv), out=out, public_clone=clone, push=True)
    return result, out, sha, bare


@pytest.fixture
def refused_export(repos, tmp_path):
    """An export refused for an undeclared internal host name."""
    priv, _sha, bare, clone = repos
    _write(priv, "docs/run.md", "ran on build-node-3\n")
    _commit_all(priv, "note")
    result = export(
        load_config(priv), out=tmp_path / "tree", public_clone=clone, push=True
    )
    return result, bare


@pytest.fixture
def secret_export(repos, tmp_path):
    """An export of a repo with a freshly generated GitHub-token-shaped string."""
    priv, _sha, _bare, clone = repos
    token = "ghp_" + "".join(random.choices(string.ascii_letters + string.digits, k=36))
    _write(priv, "src/settings.py", f'GITHUB_TOKEN = "{token}"\n')
    _commit_all(priv, "oops")
    return export(load_config(priv), out=tmp_path / "tree", public_clone=clone), token


def test_export_contains_exactly_the_allowed_tracked_files(clean_export):
    # Arrange
    _result, out, _sha, _bare = clean_export
    # Act
    files = sorted(
        p.relative_to(out).as_posix() for p in out.rglob("*") if not p.is_dir()
    )
    # Assert
    assert files == EXPECTED_FILES


def test_overlay_replaces_the_readme(clean_export):
    # Arrange
    _result, out, _sha, _bare = clean_export
    # Act
    text = (out / "README.md").read_text()
    # Assert
    assert text == "# Demo (public mirror)\n"


def test_redaction_rewrites_the_declared_name(clean_export):
    # Arrange
    _result, out, _sha, _bare = clean_export
    # Act
    text = (out / "src/app.py").read_text()
    # Assert
    assert "postgresql://u@db-host:5432/x" in text


def test_symlinks_stay_symlinks(clean_export):
    # Arrange
    _result, out, _sha, _bare = clean_export
    # Act
    is_link = (out / "link").is_symlink()
    # Assert
    assert is_link


def test_clean_export_has_no_findings(clean_export):
    # Arrange
    result, _out, _sha, _bare = clean_export
    # Act
    findings = result.findings
    # Assert
    assert findings == []


def test_clean_export_is_a_single_public_commit(clean_export):
    # Arrange
    _result, _out, _sha, bare = clean_export
    # Act
    count = _git(bare, "rev-list", "--count", "main").strip()
    # Assert
    assert count == "1"


def test_public_commit_message_cites_the_private_sha(clean_export):
    # Arrange
    _result, _out, sha, bare = clean_export
    # Act
    message = _git(bare, "log", "--format=%B", "main")
    # Assert
    assert f"Private commit: {sha}" in message


def test_only_tags_matching_the_patterns_are_carried(clean_export):
    # Arrange
    _result, _out, _sha, bare = clean_export
    # Act
    tags = _git(bare, "tag", "-l").split()
    # Assert
    assert tags == ["paper-v0.1"]


def test_public_history_has_no_trace_of_denied_paths(clean_export):
    # Arrange
    _result, _out, _sha, bare = clean_export
    # Act
    paths = set(_git(bare, "log", "--all", "--name-only", "--format=").split())
    # Assert
    assert paths == set(EXPECTED_FILES)


def test_undeclared_internal_name_is_a_finding(refused_export):
    # Arrange
    result, _bare = refused_export
    # Act
    findings = result.findings
    # Assert
    assert findings == ["docs/run.md:1 internal"]


def test_refused_export_pushes_nothing(refused_export):
    # Arrange
    _result, bare = refused_export
    # Act
    branches = _git(bare, "branch", "--list")
    # Assert
    assert branches == ""


def test_planted_secret_is_reported_by_location(secret_export):
    # Arrange
    result, _token = secret_export
    # Act
    located = [f for f in result.findings if f.startswith("src/settings.py:1 ")]
    # Assert
    assert located


def test_planted_secret_value_is_never_printed(secret_export):
    # Arrange
    result, token = secret_export
    # Act
    leaked = [f for f in result.findings if token in f]
    # Assert
    assert leaked == []


def test_private_ip_and_foreign_email_are_findings(repos, tmp_path):
    # Arrange
    priv, _sha, _bare, _clone = repos
    _write(priv, "docs/hosts.md", "nas at 192.168.1.20\ncontact me@gmail.com\n")
    _commit_all(priv, "hosts")
    # Act
    result = export(load_config(priv), out=tmp_path / "tree")
    # Assert
    assert result.findings == ["docs/hosts.md:1 private-ip", "docs/hosts.md:2 email"]


def test_failing_leak_check_is_a_finding(repos, tmp_path):
    # Arrange
    priv, _sha, _bare, _clone = repos
    _write(priv, ".scitex/git/publish.yaml", CONFIG + "  leak_check: test ! -e LICENSE\n")
    _commit_all(priv, "leak check")
    # Act
    result = export(load_config(priv), out=tmp_path / "tree")
    # Assert
    assert [f.split(" '")[0] for f in result.findings] == ["leak check"]


def test_reusing_a_public_tag_is_refused(repos, tmp_path):
    # Arrange
    priv, _sha, _bare, clone = repos
    export(load_config(priv), out=tmp_path / "t1", public_clone=clone, push=True)
    _write(priv, "src/more.py", "x = 1\n")
    _commit_all(priv, "more")
    # Act
    second = export(
        load_config(priv),
        out=tmp_path / "t2",
        public_clone=clone,
        tags=("paper-v0.1",),
        push=True,
    )
    # Assert
    assert second.findings == [
        "public clone already has tag(s) ['paper-v0.1']; tags are never moved"
    ]


def test_second_export_without_tag_adds_one_commit(repos, tmp_path):
    # Arrange
    priv, _sha, bare, clone = repos
    export(load_config(priv), out=tmp_path / "t1", public_clone=clone, push=True)
    _write(priv, "src/more.py", "x = 1\n")
    _commit_all(priv, "more")
    _git(priv, "tag", "-d", "paper-v0.1")
    # Act
    export(load_config(priv), out=tmp_path / "t2", public_clone=clone, push=True)
    # Assert
    assert _git(bare, "rev-list", "--count", "main").strip() == "2"


def test_check_tracked_lists_denied_paths(repos):
    # Arrange
    priv, _sha, _bare, _clone = repos
    # Act
    paths = check_tracked(load_config(priv))
    # Assert
    assert paths == [
        "data/cohort_b/x.csv",
        "notes/internal.md",
        "private/answers.json",
        "tools/drop.sh",
    ]


def test_unknown_config_key_is_rejected(tmp_path):
    # Arrange
    _write(tmp_path, ".scitex/git/publish.yaml", "exlude: []\n")

    # Act
    def load():
        return load_config(tmp_path)

    # Assert
    with pytest.raises(MirrorConfigError, match="unknown keys"):
        load()


def test_cli_export_exits_nonzero_on_findings(repos, tmp_path):
    # Arrange
    from scitex_git._cli import main

    priv, _sha, _bare, _clone = repos
    _write(priv, "docs/run.md", "ran on build-node-3\n")
    _commit_all(priv, "note")
    # Act
    res = CliRunner().invoke(
        main,
        ["mirror", "export", "--project", str(priv), "--out", str(tmp_path / "tree")],
    )
    # Assert
    assert (res.exit_code, "FINDING docs/run.md:1 internal" in res.output) == (1, True)


def test_cli_dry_run_never_commits(repos, tmp_path):
    # Arrange
    from scitex_git._cli import main

    priv, _sha, bare, clone = repos
    args = ["mirror", "export", "--project", str(priv), "--out", str(tmp_path / "tree")]
    # Act
    CliRunner().invoke(main, [*args, "--public-clone", str(clone), "--push", "--dry-run", "--yes"])
    # Assert
    assert _git(bare, "branch", "--list") == ""


def test_cli_yes_commits_and_pushes(repos, tmp_path):
    # Arrange
    from scitex_git._cli import main

    priv, _sha, bare, clone = repos
    args = ["mirror", "export", "--project", str(priv), "--out", str(tmp_path / "tree")]
    # Act
    CliRunner().invoke(main, [*args, "--public-clone", str(clone), "--push", "--yes"])
    # Assert
    assert _git(bare, "rev-list", "--count", "main").strip() == "1"


def test_cli_without_yes_refuses_to_commit(repos, tmp_path):
    # Arrange
    from scitex_git._cli import main

    priv, _sha, bare, clone = repos
    args = ["mirror", "export", "--project", str(priv), "--out", str(tmp_path / "tree")]
    # Act
    res = CliRunner().invoke(main, [*args, "--public-clone", str(clone), "--push"])
    # Assert
    assert (res.exit_code, _git(bare, "branch", "--list")) == (2, "")


def test_publish_config_is_never_exported(clean_export):
    # Arrange
    _result, out, _sha, _bare = clean_export
    # Act
    exists = (out / ".scitex" / "git" / "publish.yaml").exists()
    # Assert
    assert not exists
def test_unknown_push_via_is_rejected(tmp_path):
    # Arrange
    _write(tmp_path, ".scitex/git/publish.yaml", "push_via: force\n")

    # Act
    def load():
        return load_config(tmp_path)

    # Assert
    with pytest.raises(MirrorConfigError, match="push_via"):
        load()


def test_push_via_pr_never_moves_main_when_the_pr_cannot_be_opened(repos, tmp_path):
    # Arrange: a bare, non-GitHub remote, so `gh pr create` must fail.
    priv, _sha, bare, clone = repos
    export(load_config(priv), out=tmp_path / "t1", public_clone=clone, push=True)
    before = _git(bare, "rev-parse", "main").strip()
    _write(priv, ".scitex/git/publish.yaml", "push_via: pr\n" + CONFIG)
    _write(priv, "src/more.py", "x = 1\n")
    _commit_all(priv, "more")
    _git(priv, "tag", "-d", "paper-v0.1")
    # Act
    try:
        export(load_config(priv), out=tmp_path / "t2", public_clone=clone, push=True)
    except RuntimeError:
        pass
    # Assert
    assert _git(bare, "rev-parse", "main").strip() == before
def test_force_tracked_ignored_file_reaches_the_public_commit(repos, tmp_path):
    # Arrange: the private side tracks a file its own .gitignore ignores.
    priv, _sha, bare, clone = repos
    _write(priv, ".gitignore", "*.pdf\n")
    _write(priv, "paper/manuscript.pdf", "%PDF-1.5 stub\n")
    _git(priv, "add", "-f", "paper/manuscript.pdf")
    _commit_all(priv, "track the compiled PDF")
    # Act
    export(load_config(priv), out=tmp_path / "tree", public_clone=clone, push=True)
    # Assert
    assert (
        "paper/manuscript.pdf"
        in _git(bare, "ls-tree", "-r", "--name-only", "main").split()
    )
def test_files_written_by_the_leak_check_never_reach_the_public_commit(repos, tmp_path):
    # Arrange: a passing leak check that writes into its working tree.
    priv, _sha, bare, clone = repos
    _write(
        priv,
        ".scitex/git/publish.yaml",
        CONFIG + "  leak_check: mkdir -p staged && touch staged/skill.md\n",
    )
    _commit_all(priv, "leak check writes a file")
    # Act
    export(load_config(priv), out=tmp_path / "tree", public_clone=clone, push=True)
    # Assert
    assert (
        "staged/skill.md"
        not in _git(bare, "ls-tree", "-r", "--name-only", "main").split()
    )
