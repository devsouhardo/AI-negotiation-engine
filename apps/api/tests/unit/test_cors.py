import httpx
import pytest
from app.config import Settings


@pytest.mark.asyncio
async def test_configured_web_origin_allowed(client: httpx.AsyncClient, settings: Settings) -> None:
    response = await client.get("/healthz", headers={"Origin": settings.WEB_BASE_URL})

    assert response.headers.get("access-control-allow-origin") == settings.WEB_BASE_URL


@pytest.mark.asyncio
async def test_unlisted_origin_not_echoed(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz", headers={"Origin": "http://evil.example"})

    assert "access-control-allow-origin" not in response.headers
