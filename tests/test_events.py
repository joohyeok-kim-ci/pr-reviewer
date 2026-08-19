from __future__ import annotations

from copy import deepcopy

from app.config import Settings
from app.events import route_event
from app.reviewer_loader import ReviewPolicy

POLICY = ReviewPolicy()


def payload() -> dict:
    return {
        "actor": {"account_id": "teammate"},
        "repository": {
            "uuid": "{repo}",
            "full_name": "team/repo",
            "workspace": {"slug": "team"},
            "links": {
                "clone": [
                    {"name": "https", "href": "https://bitbucket.org/team/repo.git"}
                ]
            },
        },
        "pullrequest": {
            "id": 7,
            "title": "Add feature",
            "description": "Feature details",
            "author": {"account_id": "author"},
            "reviewers": [],
            "source": {"commit": {"hash": "abc"}, "branch": {"name": "feature"}},
            "destination": {"branch": {"name": "main"}},
        },
    }


def test_created_reports_current_reviewer_assignment(settings: Settings) -> None:
    event = payload()
    event["pullrequest"]["reviewers"] = [{"account_id": settings.my_account_id}]
    action = route_event("pullrequest:created", event, settings, POLICY)
    assert action is not None
    assert action.review_reason is None
    assert action.is_my_reviewer is True
    assert action.mark_head == "abc"
    assert action.pull_request.title == "Add feature"
    assert action.pull_request.description == "Feature details"


def test_updated_only_reports_reviewer_state(settings: Settings) -> None:
    action = route_event("pullrequest:updated", payload(), settings, POLICY)
    assert action is not None
    assert action.mark_head is None
    assert action.review_reason is None


def test_push_only_marks_dirty(settings: Settings) -> None:
    action = route_event("pullrequest:push", payload(), settings, POLICY)
    assert action is not None
    assert action.mark_head == "abc"
    assert action.review_reason is None


def test_mention_and_reply_are_detected(settings: Settings) -> None:
    mention = payload()
    mention["comment"] = {"id": 2, "content": {"raw": "@{my-account} please check"}}
    action = route_event("pullrequest:comment_created", mention, settings, POLICY)
    assert action is not None and action.review_reason == "mention"

    reply = payload()
    reply["comment"] = {"id": 3, "parent": {"id": 2}, "content": {"raw": "fixed"}}
    action = route_event("pullrequest:comment_created", reply, settings, POLICY)
    assert action is not None and action.parent_comment_id == 2


def test_self_authored_pr_is_ignored(settings: Settings) -> None:
    event = deepcopy(payload())
    event["pullrequest"]["author"]["account_id"] = settings.my_account_id
    assert route_event("pullrequest:created", event, settings, POLICY) is None


def test_only_owner_can_run_manual_command(settings: Settings) -> None:
    event = payload()
    event["comment"] = {"id": 2, "content": {"raw": "@review"}}
    assert route_event("pullrequest:comment_created", event, settings, POLICY) is None
    event["actor"]["account_id"] = settings.my_account_id
    action = route_event("pullrequest:comment_created", event, settings, POLICY)
    assert action is not None and action.review_reason == "manual"
