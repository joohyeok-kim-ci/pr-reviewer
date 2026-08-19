from __future__ import annotations

import asyncio
import os
from pathlib import Path


class ReviewerExecutionError(RuntimeError):
    pass


def sanitized_environment() -> dict[str, str]:
    blocked = {
        "BITBUCKET_API_TOKEN",
        "BITBUCKET_EMAIL",
        "BITBUCKET_WEBHOOK_SECRET",
    }
    return {key: value for key, value in os.environ.items() if key not in blocked}


async def run_process(
    command: list[str],
    *,
    cwd: Path,
    prompt: str,
    timeout: int,
) -> tuple[str, str]:
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=cwd,
        env=sanitized_environment(),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(prompt.encode()), timeout=timeout
        )
    except TimeoutError as exc:
        process.kill()
        await process.wait()
        raise ReviewerExecutionError(
            f"reviewer timed out after {timeout} seconds"
        ) from exc
    decoded_stderr = stderr.decode(errors="replace")
    if process.returncode != 0:
        raise ReviewerExecutionError(
            f"reviewer exited with {process.returncode}: {decoded_stderr[-2000:]}"
        )
    return stdout.decode(errors="replace"), decoded_stderr
