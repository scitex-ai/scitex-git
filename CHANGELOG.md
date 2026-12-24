# Changelog

All notable changes to `scitex-git` are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed

- Running the tests no longer writes a `.pth` file into the site-packages of the
  environment. That file stayed there afterwards, and every start of Python printed
  an error where `coverage` was not installed. Child processes are now measured by
  coverage's own setting in `pyproject.toml`.

## [0.4.3] — 2026-12-03

### Fixed

- The `leak_check` command now runs in a disposable copy of the export tree.
  It used to run in the tree itself, so files it wrote (staged skills,
  `__pycache__`) were committed to the public mirror without being scanned.

## [0.4.2] — 2026-12-03

### Added

- `push_via: pr` in `.scitex/git/publish.yaml`: land each export through a
  pull request on the public repository instead of a direct push to its
  default branch. The commit goes to `export/<private-sha12>`, GitHub merges
  it with a rebase (history stays linear), the branch is deleted, the merged
  commit is checked to carry exactly the exported tree, and tags are created
  on it. For hosts or organisations that forbid pushing to `main`. Needs `gh`.

### Fixed

- Files the private repository tracks despite an ignore rule (force-added, e.g.
  a compiled PDF) were exported but silently left out of the public commit,
  because the exported `.gitignore` applied in the public clone. The export is
  now committed with `git add --force`.

## [0.4.1] — 2026-12-03

### Changed

- The release workflow runs on the shared `scitex-ai/.github` `sif-exec`
  action (pinned SIF by path and digest), as other leaf packages do. It
  replaces the vendored `.github/ci/exec-in-sif.sh`, which failed on the
  company runners (`mkdir /data`) and blocked the v0.3.2 and v0.4.0 releases.

### Fixed

- `scitex-git mirror export` never exports `.scitex/git/publish.yaml` itself:
  it describes the private side (the names it redacts, the paths it denies).
  `mirror validate` does not report it.

## [0.4.0] — 2026-12-03

### Added

- `scitex-git mirror export` / `mirror validate` CLI (new `scitex-git`
  entry point) and the `scitex_git.mirror` API: keep a repository private
  and publish a one-way public mirror with its own history. GitHub
  visibility is per repository, not per branch. `.scitex/git/publish.yaml`
  declares the denylist (and optional allowlist), overlays, redactions,
  license, carried tag patterns and scans. The export is built from tracked
  files only and scanned: denied paths, LICENSE, gitleaks or detect-secrets,
  private IPs, declared internal names, e-mail outside the allowlist, and an
  optional leak check. Only when every scan is clean is it committed as one
  new public commit citing the private SHA and tags. Committing requires
  `--yes`; `--dry-run` builds and scans only. Existing public tags are never
  moved.

## [0.2.0] — 2026-05-08

### Added

- ``_gh_secrets`` module with thin wrappers around the ``gh`` CLI for
  GitHub Actions secrets and variables: ``set_secret`` /
  ``list_secrets`` / ``get_secret_metadata`` / ``set_variable`` /
  ``get_variable``.
- ``set_secret_with_sha_sidecar(repo, name, value)`` — pushes a secret
  AND a SHA256 fingerprint as a sibling repo variable
  (``{name}_SHA256``). Lets callers detect drift between local and
  remote without exposing the secret value (GitHub's Actions secrets
  API is write-only by design).
- ``format_age(updated_iso)`` — single-unit relative-date renderer
  (``15min`` / ``2.4d``) for CLI reports, mirroring ``git
  relative_date``.
- ``sha256_hex(value)`` — client-side fingerprint helper, paired with
  the sidecar variable for drift detection.
- Tests covering the pure helpers (hash + age formatting); the
  ``gh``-touching wrappers are exercised end-to-end by downstream
  callers (e.g. ``sac dev upload-apikey-from-credentials-to-github``).

## [0.1.0]

- Initial CHANGELOG entry — see git log for prior history.
