from __future__ import annotations

import hashlib
import hmac
import json

from fastapi.testclient import TestClient

from app.main import create_app
from app.reviewer_loader import ReviewPolicy
from app.state import StateStore


class FakeBitbucket:
    async def close(self) -> None:
        pass

    async def get_comment_author(self, key, comment_id):
        return "my-account"


class FakeReviewService:
    def __init__(self) -> None:
        self.requests = []

    async def request_review(self, pr, reason):
        self.requests.append((pr, reason))

    def current_policy(self) -> ReviewPolicy:
        return ReviewPolicy()


def signed_headers(body: bytes, request_id: str = "request-1") -> dict[str, str]:
    signature = hmac.new(b"secret", body, hashlib.sha256).hexdigest()
    return {
        "x-hub-signature": f"sha256={signature}",
        "x-event-key": "pullrequest:created",
        "x-request-uuid": request_id,
        "content-type": "application/json",
    }


def created_payload() -> dict:
    return {
        "actor": {"account_id": "author"},
        "repository": {
            "uuid": "{repo}",
            "slug": "repo",
            "full_name": "team/repo",
            "workspace": {"slug": "team"},
        },
        "pullrequest": {
            "id": 7,
            "author": {"account_id": "author"},
            "reviewers": [{"account_id": "my-account"}],
            "source": {"commit": {"hash": "head"}, "branch": {"name": "feature"}},
            "destination": {"branch": {"name": "main"}},
        },
    }


def test_webhook_checks_signature_and_deduplicates(settings) -> None:
    state = StateStore(settings.database_path)
    service = FakeReviewService()
    app = create_app(settings, dependencies=(state, FakeBitbucket(), service))  # type: ignore[arg-type]
    body = json.dumps(created_payload()).encode()
    with TestClient(app) as client:
        assert client.post("/webhooks/bitbucket", content=body).status_code == 401
        assert (
            client.post(
                "/webhooks/bitbucket", content=body, headers=signed_headers(body)
            ).status_code
            == 202
        )
        assert (
            client.post(
                "/webhooks/bitbucket", content=body, headers=signed_headers(body)
            ).status_code
            == 202
        )
    assert len(service.requests) == 1
    assert service.requests[0][1] == "reviewer-assigned"


def test_updated_triggers_only_on_reviewer_assignment_transition(settings) -> None:
    state = StateStore(settings.database_path)
    service = FakeReviewService()
    app = create_app(
        settings,
        dependencies=(state, FakeBitbucket(), service),  # type: ignore[arg-type]
    )
    initial = created_payload()
    initial["pullrequest"]["reviewers"] = []
    initial_body = json.dumps(initial).encode()
    assigned = created_payload()
    assigned_body = json.dumps(assigned).encode()
    with TestClient(app) as client:
        client.post(
            "/webhooks/bitbucket",
            content=initial_body,
            headers=signed_headers(initial_body, "request-1"),
        )
        updated_headers = signed_headers(assigned_body, "request-2")
        updated_headers["x-event-key"] = "pullrequest:updated"
        client.post(
            "/webhooks/bitbucket", content=assigned_body, headers=updated_headers
        )
        repeated_headers = signed_headers(assigned_body, "request-3")
        repeated_headers["x-event-key"] = "pullrequest:updated"
        client.post(
            "/webhooks/bitbucket", content=assigned_body, headers=repeated_headers
        )

    assert [reason for _, reason in service.requests] == ["reviewer-assigned"]
