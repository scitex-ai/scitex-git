---
description: |
  [TOPIC] CLI reference
  [DETAILS] The `scitex-git` command (also `python -m scitex_git`): `mirror export` and `mirror check-tracked`, flags and exit codes.
tags: [scitex-git-cli-reference]
---

# CLI reference

```bash
scitex-git --version
scitex-git mirror check-tracked [--project DIR] [--config PATH] [--ref REF]
scitex-git mirror export --out DIR [--project DIR] [--config PATH] [--ref REF]
    [--public-clone PATH] [--tag TAG ...] [--push] [--no-leak-check]
    [--dry-run] [--yes] [--json]
```

| Command | Does | Exit codes |
|---|---|---|
| `mirror check-tracked` | Lists tracked paths that `.scitex/git/publish.yaml` denies | 0 none, 1 some |
| `mirror export` | Builds the public tree from tracked files, scans it, and commits it to `--public-clone` on a clean scan | 0 clean, 1 findings, 2 `--public-clone` without `--yes` |

`--dry-run` builds and scans only. Committing needs `--yes`; `--push` also
pushes the commit and its tags. See [05_public-mirror.md](05_public-mirror.md)
for the config and the scans.
