from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    prompt = tmp_path / "review.md"
    prompt.write_text("Review {review_range}", encoding="utf-8")
    reviewer_config = tmp_path / "config.json"
    reviewer_config.write_text('{"reviewer": "codex"}\n', encoding="utf-8")
    netrc = tmp_path / ".netrc"
    netrc.write_text(
        "machine api.bitbucket.org login me@example.com password token\n",
        encoding="utf-8",
    )
    netrc.chmod(0o600)
    return Settings(
        bitbucket_netrc_path=netrc,
        bitbucket_netrc_machine="api.bitbucket.org",
        my_account_id="my-account",
        webhook_secret="secret",
        allowed_workspaces=frozenset({"team"}),
        database_path=tmp_path / "state.db",
        workspace_root=tmp_path / "workspaces",
        reviewer_config_path=reviewer_config,
        prompt_path=prompt,
    )
