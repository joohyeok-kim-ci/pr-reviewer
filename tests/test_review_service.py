from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings
from app.models import Decision, PRKey, PullRequest, ReviewIssue, ReviewResult
from app.review_service import ReviewService
from app.reviewer_loader import ReviewConfiguration, ReviewPolicy
from app.state import StateStore


class FakeBitbucket:
    def __init__(self, heads: list[str]) -> None:
        self.heads = iter(heads)
        self.approved = False
        self.approve_calls = 0
        self.unapprove_calls = 0
        self.issues: list[ReviewIssue] = []
        self.comments: list[str] = []

    async def get_pr_head(self, key: PRKey) -> str:
        return next(self.heads)

    async def unapprove(self, key: PRKey) -> bool:
        self.unapprove_calls += 1
        self.approved = False
        return True

    async def approve(self, key: PRKey) -> bool:
        self.approve_calls += 1
        self.approved = True
        return True

    async def post_issue(self, key: PRKey, issue: ReviewIssue, inline: bool) -> None:
        self.issues.append(issue)

    async def post_comment(self, key: PRKey, message: str) -> None:
        self.comments.append(message)


class FakeGit:
    def __init__(self, path: Path) -> None:
        self.path = path

    async def prepare(self, pr: PullRequest, head_sha: str) -> Path:
        return self.path

    async def merge_base(
        self, path: Path, destination_branch: str, head_sha: str
    ) -> str:
        return "base"


class FakeReviewer:
    name = "fake"

    def __init__(self, result: ReviewResult) -> None:
        self.result = result
        self.contexts = []

    async def review(self, repo_path: Path, context):
        self.contexts.append(context)
        return self.result


def configuration(
    reviewer: FakeReviewer, policy: ReviewPolicy | None = None
) -> ReviewConfiguration:
    return ReviewConfiguration(reviewer, policy or ReviewPolicy())  # type: ignore[arg-type]


def pr(sha: str = "head") -> PullRequest:
    return PullRequest(
        key=PRKey("team", "repo", 7),
        repo_uuid="{repo}",
        author_account_id="author",
        source_sha=sha,
        source_branch="feature",
        destination_branch="main",
        clone_url="https://example.test/repo.git",
    )


@pytest.mark.asyncio
async def test_initial_approve_uses_merge_base(
    settings: Settings, tmp_path: Path
) -> None:
    store = StateStore(settings.database_path)
    bitbucket = FakeBitbucket(["head", "head"])
    reviewer = FakeReviewer(ReviewResult(Decision.APPROVE, "ok", ()))
    service = ReviewService(
        settings,
        store,
        bitbucket,
        FakeGit(tmp_path),
        lambda: configuration(reviewer, ReviewPolicy(comment_on_approve=True)),
    )

    await service.request_review(pr(), "created")

    assert reviewer.contexts[0].review_range == "base..head"
    assert bitbucket.approve_calls == 1
    assert bitbucket.comments == ["**AI review · APPROVE**\n\nok"]
    state = store.get(pr().key)
    assert state is not None and state.last_reviewed_sha == "head"
    assert state.approved_by_service is True
    store.close()


@pytest.mark.asyncio
async def test_stale_result_never_approves(settings: Settings, tmp_path: Path) -> None:
    store = StateStore(settings.database_path)
    bitbucket = FakeBitbucket(["head-a", "head-b"])
    reviewer = FakeReviewer(ReviewResult(Decision.APPROVE, "ok", ()))
    service = ReviewService(
        settings,
        store,
        bitbucket,
        FakeGit(tmp_path),
        lambda: configuration(reviewer),
    )

    await service.request_review(pr("head-a"), "created")

    assert bitbucket.approve_calls == 0
    state = store.get(pr().key)
    assert state is not None and state.dirty is True
    assert state.current_head_sha == "head-b"
    assert state.last_reviewed_sha is None
    store.close()


@pytest.mark.asyncio
async def test_rereview_unapproves_and_uses_last_head(
    settings: Settings, tmp_path: Path
) -> None:
    store = StateStore(settings.database_path)
    pull_request = pr("old")
    store.upsert_pr(pull_request)
    store.save_result(
        pull_request.key,
        "old",
        ReviewResult(Decision.APPROVE, "old result", ()),
        "codex",
        True,
    )
    issue = ReviewIssue("blocking", "app.py", 3, "wrong result")
    reviewer = FakeReviewer(ReviewResult(Decision.REQUEST_CHANGES, "bug", (issue,)))
    bitbucket = FakeBitbucket(["new", "new"])
    service = ReviewService(
        settings,
        store,
        bitbucket,
        FakeGit(tmp_path),
        lambda: configuration(reviewer),
    )

    await service.request_review(pr("new"), "mention")

    assert bitbucket.unapprove_calls == 1
    assert bitbucket.approve_calls == 0
    assert bitbucket.issues == [issue]
    assert reviewer.contexts[0].review_range == "old..new"
    state = store.get(pr().key)
    assert state is not None and state.approved_by_service is False
    store.close()
