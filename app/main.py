from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response, status

from app.auth import BitbucketCredentials
from app.bitbucket import BitbucketClient
from app.config import Settings
from app.events import fallback_event_key, route_event
from app.git_workspace import GitWorkspaceManager
from app.review_service import ReviewService
from app.reviewer_loader import ReviewerLoader
from app.state import StateStore

logger = logging.getLogger(__name__)


def verify_signature(body: bytes, signature: str | None, secret: str) -> bool:
    if not signature or "=" not in signature:
        return False
    method, supplied = signature.split("=", 1)
    if method not in {"sha256", "sha384", "sha512"}:
        return False
    expected = hmac.new(secret.encode(), body, getattr(hashlib, method)).hexdigest()
    return hmac.compare_digest(supplied, expected)


def build_dependencies(
    settings: Settings,
) -> tuple[StateStore, BitbucketClient, ReviewService]:
    credentials = BitbucketCredentials.from_netrc(
        settings.bitbucket_netrc_path, settings.bitbucket_netrc_machine
    )
    state_store = StateStore(settings.database_path)
    bitbucket = BitbucketClient(
        credentials.login,
        credentials.token,
        settings.my_account_id,
    )
    git = GitWorkspaceManager(settings.workspace_root, credentials.token)
    reviewer_loader = ReviewerLoader(
        settings.reviewer_config_path,
        settings.prompt_path,
        settings.review_timeout_seconds,
    )
    return (
        state_store,
        bitbucket,
        ReviewService(settings, state_store, bitbucket, git, reviewer_loader.load),
    )


def create_app(
    settings: Settings | None = None,
    *,
    dependencies: tuple[StateStore, BitbucketClient, ReviewService] | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    state_store, bitbucket, review_service = dependencies or build_dependencies(
        resolved_settings
    )
    tasks: set[asyncio.Task[None]] = set()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await bitbucket.close()
        state_store.close()

    app = FastAPI(title="AI PR Reviewer", version="0.1.0", lifespan=lifespan)
    app.state.settings = resolved_settings
    app.state.state_store = state_store
    app.state.review_service = review_service
    app.state.tasks = tasks

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        try:
            reviewer = review_service.current_reviewer()
        except ValueError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {"status": "ok", "reviewer": reviewer}

    @app.post("/webhooks/bitbucket", status_code=status.HTTP_202_ACCEPTED)
    async def webhook(request: Request) -> Response:
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > resolved_settings.max_payload_bytes:
                    raise HTTPException(status_code=413, detail="payload too large")
            except ValueError as exc:
                raise HTTPException(
                    status_code=400, detail="invalid content-length"
                ) from exc
        body = await request.body()
        if len(body) > resolved_settings.max_payload_bytes:
            raise HTTPException(status_code=413, detail="payload too large")
        if not verify_signature(
            body,
            request.headers.get("x-hub-signature"),
            resolved_settings.webhook_secret,
        ):
            raise HTTPException(status_code=401, detail="invalid webhook signature")
        event_type = request.headers.get("x-event-key", "")
        try:
            payload: dict[str, Any] = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="invalid JSON payload") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="payload must be an object")

        try:
            policy = review_service.current_policy()
        except ValueError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        try:
            action = route_event(event_type, payload, resolved_settings, policy)
        except (KeyError, TypeError, ValueError):
            logger.warning(
                "ignored malformed Bitbucket event", extra={"event_type": event_type}
            )
            raise HTTPException(status_code=400, detail="invalid Bitbucket payload")
        if action is None:
            return Response(status_code=status.HTTP_202_ACCEPTED)

        reason = action.review_reason
        if action.parent_comment_id is not None:
            parent_author = await bitbucket.get_comment_author(
                action.pull_request.key, action.parent_comment_id
            )
            if parent_author == resolved_settings.my_account_id:
                reason = "reply-to-my-comment"
        event_key = request.headers.get("x-request-uuid") or fallback_event_key(
            event_type, payload
        )
        if not state_store.claim_event(
            event_key, resolved_settings.event_retention_days
        ):
            return Response(status_code=status.HTTP_202_ACCEPTED)
        state_store.upsert_pr(action.pull_request)
        if event_type in {"pullrequest:created", "pullrequest:updated"}:
            became_reviewer = state_store.update_reviewer_assignment(
                action.pull_request.key,
                action.is_my_reviewer,
                action.pull_request.updated_at,
            )
            if policy.review_on_reviewer_assigned and became_reviewer:
                reason = "reviewer-assigned"
        if action.mark_head:
            state_store.mark_dirty(action.pull_request.key, action.mark_head)
        if reason:
            task = asyncio.create_task(
                review_service.request_review(action.pull_request, reason),
                name=f"review:{action.pull_request.key.lock_key}",
            )
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        return Response(status_code=status.HTTP_202_ACCEPTED)

    return app
