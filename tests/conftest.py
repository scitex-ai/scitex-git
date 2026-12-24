"""Shared pytest fixtures for scitex-git tests.

Coverage of child Python processes is set in pyproject.toml (coverage's own
``patch = ["subprocess"]``). Nothing here writes into site-packages or changes
the COVERAGE_* variables.
"""

from __future__ import annotations

import os

import pytest


_GIT_IDENTITY_ENV = {
    "GIT_AUTHOR_NAME": "Test User",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test User",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}


@pytest.fixture(autouse=True)
def _git_identity():
    """Set git author/committer env vars so commits work in any environment.

    Uses save/restore pattern (no monkeypatch) per PA-306 no-mocks rule.
    """
    saved: dict[str, str | None] = {
        key: os.environ.get(key) for key in _GIT_IDENTITY_ENV
    }
    for key, value in _GIT_IDENTITY_ENV.items():
        os.environ[key] = value
    try:
        yield
    finally:
        for key, prev in saved.items():
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
