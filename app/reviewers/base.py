from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.models import ReviewContext, ReviewResult


class Reviewer(Protocol):
    name: str

    async def review(self, repo_path: Path, context: ReviewContext) -> ReviewResult: ...
