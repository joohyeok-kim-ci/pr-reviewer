from __future__ import annotations

from pathlib import Path

from app.models import ReviewContext, ReviewResult
from app.reviewers.process import run_process


class ClaudeReviewer:
    name = "claude"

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
        command = ["claude", "-p"]
        if self.model:
            command.extend(["--model", self.model])
        command.extend(
            [
                "--output-format",
                "text",
                "--allowedTools",
                "Read,Glob,Grep,Bash(git diff:*),Bash(git log:*),Bash(git show:*)",
                "--disallowedTools",
                "Write,Edit,NotebookEdit,WebFetch,WebSearch",
                "--max-turns",
                "20",
            ]
        )
        stdout, _ = await run_process(
            command,
            cwd=repo_path,
            prompt=prompt,
            timeout=self.timeout,
        )
        return ReviewResult.from_json(stdout.strip())
