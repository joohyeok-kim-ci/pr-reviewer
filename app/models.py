from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any


class Decision(StrEnum):
    APPROVE = "APPROVE"
    REQUEST_CHANGES = "REQUEST_CHANGES"


@dataclass(frozen=True, slots=True)
class PRKey:
    workspace: str
    repo_slug: str
    pr_id: int

    @property
    def lock_key(self) -> str:
        return f"{self.workspace}/{self.repo_slug}#{self.pr_id}"


@dataclass(frozen=True, slots=True)
class PullRequest:
    key: PRKey
    repo_uuid: str
    author_account_id: str
    source_sha: str
    source_branch: str
    destination_branch: str
    clone_url: str
    title: str = ""
    description: str = ""
    updated_at: float = 0.0


@dataclass(frozen=True, slots=True)
class ReviewContext:
    key: PRKey
    pull_request: PullRequest
    head_sha: str
    base_ref: str
    review_range: str
    reason: str
    is_rereview: bool


@dataclass(frozen=True, slots=True)
class ReviewIssue:
    severity: str
    path: str
    line: int | None
    message: str

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> ReviewIssue:
        if not isinstance(value, dict) or set(value) != {
            "severity",
            "path",
            "line",
            "message",
        }:
            raise ValueError("issue has missing or unexpected fields")
        severity = value.get("severity")
        path = value.get("path")
        line = value.get("line")
        message = value.get("message")
        if severity not in {"blocking", "warning"}:
            raise ValueError("issue severity must be blocking or warning")
        if not isinstance(path, str) or not path:
            raise ValueError("issue path must be a non-empty string")
        if line is not None and (
            not isinstance(line, int) or isinstance(line, bool) or line < 1
        ):
            raise ValueError("issue line must be a positive integer or null")
        if not isinstance(message, str) or not message:
            raise ValueError("issue message must be a non-empty string")
        return cls(severity=severity, path=path, line=line, message=message)


@dataclass(frozen=True, slots=True)
class ReviewResult:
    decision: Decision
    summary: str
    issues: tuple[ReviewIssue, ...]

    @classmethod
    def from_json(cls, raw: str) -> ReviewResult:
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("reviewer output is not valid JSON") from exc
        if not isinstance(value, dict):
            raise ValueError("reviewer output must be a JSON object")
        if set(value) != {"decision", "summary", "issues"}:
            raise ValueError("reviewer output has missing or unexpected fields")
        try:
            decision = Decision(value.get("decision"))
        except ValueError as exc:
            raise ValueError("decision must be APPROVE or REQUEST_CHANGES") from exc
        summary = value.get("summary")
        issues = value.get("issues")
        if not isinstance(summary, str) or not summary:
            raise ValueError("summary must be a non-empty string")
        if not isinstance(issues, list):
            raise ValueError("issues must be an array")
        parsed = tuple(ReviewIssue.from_dict(issue) for issue in issues)
        if decision is Decision.REQUEST_CHANGES and not any(
            issue.severity == "blocking" for issue in parsed
        ):
            raise ValueError("REQUEST_CHANGES requires a blocking issue")
        if decision is Decision.APPROVE and any(
            issue.severity == "blocking" for issue in parsed
        ):
            raise ValueError("APPROVE cannot contain a blocking issue")
        return cls(decision=decision, summary=summary, issues=parsed)


REVIEW_RESULT_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["decision", "summary", "issues"],
    "properties": {
        "decision": {"enum": [decision.value for decision in Decision]},
        "summary": {"type": "string", "minLength": 1},
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["severity", "path", "line", "message"],
                "properties": {
                    "severity": {"enum": ["blocking", "warning"]},
                    "path": {"type": "string", "minLength": 1},
                    "line": {"type": ["integer", "null"], "minimum": 1},
                    "message": {"type": "string", "minLength": 1},
                },
            },
        },
    },
}


def write_result_schema(path: Path) -> None:
    path.write_text(json.dumps(REVIEW_RESULT_SCHEMA), encoding="utf-8")
