from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.models import PRKey, ReviewIssue


class BitbucketError(RuntimeError):
    pass


class BitbucketClient:
    def __init__(
        self,
        email: str,
        api_token: str,
        my_account_id: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.my_account_id = my_account_id
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url="https://api.bitbucket.org/2.0",
            auth=(email, api_token),
            headers={"Accept": "application/json"},
            timeout=30,
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _pr_path(self, key: PRKey) -> str:
        return f"/repositories/{key.workspace}/{key.repo_slug}/pullrequests/{key.pr_id}"

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        last_error: httpx.HTTPError | None = None
        retryable = method in {"GET", "DELETE"} or path.endswith("/approve")
        for attempt in range(3):
            try:
                response = await self._client.request(method, path, **kwargs)
                response.raise_for_status()
                return response
            except httpx.HTTPStatusError as exc:
                last_error = exc
                if not retryable or exc.response.status_code not in {
                    429,
                    500,
                    502,
                    503,
                    504,
                }:
                    break
                retry_after = exc.response.headers.get("retry-after", "")
                delay = (
                    min(float(retry_after), 10.0)
                    if retry_after.isdigit()
                    else 2**attempt
                )
            except httpx.TransportError as exc:
                last_error = exc
                if not retryable:
                    break
                delay = 2**attempt
            if attempt < 2:
                await asyncio.sleep(delay)
        raise BitbucketError(
            f"Bitbucket {method} {path} failed: {last_error}"
        ) from last_error

    async def get_pr(self, key: PRKey) -> dict[str, Any]:
        return (await self._request("GET", self._pr_path(key))).json()

    async def get_pr_head(self, key: PRKey) -> str:
        pr = await self.get_pr(key)
        head = pr["source"]["commit"]["hash"]
        if len(head) == 40:
            return head
        response = await self._request(
            "GET",
            f"/repositories/{key.workspace}/{key.repo_slug}/commit/{head}",
        )
        return response.json()["hash"]

    async def get_comment_author(self, key: PRKey, comment_id: int) -> str | None:
        response = await self._request(
            "GET", f"{self._pr_path(key)}/comments/{comment_id}"
        )
        return response.json().get("user", {}).get("account_id")

    async def is_approved_by_me(self, key: PRKey) -> bool:
        pr = await self.get_pr(key)
        return any(
            participant.get("approved") is True
            and participant.get("user", {}).get("account_id") == self.my_account_id
            for participant in pr.get("participants", [])
        )

    async def approve(self, key: PRKey) -> bool:
        if not await self.is_approved_by_me(key):
            await self._request("POST", f"{self._pr_path(key)}/approve")
            return True
        return False

    async def unapprove(self, key: PRKey) -> bool:
        if await self.is_approved_by_me(key):
            await self._request("DELETE", f"{self._pr_path(key)}/approve")
            return True
        return False

    async def post_comment(self, key: PRKey, message: str) -> None:
        await self._request(
            "POST",
            f"{self._pr_path(key)}/comments",
            json={"content": {"raw": message}},
        )

    async def post_issue(self, key: PRKey, issue: ReviewIssue, inline: bool) -> None:
        payload: dict[str, Any] = {"content": {"raw": self._format_issue(issue)}}
        if inline and issue.line is not None:
            payload["inline"] = {"path": issue.path, "to": issue.line}
        await self._request("POST", f"{self._pr_path(key)}/comments", json=payload)

    @staticmethod
    def _format_issue(issue: ReviewIssue) -> str:
        location = issue.path
        if issue.line is not None:
            location += f":{issue.line}"
        return f"**AI review · {issue.severity}** — `{location}`\n\n{issue.message}"
