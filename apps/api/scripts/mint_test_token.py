"""Mint a short-lived JWT for a seeded e2e account."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Final

import httpx

_DEFAULT_AUTH_BASE_URL: Final = "http://localhost:3001"
_DEFAULT_WEB_BASE_URL: Final = "http://localhost:5173"
_ROLE_ACCOUNTS: Final[dict[str, tuple[str, str]]] = {
    "admin": ("admin@harborfresh.test", "E2E_ADMIN_PASSWORD"),
    "buyer": ("buyer@harborfresh.test", "E2E_BUYER_PASSWORD"),
}


class MintTokenError(RuntimeError):
    """The auth service could not mint a token."""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Mint a JWT for a seeded APRON user")
    parser.add_argument("role", choices=sorted(_ROLE_ACCOUNTS), help="seeded user role")
    parser.add_argument(
        "--base-url",
        help="auth service origin; defaults to AUTH_BASE_URL or http://localhost:3001",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="per-request timeout in seconds (default: 10)",
    )
    return parser


def _required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise MintTokenError(f"missing {name}; load the APRON Doppler config first")
    return value


def _token_from_response(response: httpx.Response) -> str:
    try:
        payload: object = response.json()
    except ValueError as exc:
        raise MintTokenError("token endpoint returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise MintTokenError("token endpoint returned a JSON value instead of an object")
    token = payload.get("token")
    if not isinstance(token, str) or not token:
        raise MintTokenError("token endpoint response did not contain a token")
    return token


def main() -> int:
    args = _parser().parse_args()
    try:
        if args.timeout <= 0:
            raise MintTokenError("timeout must be greater than zero")

        email, password_name = _ROLE_ACCOUNTS[args.role]
        password = _required_env(password_name)
        base_url = (
            args.base_url or os.environ.get("AUTH_BASE_URL") or _DEFAULT_AUTH_BASE_URL
        ).rstrip("/")
        if not base_url:
            raise MintTokenError("auth service base URL must not be empty")
        origin = (os.environ.get("WEB_BASE_URL") or _DEFAULT_WEB_BASE_URL).rstrip("/")

        with httpx.Client(
            base_url=base_url, follow_redirects=False, timeout=args.timeout
        ) as client:
            try:
                sign_in = client.post(
                    "/api/auth/sign-in/email",
                    headers={"origin": origin},
                    json={"email": email, "password": password},
                )
            except httpx.HTTPError as exc:
                raise MintTokenError(f"auth sign-in request failed: {exc}") from exc
            if not sign_in.is_success:
                raise MintTokenError(
                    f"auth sign-in failed for {args.role} (HTTP {sign_in.status_code})"
                )

            try:
                token_response = client.get("/api/auth/token")
            except httpx.HTTPError as exc:
                raise MintTokenError(f"token request failed: {exc}") from exc
            if not token_response.is_success:
                raise MintTokenError(
                    f"auth token endpoint failed (HTTP {token_response.status_code})"
                )
            token = _token_from_response(token_response)
    except (MintTokenError, httpx.InvalidURL) as exc:
        print(f"mint_test_token: {exc}", file=sys.stderr)
        return 1

    print(token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
