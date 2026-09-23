"""JWT verification against the auth service's cached JWKS."""

import asyncio
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Literal, NamedTuple

import httpx
import jwt
from pydantic import BaseModel, ConfigDict, ValidationError

from app.config import Settings, get_settings

if TYPE_CHECKING:
    from jwt.types import Options

_JWKS_CACHE_SECONDS = 10 * 60
_ALLOWED_ALGORITHM = "EdDSA"
VERIFIED_CLAIMS_SCOPE_KEY = "apron.verified_claims"


class Claims(BaseModel):
    """Claims emitted by Better Auth's JWT plugin."""

    model_config = ConfigDict(extra="ignore", strict=True)

    sub: str
    email: str
    name: str | None = None
    is_operator: bool
    org_id: str | None = None
    org_role: Literal["owner", "admin", "member"] | None = None
    iss: str
    aud: str | list[str] | None = None
    exp: int
    iat: int
    nbf: int | None = None


class RequestTokenVerification(NamedTuple):
    """Result already checked by outer middleware for this request's token."""

    token: str
    claims: Claims | None


class TokenVerificationError(ValueError):
    """Raised when an inbound token cannot be safely verified."""


class JwksCache:
    """Cache auth-service public keys and refresh after a key rotation."""

    def __init__(self, url: str, *, ttl_seconds: float = _JWKS_CACHE_SECONDS) -> None:
        self.url = url
        self.ttl_seconds = ttl_seconds
        self._keys: dict[str, jwt.PyJWK] | None = None
        self._fetched_at: float | None = None
        self._lock = asyncio.Lock()

    async def key(
        self,
        kid: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> jwt.PyJWK:
        """Return the key for ``kid``, refreshing at most once after a miss."""

        if self._is_expired():
            await self._refresh(transport=transport)

        keys = self._keys if self._keys is not None else {}
        key = keys.get(kid)
        if key is not None:
            return key

        # A missing kid can mean the auth service just rotated keys. One
        # forced refresh is enough to observe the new JWKS without allowing a
        # request to turn into an unbounded upstream fetch loop.
        await self._refresh(force=True, transport=transport)
        keys = self._keys if self._keys is not None else {}
        key = keys.get(kid)
        if key is None:
            raise TokenVerificationError("JWT key is not available")
        return key

    def _is_expired(self) -> bool:
        return (
            self._keys is None
            or self._fetched_at is None
            or (time.monotonic() - self._fetched_at >= self.ttl_seconds)
        )

    async def _refresh(
        self,
        *,
        force: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        async with self._lock:
            if not force and not self._is_expired():
                return
            async with httpx.AsyncClient(transport=transport, timeout=5.0) as client:
                response = await client.get(self.url)
                response.raise_for_status()
                payload = response.json()
            if not isinstance(payload, Mapping):
                raise TokenVerificationError("JWKS response is invalid")
            raw_keys = payload.get("keys")
            if not isinstance(raw_keys, list):
                raise TokenVerificationError("JWKS response is invalid")

            keys: dict[str, jwt.PyJWK] = {}
            for raw_key in raw_keys:
                if not isinstance(raw_key, dict):
                    continue
                kid = raw_key.get("kid")
                if not isinstance(kid, str) or raw_key.get("alg") != _ALLOWED_ALGORITHM:
                    continue
                try:
                    public_key = jwt.PyJWK.from_dict(raw_key)
                except jwt.PyJWTError:
                    continue
                if public_key.algorithm_name != _ALLOWED_ALGORITHM:
                    continue
                keys[kid] = public_key

            if not keys:
                raise TokenVerificationError("JWKS response has no EdDSA keys")
            self._keys = keys
            self._fetched_at = time.monotonic()


async def verify_token(
    token: str,
    *,
    settings: Settings | None = None,
    cache: JwksCache | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Claims:
    """Verify a bearer token's signature and registered auth claims."""

    resolved_settings = settings if settings is not None else get_settings()
    resolved_cache = cache if cache is not None else JwksCache(resolved_settings.AUTH_JWKS_URL)
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != _ALLOWED_ALGORITHM:
            raise TokenVerificationError("JWT algorithm is not allowed")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise TokenVerificationError("JWT key id is missing")
        key = await resolved_cache.key(kid, transport=transport)

        options: Options = {
            "require": ["exp", "iat", "iss", "sub", "email", "is_operator"],
            "verify_aud": resolved_settings.AUTH_AUDIENCE is not None,
        }
        payload = jwt.decode(
            token,
            key=key,
            algorithms=[_ALLOWED_ALGORITHM],
            issuer=resolved_settings.AUTH_ISSUER,
            audience=resolved_settings.AUTH_AUDIENCE,
            options=options,
        )
        return Claims.model_validate(payload)
    except (
        httpx.HTTPError,
        KeyError,
        TypeError,
        ValueError,
        jwt.PyJWTError,
        ValidationError,
    ) as exc:
        if isinstance(exc, TokenVerificationError):
            raise
        raise TokenVerificationError("JWT verification failed") from exc
