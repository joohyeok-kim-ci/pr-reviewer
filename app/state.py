from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.models import PRKey, PullRequest, ReviewResult


@dataclass(frozen=True, slots=True)
class PRState:
    key: PRKey
    repo_uuid: str
    author_account_id: str
    last_reviewed_sha: str | None
    current_head_sha: str
    dirty: bool
    last_decision: str | None
    approved_by_service: bool
    reviewer: str | None
    is_my_reviewer: bool
    reviewer_state_updated_at: float
    review_in_progress: bool
    pending_retrigger: bool
    last_error: str | None


class StateStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._initialize()

    def _initialize(self) -> None:
        with self._lock, self._connection:
            self._connection.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS pr_state (
                    workspace TEXT NOT NULL,
                    repo_slug TEXT NOT NULL,
                    repo_uuid TEXT NOT NULL,
                    pr_id INTEGER NOT NULL,
                    author_account_id TEXT NOT NULL,
                    last_reviewed_sha TEXT,
                    current_head_sha TEXT NOT NULL,
                    dirty INTEGER NOT NULL DEFAULT 1,
                    last_decision TEXT,
                    approved_by_service INTEGER NOT NULL DEFAULT 0,
                    reviewer TEXT,
                    is_my_reviewer INTEGER NOT NULL DEFAULT 0,
                    reviewer_state_updated_at REAL NOT NULL DEFAULT 0,
                    last_reviewed_at TEXT,
                    review_in_progress INTEGER NOT NULL DEFAULT 0,
                    pending_retrigger INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    PRIMARY KEY (workspace, repo_slug, pr_id)
                );
                CREATE TABLE IF NOT EXISTS processed_event (
                    event_key TEXT PRIMARY KEY,
                    processed_at TEXT NOT NULL
                );
                """
            )
            columns = {
                row["name"]
                for row in self._connection.execute("PRAGMA table_info(pr_state)")
            }
            if "is_my_reviewer" not in columns:
                self._connection.execute(
                    "ALTER TABLE pr_state ADD COLUMN is_my_reviewer "
                    "INTEGER NOT NULL DEFAULT 0"
                )
            if "reviewer_state_updated_at" not in columns:
                self._connection.execute(
                    "ALTER TABLE pr_state ADD COLUMN reviewer_state_updated_at "
                    "REAL NOT NULL DEFAULT 0"
                )
            self._connection.execute(
                "UPDATE pr_state SET review_in_progress = 0, pending_retrigger = 0"
            )

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def claim_event(self, event_key: str, retention_days: int) -> bool:
        now = datetime.now(UTC)
        cutoff = (now - timedelta(days=retention_days)).isoformat()
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM processed_event WHERE processed_at < ?", (cutoff,)
            )
            cursor = self._connection.execute(
                "INSERT OR IGNORE INTO processed_event(event_key, processed_at) "
                "VALUES (?, ?)",
                (event_key, now.isoformat()),
            )
            return cursor.rowcount == 1

    def upsert_pr(self, pr: PullRequest) -> PRState:
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO pr_state(
                    workspace, repo_slug, repo_uuid, pr_id, author_account_id,
                    current_head_sha, dirty
                ) VALUES (?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT(workspace, repo_slug, pr_id) DO UPDATE SET
                    repo_uuid = excluded.repo_uuid,
                    author_account_id = excluded.author_account_id
                """,
                (
                    pr.key.workspace,
                    pr.key.repo_slug,
                    pr.repo_uuid,
                    pr.key.pr_id,
                    pr.author_account_id,
                    pr.source_sha,
                ),
            )
        state = self.get(pr.key)
        assert state is not None
        return state

    def get(self, key: PRKey) -> PRState | None:
        with self._lock:
            row = self._connection.execute(
                """SELECT * FROM pr_state
                   WHERE workspace = ? AND repo_slug = ? AND pr_id = ?""",
                (key.workspace, key.repo_slug, key.pr_id),
            ).fetchone()
        if row is None:
            return None
        return PRState(
            key=key,
            repo_uuid=row["repo_uuid"],
            author_account_id=row["author_account_id"],
            last_reviewed_sha=row["last_reviewed_sha"],
            current_head_sha=row["current_head_sha"],
            dirty=bool(row["dirty"]),
            last_decision=row["last_decision"],
            approved_by_service=bool(row["approved_by_service"]),
            reviewer=row["reviewer"],
            is_my_reviewer=bool(row["is_my_reviewer"]),
            reviewer_state_updated_at=float(row["reviewer_state_updated_at"]),
            review_in_progress=bool(row["review_in_progress"]),
            pending_retrigger=bool(row["pending_retrigger"]),
            last_error=row["last_error"],
        )

    def update_reviewer_assignment(
        self, key: PRKey, assigned: bool, event_updated_at: float
    ) -> bool:
        with self._lock, self._connection:
            row = self._connection.execute(
                """SELECT is_my_reviewer, reviewer_state_updated_at FROM pr_state
                   WHERE workspace = ? AND repo_slug = ? AND pr_id = ?""",
                (key.workspace, key.repo_slug, key.pr_id),
            ).fetchone()
            if row is None:
                raise ValueError(
                    "PR state must exist before reviewer assignment update"
                )
            if event_updated_at < float(row["reviewer_state_updated_at"]):
                return False
            became_reviewer = not bool(row["is_my_reviewer"]) and assigned
            self._connection.execute(
                """UPDATE pr_state
                   SET is_my_reviewer = ?, reviewer_state_updated_at = ?
                   WHERE workspace = ? AND repo_slug = ? AND pr_id = ?""",
                (
                    int(assigned),
                    event_updated_at,
                    key.workspace,
                    key.repo_slug,
                    key.pr_id,
                ),
            )
            return became_reviewer

    def mark_dirty(self, key: PRKey, head_sha: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """UPDATE pr_state
                   SET current_head_sha = ?,
                       dirty = (last_reviewed_sha IS NULL OR last_reviewed_sha != ?)
                   WHERE workspace = ? AND repo_slug = ? AND pr_id = ?""",
                (head_sha, head_sha, key.workspace, key.repo_slug, key.pr_id),
            )

    def set_reviewing(self, key: PRKey, value: bool) -> None:
        self._update_flag(key, "review_in_progress", value)

    def set_pending(self, key: PRKey, value: bool) -> None:
        self._update_flag(key, "pending_retrigger", value)

    def mark_unapproved(self, key: PRKey) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """UPDATE pr_state SET approved_by_service = 0
                   WHERE workspace = ? AND repo_slug = ? AND pr_id = ?""",
                (key.workspace, key.repo_slug, key.pr_id),
            )

    def _update_flag(self, key: PRKey, field: str, value: bool) -> None:
        if field not in {"review_in_progress", "pending_retrigger"}:
            raise ValueError("invalid state flag")
        with self._lock, self._connection:
            self._connection.execute(
                f"UPDATE pr_state SET {field} = ? "
                "WHERE workspace = ? AND repo_slug = ? AND pr_id = ?",
                (int(value), key.workspace, key.repo_slug, key.pr_id),
            )

    def save_result(
        self,
        key: PRKey,
        head_sha: str,
        result: ReviewResult,
        reviewer: str,
        approved: bool,
    ) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """UPDATE pr_state SET
                       last_reviewed_sha = ?, current_head_sha = ?, dirty = 0,
                       last_decision = ?, approved_by_service = ?, reviewer = ?,
                       last_reviewed_at = ?, last_error = NULL
                   WHERE workspace = ? AND repo_slug = ? AND pr_id = ?""",
                (
                    head_sha,
                    head_sha,
                    result.decision.value,
                    int(approved),
                    reviewer,
                    datetime.now(UTC).isoformat(),
                    key.workspace,
                    key.repo_slug,
                    key.pr_id,
                ),
            )

    def set_error(self, key: PRKey, message: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """UPDATE pr_state SET last_error = ?, approved_by_service = 0
                   WHERE workspace = ? AND repo_slug = ? AND pr_id = ?""",
                (message[:2000], key.workspace, key.repo_slug, key.pr_id),
            )
