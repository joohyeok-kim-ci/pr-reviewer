import json

import pytest

from app.models import Decision, ReviewResult


def test_review_result_accepts_approve_with_warning() -> None:
    result = ReviewResult.from_json(
        json.dumps(
            {
                "decision": "APPROVE",
                "summary": "safe",
                "issues": [
                    {
                        "severity": "warning",
                        "path": "app.py",
                        "line": 4,
                        "message": "consider a clearer name",
                    }
                ],
            }
        )
    )
    assert result.decision is Decision.APPROVE


@pytest.mark.parametrize(
    "payload",
    [
        {
            "decision": "APPROVE",
            "summary": "bad",
            "issues": [
                {"severity": "blocking", "path": "x", "line": 1, "message": "bug"}
            ],
        },
        {"decision": "REQUEST_CHANGES", "summary": "bad", "issues": []},
        {"decision": "MAYBE", "summary": "bad", "issues": []},
        {"decision": "APPROVE", "summary": "ok", "issues": [], "extra": True},
    ],
)
def test_review_result_rejects_unsafe_contracts(payload: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        ReviewResult.from_json(json.dumps(payload))
