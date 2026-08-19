import sqlite3
from dataclasses import replace
from pathlib import Path

from app.models import Decision, PRKey, PullRequest, ReviewResult
from app.state import StateStore


def make_pr(sha: str = "a") -> PullRequest:
    return PullRequest(
        key=PRKey("team", "repo", 1),
        repo_uuid="repo-id",
        author_account_id="author",
        source_sha=sha,
        source_branch="feature",
        destination_branch="main",
        clone_url="https://example.test/repo.git",
    )


def test_state_tracks_reviewed_and_dirty_heads(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.db")
    pr = make_pr()
    store.upsert_pr(pr)
    result = ReviewResult(Decision.APPROVE, "ok", ())
    store.save_result(pr.key, "a", result, "codex", True)
    assert store.get(pr.key).dirty is False  # type: ignore[union-attr]

    store.mark_dirty(pr.key, "b")
    state = store.get(pr.key)
    assert state is not None
    assert state.dirty is True
    assert state.current_head_sha == "b"
    assert state.last_reviewed_sha == "a"
    store.close()


def test_event_claim_is_idempotent(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.db")
    assert store.claim_event("event-1", 7) is True
    assert store.claim_event("event-1", 7) is False
    store.close()


def test_reviewer_assignment_ignores_older_events(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.db")
    pull_request = make_pr()
    store.upsert_pr(pull_request)

    assert store.update_reviewer_assignment(pull_request.key, False, 200.0) is False
    assert store.update_reviewer_assignment(pull_request.key, True, 100.0) is False
    assert store.get(pull_request.key).is_my_reviewer is False  # type: ignore[union-attr]
    assert store.update_reviewer_assignment(pull_request.key, True, 300.0) is True
    assert store.get(pull_request.key).is_my_reviewer is True  # type: ignore[union-attr]
    store.close()


def test_existing_database_gets_reviewer_columns(tmp_path: Path) -> None:
    path = tmp_path / "state.db"
    connection = sqlite3.connect(path)
    connection.execute(
        """
        CREATE TABLE pr_state (
            workspace TEXT NOT NULL, repo_slug TEXT NOT NULL, repo_uuid TEXT NOT NULL,
            pr_id INTEGER NOT NULL, author_account_id TEXT NOT NULL,
            last_reviewed_sha TEXT, current_head_sha TEXT NOT NULL,
            dirty INTEGER NOT NULL DEFAULT 1, last_decision TEXT,
            approved_by_service INTEGER NOT NULL DEFAULT 0, reviewer TEXT,
            last_reviewed_at TEXT, review_in_progress INTEGER NOT NULL DEFAULT 0,
            pending_retrigger INTEGER NOT NULL DEFAULT 0, last_error TEXT,
            PRIMARY KEY (workspace, repo_slug, pr_id)
        )
        """
    )
    connection.close()

    store = StateStore(path)
    pull_request = replace(make_pr(), updated_at=100.0)
    store.upsert_pr(pull_request)

    assert store.update_reviewer_assignment(pull_request.key, True, 100.0) is True
    state = store.get(pull_request.key)
    assert state is not None and state.reviewer_state_updated_at == 100.0
    store.close()
