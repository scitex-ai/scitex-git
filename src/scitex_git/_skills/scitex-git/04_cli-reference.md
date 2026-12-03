---
description: |
  [TOPIC] CLI reference
  [DETAILS] The `scitex-git` command (also `python -m scitex_git`): `mirror export`, `mirror validate`, `list-python-apis`, `mcp list-tools`; flags and exit codes.
tags: [scitex-git-cli-reference]
---

# CLI reference

```bash
scitex-git -V | --version | --help-recursive | --json
scitex-git list-python-apis [-v...] [--json]
scitex-git mcp list-tools [--json]
scitex-git mirror validate [--project DIR] [--config PATH] [--ref REF]
scitex-git mirror export --out DIR [--project DIR] [--config PATH] [--ref REF]
    [--public-clone PATH] [--tag TAG ...] [--push] [--no-leak-check]
    [--dry-run] [--yes] [--json]
```

| Command | Does | Exit codes |
|---|---|---|
| `mirror validate` | Lists tracked paths that `.scitex/git/publish.yaml` denies | 0 none, 1 some |
| `mirror export` | Builds the public tree from tracked files, scans it, and commits it to `--public-clone` on a clean scan | 0 clean, 1 findings, 2 `--public-clone` without `--yes` |

`--dry-run` builds and scans only. Committing needs `--yes`; `--push` also
pushes the commit and its tags. See [05_public-mirror.md](05_public-mirror.md)
for the config and the scans.
