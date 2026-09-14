"""Run the post-deploy probes against an APRON API base URL."""

from __future__ import annotations

import argparse
import os
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from collections.abc import Mapping

_DEFAULT_TIMEOUT_SECONDS = 10.0
_DEFAULT_WORKER_THRESHOLD_SECONDS = 120


class SmokeError(RuntimeError):
    """A post-deploy probe did not meet its contract."""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Check a deployed APRON API")
    parser.add_argument(
        "base_url",
        nargs="?",
        help="API origin; defaults to SMOKE_BASE_URL or APP_BASE_URL",
    )
    parser.add_argument(
        "expected_sha",
        nargs="?",
        help="deployed commit SHA; defaults to EXPECTED_SHA or GIT_SHA",
    )
    parser.add_argument("--base-url", dest="base_url_option")
    parser.add_argument("--expected-sha", dest="expected_sha_option")
    parser.add_argument(
        "--metrics-token",
        default=os.environ.get("METRICS_TOKEN"),
        help="X-Metrics-Token value; defaults to METRICS_TOKEN",
    )
    parser.add_argument(
        "--worker-threshold",
        type=int,
        default=_DEFAULT_WORKER_THRESHOLD_SECONDS,
        help="maximum worker_last_seen_seconds (default: 120)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=_DEFAULT_TIMEOUT_SECONDS,
        help="per-request timeout in seconds (default: 10)",
    )
    return parser


def _json_object(response: httpx.Response, path: str) -> Mapping[str, object]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise SmokeError(f"{path}: response was not valid JSON") from exc
    if not isinstance(payload, dict):
        raise SmokeError(f"{path}: response JSON was not an object")
    return payload


def _get_json(
    client: httpx.Client,
    path: str,
    headers: Mapping[str, str] | None = None,
) -> Mapping[str, object]:
    try:
        response = client.get(path, headers=headers)
    except httpx.HTTPError as exc:
        raise SmokeError(f"{path}: request failed: {exc}") from exc
    if response.status_code != httpx.codes.OK:
        raise SmokeError(f"{path}: expected HTTP 200, got {response.status_code}")
    print(f"{path}: {response.status_code}")
    return _json_object(response, path)


def _reported_sha(payload: Mapping[str, object]) -> str:
    direct_sha = payload.get("sha")
    if isinstance(direct_sha, str) and direct_sha:
        return direct_sha

    # The current /version route exposes the distribution version, which the
    # API image builds as 0.1.0+<GIT_SHA>. Accept the explicit sha shape too so
    # this probe remains compatible if the route is simplified later.
    version = payload.get("version")
    if isinstance(version, str) and version:
        return version.rsplit("+", maxsplit=1)[-1]
    raise SmokeError("/version: response has no sha or version")


def _required(value: str | None, name: str) -> str:
    if value is None or not value.strip():
        raise SmokeError(f"{name} is required")
    return value


def main() -> int:
    args = _parser().parse_args()
    try:
        base_url = _required(
            args.base_url_option
            or args.base_url
            or os.environ.get("SMOKE_BASE_URL")
            or os.environ.get("APP_BASE_URL"),
            "API base URL (pass --base-url or set SMOKE_BASE_URL/APP_BASE_URL)",
        ).rstrip("/")
        expected_sha = _required(
            args.expected_sha_option
            or args.expected_sha
            or os.environ.get("EXPECTED_SHA")
            or os.environ.get("GIT_SHA"),
            "expected SHA (pass --expected-sha or set EXPECTED_SHA/GIT_SHA)",
        )
        if args.worker_threshold <= 0:
            raise SmokeError("worker threshold must be greater than zero")
        if args.timeout <= 0:
            raise SmokeError("timeout must be greater than zero")

        with httpx.Client(
            base_url=base_url,
            follow_redirects=False,
            timeout=args.timeout,
        ) as client:
            _get_json(client, "/healthz")
            _get_json(client, "/readyz")

            version_payload = _get_json(client, "/version")
            reported_sha = _reported_sha(version_payload)
            if reported_sha != expected_sha:
                raise SmokeError(f"/version: expected sha {expected_sha!r}, got {reported_sha!r}")
            print(f"/version: sha {reported_sha}")

            metrics_headers = (
                {"X-Metrics-Token": args.metrics_token} if args.metrics_token else None
            )
            metrics_payload = _get_json(client, "/metrics-lite", headers=metrics_headers)
            worker_last_seen = metrics_payload.get("worker_last_seen_seconds")
            if isinstance(worker_last_seen, bool) or not isinstance(worker_last_seen, int):
                raise SmokeError("/metrics-lite: worker_last_seen_seconds was not an integer")
            if worker_last_seen >= args.worker_threshold:
                raise SmokeError(
                    "/metrics-lite: worker_last_seen_seconds "
                    f"was {worker_last_seen}, expected < {args.worker_threshold}"
                )
            print(
                "/metrics-lite: worker_last_seen_seconds "
                f"{worker_last_seen} (< {args.worker_threshold})"
            )

            # TODO(#286): once the API exposes these routes, add authenticated
            # GET /me and GET /opportunities checks here. They intentionally do
            # not run today because neither endpoint exists in this codebase.
    except (httpx.InvalidURL, SmokeError) as exc:
        print(f"smoke failed: {exc}")
        return 1

    print("smoke passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
