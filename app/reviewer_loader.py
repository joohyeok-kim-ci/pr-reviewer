from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.reviewers import ClaudeReviewer, CodexReviewer
from app.reviewers.base import Reviewer


@dataclass(frozen=True, slots=True)
class ReviewPolicy:
    review_on_reviewer_assigned: bool = True
    review_on_my_mention: bool = True
    review_on_reply_to_my_comment: bool = True
    allow_manual_review: bool = True
    manual_review_command: str = "@review"
    comment_on_approve: bool = False
    comment_warnings: bool = False
    inline_comments: bool = True


@dataclass(frozen=True, slots=True)
class ReviewConfiguration:
    reviewer: Reviewer
    policy: ReviewPolicy


class ReviewerLoader:
    def __init__(self, config_path: Path, prompt_path: Path, timeout: int) -> None:
        self.config_path = config_path
        self.prompt_path = prompt_path
        self.timeout = timeout

    def load(self) -> ReviewConfiguration:
        try:
            config = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"cannot read reviewer config: {exc}") from exc
        allowed = {
            "reviewer",
            "model",
            "review_on_reviewer_assigned",
            "review_on_my_mention",
            "review_on_reply_to_my_comment",
            "allow_manual_review",
            "manual_review_command",
            "comment_on_approve",
            "comment_warnings",
            "inline_comments",
        }
        if not isinstance(config, dict) or "reviewer" not in config:
            raise ValueError("reviewer config must contain reviewer")
        if not set(config) <= allowed:
            raise ValueError("reviewer config contains an unexpected field")
        reviewer_name = config["reviewer"]
        if reviewer_name not in {"codex", "claude"}:
            raise ValueError("reviewer must be codex or claude")
        model = config.get("model")
        if model is not None and (not isinstance(model, str) or not model.strip()):
            raise ValueError("model must be a non-empty string")
        boolean_keys = allowed - {"reviewer", "model", "manual_review_command"}
        for key in boolean_keys:
            if key in config and not isinstance(config[key], bool):
                raise ValueError(f"{key} must be a boolean")
        manual_command = config.get("manual_review_command", "@review")
        if not isinstance(manual_command, str) or not manual_command.strip():
            raise ValueError("manual_review_command must be a non-empty string")
        policy = ReviewPolicy(
            review_on_reviewer_assigned=config.get("review_on_reviewer_assigned", True),
            review_on_my_mention=config.get("review_on_my_mention", True),
            review_on_reply_to_my_comment=config.get(
                "review_on_reply_to_my_comment", True
            ),
            allow_manual_review=config.get("allow_manual_review", True),
            manual_review_command=manual_command,
            comment_on_approve=config.get("comment_on_approve", False),
            comment_warnings=config.get("comment_warnings", False),
            inline_comments=config.get("inline_comments", True),
        )
        try:
            prompt = self.prompt_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ValueError(f"cannot read review prompt: {exc}") from exc
        if not prompt.strip():
            raise ValueError("review prompt must not be empty")
        if reviewer_name == "claude":
            reviewer: Reviewer = ClaudeReviewer(prompt, self.timeout, model)
        else:
            reviewer = CodexReviewer(prompt, self.timeout, model)
        return ReviewConfiguration(reviewer, policy)
