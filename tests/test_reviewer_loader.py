from pathlib import Path

import pytest

from app.reviewer_loader import ReviewerLoader
from app.reviewers import ClaudeReviewer, CodexReviewer


def test_loads_reviewer_and_prompt_for_each_review(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    prompt = tmp_path / "review.md"
    config.write_text(
        '{"reviewer": "codex", "model": "gpt-5.6-terra", "comment_on_approve": true}',
        encoding="utf-8",
    )
    prompt.write_text("first prompt", encoding="utf-8")
    loader = ReviewerLoader(config, prompt, 30)

    first = loader.load()
    config.write_text('{"reviewer": "claude", "model": "sonnet"}', encoding="utf-8")
    prompt.write_text("second prompt", encoding="utf-8")
    second = loader.load()

    assert isinstance(first.reviewer, CodexReviewer)
    assert first.reviewer.prompt_template == "first prompt"
    assert first.reviewer.model == "gpt-5.6-terra"
    assert first.policy.comment_on_approve is True
    assert isinstance(second.reviewer, ClaudeReviewer)
    assert second.reviewer.prompt_template == "second prompt"
    assert second.reviewer.model == "sonnet"
    assert second.policy.comment_on_approve is False


@pytest.mark.parametrize(
    "config",
    [
        "not-json",
        "{}",
        '{"reviewer": "other"}',
        '{"reviewer": "codex", "extra": true}',
        '{"reviewer": "codex", "model": ""}',
        '{"reviewer": "codex", "comment_on_approve": "yes"}',
        '{"reviewer": "codex", "manual_review_command": ""}',
    ],
)
def test_rejects_invalid_reviewer_config(tmp_path: Path, config: str) -> None:
    config_path = tmp_path / "config.json"
    prompt_path = tmp_path / "review.md"
    config_path.write_text(config, encoding="utf-8")
    prompt_path.write_text("prompt", encoding="utf-8")

    with pytest.raises(ValueError):
        ReviewerLoader(config_path, prompt_path, 30).load()


def test_rejects_empty_prompt(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    prompt = tmp_path / "review.md"
    config.write_text('{"reviewer": "codex"}', encoding="utf-8")
    prompt.write_text("  \n", encoding="utf-8")

    with pytest.raises(ValueError, match="must not be empty"):
        ReviewerLoader(config, prompt, 30).load()
