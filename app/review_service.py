from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace

from app.bitbucket import BitbucketClient
from app.config import Settings
from app.git_workspace import GitWorkspaceManager
from app.models import Decision, PullRequest, ReviewContext
from app.reviewer_loader import ReviewConfiguration, ReviewPolicy
from app.state import StateStore

logger = logging.getLogger(__name__)


class ReviewService:
    def __init__(
        self,
        settings: Settings,
        state: StateStore,
        bitbucket: BitbucketClient,
        git: GitWorkspaceManager,
        load_review_config: Callable[[], ReviewConfiguration],
    ) -> None:
        self.settings = settings
        self.state = state
        self.bitbucket = bitbucket
        self.git = git
        self.load_review_config = load_review_config
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._parallel = asyncio.Semaphore(settings.max_parallel_reviews)

    def current_reviewer(self) -> str:
        return self.load_review_config().reviewer.name

    def current_policy(self) -> ReviewPolicy:
        return self.load_review_config().policy

    async def request_review(self, pr: PullRequest, reason: str) -> None:
        self.state.upsert_pr(pr)
        lock = self._locks[pr.key.lock_key]
        if lock.locked():
            self.state.set_pending(pr.key, True)
            logger.info(
                "review coalesced", extra={"pr": pr.key.lock_key, "reason": reason}
            )
            return

        async with lock:
            next_reason = reason
            while True:
                self.state.set_pending(pr.key, False)
                self.state.set_reviewing(pr.key, True)
                try:
                    async with self._parallel:
                        await self._run_once(pr, next_reason)
                except Exception as exc:
                    logger.exception("review failed", extra={"pr": pr.key.lock_key})
                    self.state.set_error(pr.key, str(exc))
                finally:
                    self.state.set_reviewing(pr.key, False)
                current = self.state.get(pr.key)
                if current is None or not current.pending_retrigger:
                    break
                next_reason = "pending-retrigger"

    async def _run_once(self, pr: PullRequest, reason: str) -> None:
        state = self.state.upsert_pr(pr)
        head = await self.bitbucket.get_pr_head(pr.key)
        self.state.mark_dirty(pr.key, head)

        if state.last_reviewed_sha:
            await self.bitbucket.unapprove(pr.key)
            self.state.mark_unapproved(pr.key)

        configuration = self.load_review_config()
        reviewer = configuration.reviewer
        policy = configuration.policy
        current_pr = replace(pr, source_sha=head)
        repo_path = await self.git.prepare(current_pr, head)
        state = self.state.get(pr.key)
        assert state is not None
        if state.last_reviewed_sha:
            base_ref = state.last_reviewed_sha
            review_range = f"{state.last_reviewed_sha}..{head}"
        else:
            base_ref = f"origin/{pr.destination_branch}"
            merge_base = await self.git.merge_base(
                repo_path, pr.destination_branch, head
            )
            review_range = f"{merge_base}..{head}"

        result = await reviewer.review(
            repo_path,
            ReviewContext(
                key=pr.key,
                pull_request=current_pr,
                head_sha=head,
                base_ref=base_ref,
                review_range=review_range,
                reason=reason,
                is_rereview=state.last_reviewed_sha is not None,
            ),
        )

        latest_head = await self.bitbucket.get_pr_head(pr.key)
        if latest_head != head:
            self.state.mark_dirty(pr.key, latest_head)
            logger.info(
                "stale review discarded",
                extra={
                    "pr": pr.key.lock_key,
                    "reviewed_head": head,
                    "latest_head": latest_head,
                },
            )
            return

        approved = False
        if result.decision is Decision.APPROVE:
            if policy.comment_warnings:
                for issue in result.issues:
                    if issue.severity == "warning":
                        await self.bitbucket.post_issue(
                            pr.key, issue, policy.inline_comments
                        )
            if policy.comment_on_approve:
                await self.bitbucket.post_comment(
                    pr.key, f"**AI review · APPROVE**\n\n{result.summary}"
                )
            approved = await self.bitbucket.approve(pr.key)
        else:
            for issue in result.issues:
                if issue.severity == "blocking" or policy.comment_warnings:
                    await self.bitbucket.post_issue(
                        pr.key, issue, policy.inline_comments
                    )

        self.state.save_result(pr.key, head, result, reviewer.name, approved)
