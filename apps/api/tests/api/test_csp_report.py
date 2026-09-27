"""The CSP violation report endpoint (infra/web.Dockerfile's report-uri)."""

import httpx
from fastapi import FastAPI


async def test_csp_report_accepts_violation_and_counts_it(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    payload = {
        "csp-report": {
            "document-uri": "https://web.example.test/",
            "violated-directive": "script-src",
            "blocked-uri": "https://evil.example",
        }
    }

    response = await client.post("/csp-report", json=payload)

    assert response.status_code == 204
    assert app.state.csp_report_count == 1


async def test_csp_report_counts_across_requests(client: httpx.AsyncClient, app: FastAPI) -> None:
    await client.post("/csp-report", json={})
    await client.post("/csp-report", json={})

    assert app.state.csp_report_count == 2


async def test_csp_report_not_in_openapi_schema(client: httpx.AsyncClient) -> None:
    response = await client.get("/openapi.json")

    assert "/csp-report" not in response.json()["paths"]


COVERS: list[str] = []
