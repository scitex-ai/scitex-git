---
description: |
  [TOPIC] Public mirror
  [DETAILS] `scitex-git mirror export` and `.scitex/git/publish.yaml` — keep a repository private and publish a one-way public mirror with fresh history; scans refuse on any finding.
tags: [scitex-git-public-mirror]
---

# Public mirror (`scitex-git mirror`)

GitHub visibility is per repository, not per branch. When part of a project
must stay private (held-out data, internal infrastructure notes, third-party
files that may not be redistributed), keep the repository private and publish
a separate public repository, exported one way. Nothing flows back.

## Config: `.scitex/git/publish.yaml`

```yaml
public_repo: owner/name-public
ref: origin/develop
tags: ["paper-v*", "abstract-*"]        # private tags re-created on the public commit
include: []                             # path regexes; empty = all tracked files
exclude: ['^data/raw/', '^externals/']  # path regexes never exported
exclude_from: [config/heldout_paths.txt]
overlay: {README.md: docs/public_README.md}
redact:                                 # names code must keep, replaced in the export
  - {pattern: 'db-host-01', replace: 'db-host'}
license: {code: AGPL-3.0, text: CC-BY-4.0}   # a LICENSE file must be exported
scan:
  secrets: auto                         # gitleaks, else detect-secrets; neither => refuse
  gitleaks_config: config/gitleaks.toml
  internal_patterns: ['\bdb-host-\d+\b']
  allow: ['10\.0\.2\.15']
  email_allow_domains: [uni.edu]
  leak_check: make check-leaks          # optional, run inside the export
```

## Commands

```bash
scitex-git mirror validate                       # tracked paths the config denies (exit 1 if any)
scitex-git mirror export --out /tmp/tree              # build + scan only
scitex-git mirror export --out /tmp/tree \
    --public-clone ../name-public --tag paper-v0.1 --push
```

`export` takes exactly the files tracked at `ref` (never the working tree),
drops denied paths, applies overlays and redactions, then scans: denied paths,
LICENSE presence, secrets, private IPv4 ranges, declared internal names,
e-mail addresses outside the allowlist, and the leak check. Any finding exits
1 and nothing is committed. Findings print as `path:line rule`, never the
value. On a clean scan the public clone gets one new commit whose message
cites the private SHA and tags and lists the redacted files, plus the
carried tags. A tag that already exists in the public clone is refused:
tags are never moved.

Python: `from scitex_git.mirror import load_config, export, commit_export, check_tracked`
(also `stx.git.mirror`).

## Practice

- Put every denied path in `.gitignore` too, so it never becomes tracked;
  run `scitex-git mirror validate` before pushing (e.g. from a pre-push hook).
- Create the public repository empty; the first export is its root commit.
- Redaction changes file content, so hashes of redacted files differ from the
  private commit. The export commit lists them.
