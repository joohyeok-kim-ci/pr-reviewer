from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Settings:
    bitbucket_netrc_path: Path
    bitbucket_netrc_machine: str
    my_account_id: str
    webhook_secret: str
    allowed_workspaces: frozenset[str]
    database_path: Path = Path("data/state.db")
    workspace_root: Path = Path("workspaces")
    reviewer_config_path: Path = Path("config/config.json")
    prompt_path: Path = Path("config/review_prompt.md")
    review_timeout_seconds: int = 900
    max_parallel_reviews: int = 1
    max_payload_bytes: int = 1_000_000
    event_retention_days: int = 7

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if environ is None else environ
        required = {
            key: env.get(key, "").strip()
            for key in (
                "BITBUCKET_MY_ACCOUNT_ID",
                "BITBUCKET_WEBHOOK_SECRET",
                "ALLOWED_WORKSPACES",
            )
        }
        missing = [key for key, value in required.items() if not value]
        if missing:
            raise ValueError(f"missing required settings: {', '.join(missing)}")
        try:
            timeout = int(env.get("REVIEW_TIMEOUT_SECONDS", "900"))
            parallel = int(env.get("MAX_PARALLEL_REVIEWS", "1"))
            max_payload = int(env.get("MAX_PAYLOAD_BYTES", "1000000"))
            retention = int(env.get("EVENT_RETENTION_DAYS", "7"))
        except ValueError as exc:
            raise ValueError("numeric settings must be integers") from exc
        if min(timeout, parallel, max_payload, retention) < 1:
            raise ValueError("numeric settings must be positive")
        allowed = frozenset(
            item.strip()
            for item in required["ALLOWED_WORKSPACES"].split(",")
            if item.strip()
        )
        return cls(
            bitbucket_netrc_path=Path(env.get("BITBUCKET_NETRC_PATH", "~/.netrc")),
            bitbucket_netrc_machine=env.get(
                "BITBUCKET_NETRC_MACHINE", "api.bitbucket.org"
            ).strip(),
            my_account_id=required["BITBUCKET_MY_ACCOUNT_ID"],
            webhook_secret=required["BITBUCKET_WEBHOOK_SECRET"],
            allowed_workspaces=allowed,
            database_path=Path(env.get("DATABASE_PATH", "data/state.db")),
            workspace_root=Path(env.get("WORKSPACE_ROOT", "workspaces")),
            reviewer_config_path=Path(
                env.get("REVIEWER_CONFIG_PATH", "config/config.json")
            ),
            prompt_path=Path(env.get("REVIEW_PROMPT_PATH", "config/review_prompt.md")),
            review_timeout_seconds=timeout,
            max_parallel_reviews=parallel,
            max_payload_bytes=max_payload,
            event_retention_days=retention,
        )
