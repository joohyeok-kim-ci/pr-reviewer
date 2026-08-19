from __future__ import annotations

import asyncio
import base64
import os
import re
from pathlib import Path

from app.models import PullRequest


class GitError(RuntimeError):
    pass


class GitWorkspaceManager:
    def __init__(self, root: Path, api_token: str) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        auth = base64.b64encode(
            f"x-bitbucket-api-token-auth:{api_token}".encode()
        ).decode()
        self._git_env = {
            **os.environ,
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {auth}",
            "GIT_TERMINAL_PROMPT": "0",
        }

    async def prepare(self, pr: PullRequest, head_sha: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", pr.key.workspace) or not re.fullmatch(
            r"[A-Za-z0-9._-]+", pr.key.repo_slug
        ):
            raise GitError("unsafe workspace or repository slug")
        path = self.root / pr.key.workspace / pr.key.repo_slug
        if not (path / ".git").is_dir():
            path.parent.mkdir(parents=True, exist_ok=True)
            await self._run(
                "clone", "--no-checkout", pr.clone_url, str(path), cwd=self.root
            )
        await self._run(
            "fetch",
            "--force",
            "--prune",
            "origin",
            f"refs/heads/{pr.destination_branch}:refs/remotes/origin/{pr.destination_branch}",
            f"{head_sha}:refs/ai-review/head",
            cwd=path,
        )
        await self._run("checkout", "--force", "--detach", head_sha, cwd=path)
        await self._run("clean", "-fd", cwd=path)
        return path

    async def merge_base(
        self, path: Path, destination_branch: str, head_sha: str
    ) -> str:
        return (
            await self._run(
                "merge-base", f"origin/{destination_branch}", head_sha, cwd=path
            )
        ).strip()

    async def _run(self, *args: str, cwd: Path) -> str:
        process = await asyncio.create_subprocess_exec(
            "git",
            *args,
            cwd=cwd,
            env=self._git_env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        if process.returncode != 0:
            detail = stderr.decode(errors="replace").strip()
            raise GitError(f"git {' '.join(args[:2])} failed: {detail}")
        return stdout.decode(errors="replace")
