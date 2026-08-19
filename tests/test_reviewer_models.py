from __future__ import annotations

from pathlib import Path

import pytest

from app.models import PRKey, PullRequest, ReviewContext
from app.reviewers.claude import ClaudeReviewer
from app.reviewers.codex import CodexReviewer


def context() -> ReviewContext:
    key = PRKey("team", "repo", 7)
    pull_request = PullRequest(
        key,
        "repo-uuid",
        "author",
        "head",
        "feature",
        "main",
        "clone-url",
        title="Add feature",
        description="Feature details",
    )
    return ReviewContext(
        key, pull_request, "head", "base", "base..head", "manual", False
    )


@pytest.mark.asyncio
async def test_codex_passes_configured_model(monkeypatch, tmp_path: Path) -> None:
    async def fake_run(command, **kwargs):
        result_path = Path(command[command.index("--output-last-message") + 1])
        result_path.write_text(
            '{"decision":"APPROVE","summary":"ok","issues":[]}',
            encoding="utf-8",
        )
        assert command[:6] == [
            "codex",
            "--ask-for-approval",
            "never",
            "exec",
            "--model",
            "gpt-5.6-terra",
        ]
        assert "Add feature\nFeature details" in kwargs["prompt"]
        return "", ""

    monkeypatch.setattr("app.reviewers.codex.run_process", fake_run)
    await CodexReviewer("{pr_title}\n{pr_description}", 30, "gpt-5.6-terra").review(
        tmp_path, context()
    )


@pytest.mark.asyncio
async def test_claude_passes_configured_model(monkeypatch, tmp_path: Path) -> None:
    async def fake_run(command, **kwargs):
        assert command[:4] == ["claude", "-p", "--model", "sonnet"]
        assert "Add feature\nFeature details" in kwargs["prompt"]
        return '{"decision":"APPROVE","summary":"ok","issues":[]}', ""

    monkeypatch.setattr("app.reviewers.claude.run_process", fake_run)
    await ClaudeReviewer("{pr_title}\n{pr_description}", 30, "sonnet").review(
        tmp_path, context()
    )
