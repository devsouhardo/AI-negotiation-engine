"""Small S3-compatible object-storage client used by upload and ingestion flows."""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING, Annotated, cast
from uuid import UUID

import boto3  # type: ignore[import-untyped]
from botocore.config import Config as BotoConfig  # type: ignore[import-untyped]
from botocore.exceptions import (  # type: ignore[import-untyped]
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
    ReadTimeoutError,
)
from fastapi import Depends

from app.config import Settings, get_settings
from app.db.base import uuid7

if TYPE_CHECKING:
    from botocore.response import StreamingBody  # type: ignore[import-untyped]

MAX_UPLOAD_SIZE = 50 * 1024 * 1024
PRESIGN_EXPIRY_SECONDS = 900
STORAGE_CHUNK_SIZE = 64 * 1024
_NOT_FOUND_STATUS = 404
_PATH_SEPARATOR = re.compile(r"[\\/]+")
_RETRYABLE_ERROR_CODES = frozenset(
    {"ServiceUnavailable", "SlowDown", "RequestTimeout", "InternalError", "Throttling"}
)
_RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})


def is_retryable_storage_error(error: Exception) -> bool:
    """Whether a storage call that raised ``error`` is safe to retry.

    A timeout or connection failure never reached S3, so it is always safe to
    retry. A ``ClientError`` is retried only for a 5xx/429/408 response or a
    known transient error code; any other 4xx (missing bucket, bad signature,
    access denied) will fail identically on a retry and must not be retried.
    """

    if isinstance(error, ClientError):
        response = error.response
        status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        code = response.get("Error", {}).get("Code")
        return status in _RETRYABLE_STATUS_CODES or code in _RETRYABLE_ERROR_CODES
    return isinstance(
        error, (ConnectTimeoutError, ReadTimeoutError, EndpointConnectionError, TimeoutError)
    )


@dataclass(frozen=True)
class ObjectInfo:
    """Metadata returned by an object's HEAD request."""

    size: int
    mime: str | None
    etag: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)


def _safe_filename(filename: str) -> str:
    parts = [part for part in _PATH_SEPARATOR.split(filename) if part not in {"", ".", ".."}]
    normalized = "_".join(parts)
    cleaned = "".join(char for char in normalized if unicodedata.category(char) != "Cc")
    encoded = cleaned.encode("utf-8")[:120]
    safe = encoded.decode("utf-8", errors="ignore")
    return safe or "upload"


def build_storage_key(tenant_id: UUID, filename: str) -> str:
    """Build a tenant-scoped, path-safe key for one uploaded object."""

    return f"t/{tenant_id}/doc/{uuid7()}/{_safe_filename(filename)}"


class Storage:
    """Synchronous wrapper around the S3 API shared by MinIO and R2."""

    def __init__(self, endpoint: str, bucket: str, access_key: str, secret_key: str) -> None:
        self.bucket = bucket
        region = "auto" if "r2.cloudflarestorage.com" in endpoint else "us-east-1"
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            # This module's caller is the only retry layer (app.integrations.retry
            # .retry_async), so attempts stay countable: max_attempts=0 disables
            # botocore's own hidden retry-on-5xx/timeout behavior entirely.
            config=BotoConfig(signature_version="s3v4", retries={"max_attempts": 0}),
        )

    def presign_put(self, key: str, mime: str, max_size: int) -> str:
        """Return a presigned PUT URL bound to the type and exact content length."""

        return str(
            self._client.generate_presigned_url(
                "put_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": key,
                    "ContentType": mime,
                    "ContentLength": max_size,
                },
                ExpiresIn=PRESIGN_EXPIRY_SECONDS,
                HttpMethod="PUT",
            )
        )

    def presign_get(self, key: str, expires_in: int, disposition: str | None = None) -> str:
        """Return a presigned GET URL for an internal object.

        ``disposition`` ("inline" or "attachment") becomes the response's
        Content-Disposition, so a browser shows the file or saves it.
        """

        params = {"Bucket": self.bucket, "Key": key}
        if disposition is not None:
            params["ResponseContentDisposition"] = disposition
        return str(
            self._client.generate_presigned_url(
                "get_object",
                Params=params,
                ExpiresIn=expires_in,
                HttpMethod="GET",
            )
        )

    def list_prefix(self, prefix: str) -> Iterator[str]:
        """Yield every object key below ``prefix``, following S3 pages."""

        continuation_token: str | None = None
        while True:
            params: dict[str, object] = {"Bucket": self.bucket, "Prefix": prefix}
            if continuation_token is not None:
                params["ContinuationToken"] = continuation_token
            response = self._client.list_objects_v2(**params)
            for item in response.get("Contents", []):
                key = item.get("Key")
                if isinstance(key, str):
                    yield key
            if not response.get("IsTruncated"):
                return
            next_token = response.get("NextContinuationToken")
            if not isinstance(next_token, str) or not next_token:
                return
            continuation_token = next_token

    @property
    def boto_client(self) -> object:
        """The underlying boto3 client. Only for fault-injection tests."""

        return self._client

    def head(self, key: str) -> ObjectInfo | None:
        """Return object metadata or ``None`` when the object does not exist."""

        try:
            response = self._client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if code in {"404", "NoSuchKey", "NotFound"} or status == _NOT_FOUND_STATUS:
                return None
            raise
        return ObjectInfo(
            size=int(response["ContentLength"]),
            mime=response.get("ContentType"),
            etag=response.get("ETag"),
            metadata=dict(response.get("Metadata", {})),
        )

    def open_stream(self, key: str) -> Iterator[bytes]:
        """Yield one object in bounded chunks and close the response body."""

        response = self._client.get_object(Bucket=self.bucket, Key=key)
        body = cast("StreamingBody", response["Body"])
        try:
            yield from body.iter_chunks(chunk_size=STORAGE_CHUNK_SIZE)
        finally:
            body.close()

    def put_bytes(self, key: str, data: bytes, mime: str) -> None:
        """Write small internal objects such as raw email payloads."""

        self._client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=mime,
        )

    def delete(self, key: str) -> None:
        """Delete one object; S3 deletion is idempotent."""

        self._client.delete_object(Bucket=self.bucket, Key=key)


@lru_cache(maxsize=8)
def _storage_from_values(endpoint: str, bucket: str, access_key: str, secret_key: str) -> Storage:
    return Storage(endpoint, bucket, access_key, secret_key)


def get_storage(settings: Annotated[Settings, Depends(get_settings)]) -> Storage:
    """Return one cached client for the configured object-storage endpoint."""

    endpoint = settings.STORAGE_ENDPOINT
    bucket = settings.STORAGE_BUCKET
    access_key = settings.STORAGE_ACCESS_KEY
    secret_key = settings.STORAGE_SECRET_KEY
    if endpoint is None or bucket is None or access_key is None or secret_key is None:
        raise RuntimeError("Storage settings are required: endpoint, bucket, access and secret key")
    return _storage_from_values(
        endpoint,
        bucket,
        access_key.get_secret_value(),
        secret_key.get_secret_value(),
    )


__all__ = [
    "MAX_UPLOAD_SIZE",
    "PRESIGN_EXPIRY_SECONDS",
    "STORAGE_CHUNK_SIZE",
    "ObjectInfo",
    "Storage",
    "build_storage_key",
    "get_storage",
    "is_retryable_storage_error",
]
