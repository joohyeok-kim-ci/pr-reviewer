from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.config import Settings
from app.models import PRKey, PullRequest
from app.reviewer_loader import ReviewPolicy

COMMENT_EVENTS = {"pullrequest:comment_created", "pullrequest:comment_updated"}


@dataclass(frozen=True, slots=True)
class EventAction:
    pull_request: PullRequest
    mark_head: str | None = None
    review_reason: str | None = None
    parent_comment_id: int | None = None
    is_my_reviewer: bool = False


def parse_pull_request(payload: dict[str, Any]) -> PullRequest:
    repository = payload["repository"]
    pr = payload["pullrequest"]
    source = pr["source"]
    destination = pr["destination"]
    workspace, repo_slug = repository["full_name"].split("/", 1)
    updated_on = pr.get("updated_on", "")
    updated_at = (
        datetime.fromisoformat(updated_on.replace("Z", "+00:00")).timestamp()
        if updated_on
        else 0.0
    )
    return PullRequest(
        key=PRKey(workspace=workspace, repo_slug=repo_slug, pr_id=int(pr["id"])),
        repo_uuid=repository.get("uuid", ""),
        author_account_id=pr["author"]["account_id"],
        source_sha=source["commit"]["hash"],
        source_branch=source["branch"]["name"],
        destination_branch=destination["branch"]["name"],
        clone_url=f"https://bitbucket.org/{workspace}/{repo_slug}.git",
        title=pr.get("title") or "",
        description=pr.get("description") or "",
        updated_at=updated_at,
    )


def route_event(
    event_type: str,
    payload: dict[str, Any],
    settings: Settings,
    policy: ReviewPolicy,
) -> EventAction | None:
    if "pullrequest" not in payload or "repository" not in payload:
        return None
    pr = parse_pull_request(payload)
    if pr.key.workspace not in settings.allowed_workspaces:
        return None
    if pr.author_account_id == settings.my_account_id:
        return None

    actor_id = payload.get("actor", {}).get("account_id", "")
    reviewers = payload["pullrequest"].get("reviewers", [])
    is_my_reviewer = any(
        reviewer.get("account_id") == settings.my_account_id for reviewer in reviewers
    )
    if event_type == "pullrequest:created":
        return EventAction(pr, mark_head=pr.source_sha, is_my_reviewer=is_my_reviewer)

    mark_head = pr.source_sha if event_type == "pullrequest:push" else None
    if event_type == "pullrequest:updated":
        return EventAction(pr, is_my_reviewer=is_my_reviewer)
    if event_type not in COMMENT_EVENTS:
        return (
            EventAction(pr, mark_head=mark_head, is_my_reviewer=is_my_reviewer)
            if mark_head
            else None
        )

    comment = payload.get("comment", {})
    raw = comment.get("content", {}).get("raw", "")
    if not isinstance(raw, str):
        raw = ""
    is_self = actor_id == settings.my_account_id
    if (
        policy.allow_manual_review
        and is_self
        and any(
            line.strip() == policy.manual_review_command for line in raw.splitlines()
        )
    ):
        return EventAction(
            pr,
            mark_head=mark_head,
            review_reason="manual",
            is_my_reviewer=is_my_reviewer,
        )
    if policy.review_on_my_mention and not is_self and settings.my_account_id in raw:
        return EventAction(
            pr,
            mark_head=mark_head,
            review_reason="mention",
            is_my_reviewer=is_my_reviewer,
        )
    parent = comment.get("parent", {})
    parent_id = parent.get("id")
    if (
        policy.review_on_reply_to_my_comment
        and not is_self
        and isinstance(parent_id, int)
    ):
        return EventAction(
            pr,
            mark_head=mark_head,
            parent_comment_id=parent_id,
            is_my_reviewer=is_my_reviewer,
        )
    return None


def fallback_event_key(event_type: str, payload: dict[str, Any]) -> str:
    repository = payload.get("repository", {})
    pr = payload.get("pullrequest", {})
    comment = payload.get("comment", {})
    source = pr.get("source", {})
    parts = [
        repository.get("uuid", repository.get("full_name", "")),
        str(pr.get("id", "")),
        event_type,
        str(comment.get("id", "")),
        source.get("commit", {}).get("hash", ""),
        payload.get("actor", {}).get("account_id", ""),
    ]
    stable = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(stable.encode()).hexdigest()
