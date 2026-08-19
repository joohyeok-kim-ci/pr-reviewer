from __future__ import annotations

import tempfile
from pathlib import Path

from app.models import ReviewContext, ReviewResult, write_result_schema
from app.reviewers.process import run_process


class CodexReviewer:
    name = "codex"

    def __init__(
        self, prompt_template: str, timeout: int, model: str | None = None
    ) -> None:
        self.prompt_template = prompt_template
        self.timeout = timeout
        self.model = model

    async def review(self, repo_path: Path, context: ReviewContext) -> ReviewResult:
        prompt = self.prompt_template.format(
            workspace=context.key.workspace,
            repo_slug=context.key.repo_slug,
            pr_id=context.key.pr_id,
            head_sha=context.head_sha,
            base_ref=context.base_ref,
            review_range=context.review_range,
            reason=context.reason,
            pr_title=context.pull_request.title,
            pr_description=context.pull_request.description,
        )
        with tempfile.TemporaryDirectory(prefix="ai-pr-review-") as temporary:
            temp = Path(temporary)
            schema_path = temp / "result-schema.json"
            result_path = temp / "result.json"
            write_result_schema(schema_path)
            command = ["codex", "--ask-for-approval", "never", "exec"]
            if self.model:
                command.extend(["--model", self.model])
            command.extend(
                [
                    "--sandbox",
                    "read-only",
                    "--output-schema",
                    str(schema_path),
                    "--output-last-message",
                    str(result_path),
                    "-",
                ]
            )
            await run_process(
                command,
                cwd=repo_path,
                prompt=prompt,
                timeout=self.timeout,
            )
            return ReviewResult.from_json(result_path.read_text(encoding="utf-8"))
