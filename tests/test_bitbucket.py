from __future__ import annotations

import httpx
import pytest

from app.bitbucket import BitbucketClient
from app.models import PRKey


@pytest.mark.asyncio
async def test_get_pr_head_resolves_abbreviated_hash() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/pullrequests/7"):
            return httpx.Response(
                200, json={"source": {"commit": {"hash": "ba67724db7ce"}}}
            )
        assert request.url.path.endswith("/commit/ba67724db7ce")
        return httpx.Response(
            200, json={"hash": "ba67724db7cecb91b52799b48f9ec207090a348f"}
        )

    client = httpx.AsyncClient(
        base_url="https://api.bitbucket.org/2.0",
        transport=httpx.MockTransport(handler),
    )
    bitbucket = BitbucketClient("email", "token", "me", client=client)

    head = await bitbucket.get_pr_head(PRKey("team", "repo", 7))

    assert head == "ba67724db7cecb91b52799b48f9ec207090a348f"
    await client.aclose()
