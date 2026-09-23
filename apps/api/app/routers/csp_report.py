"""Endpoint the web app's CSP header (infra/web.Dockerfile) points at as its
``report-uri``: browsers POST a violation here instead of only console-logging
it, so a real deployment's policy drift is visible without asking every buyer
to open devtools.

Unauthenticated and cross-origin by nature (the browser sends this from
whatever origin loaded the page), so it does not accept a bearer token and
never touches tenant data -- it only logs and counts.
"""

from fastapi import APIRouter, Request

from app.logging import get_logger

router = APIRouter(tags=["security"], include_in_schema=False)


@router.post("/csp-report", status_code=204)
async def csp_report(request: Request) -> None:
    """Log and count one Content-Security-Policy violation report."""

    try:
        body: object = await request.json()
    except ValueError:
        body = None
    count = getattr(request.app.state, "csp_report_count", 0) + 1
    request.app.state.csp_report_count = count
    get_logger().warning("csp violation reported", report=body, report_count=count)


__all__ = ["router"]
