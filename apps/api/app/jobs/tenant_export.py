"""Generate complete tenant archives in object storage."""

import asyncio
import hashlib
import io
import json
import zipfile
from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from pathlib import PurePosixPath
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.base import Base
from app.db.guard import current_tenant_id, exempt_tenant_tables, tenant_tables
from app.db.tenant import with_tenant
from app.integrations.storage import Storage
from app.jobs.registry import job
from app.models.document import Document
from app.models.tenant_export import TenantExport

EXPORT_DOWNLOAD_EXPIRY_SECONDS = 7 * 24 * 60 * 60
MAX_RAW_EXPORT_BYTES = 2 * 1024 * 1024 * 1024


def _safe_value(value: object) -> object:
    """Convert one database value into JSON-compatible data."""

    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return _safe_value(value.value)
    if isinstance(value, Mapping):
        result: dict[str, object] = {}
        for key, nested in value.items():
            if not isinstance(key, str):
                raise TypeError("export row mapping keys must be strings")
            result[key] = _safe_value(nested)
        return result
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_safe_value(item) for item in value]
    raise TypeError(f"export cannot serialise {type(value).__name__}")


def _json_line(row: Mapping[str, object]) -> bytes:
    """Encode one row using stable key ordering and a trailing newline."""

    return (json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _storage_from_settings() -> Storage:
    """Construct the synchronous storage client used by worker jobs."""

    settings = get_settings()
    endpoint = settings.STORAGE_ENDPOINT
    bucket = settings.STORAGE_BUCKET
    access_key = settings.STORAGE_ACCESS_KEY
    secret_key = settings.STORAGE_SECRET_KEY
    if endpoint is None or bucket is None or access_key is None or secret_key is None:
        raise RuntimeError("Storage settings are required: endpoint, bucket, access and secret key")
    return Storage(
        endpoint,
        bucket,
        access_key.get_secret_value(),
        secret_key.get_secret_value(),
    )


def _archive_key(tenant_id: UUID, created_at: datetime) -> str:
    timestamp = created_at.astimezone(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    return f"tenants/{tenant_id}/exports/{timestamp}.zip"


def _read_storage_object(storage: Storage, key: str) -> bytes:
    """Read one bounded-chunk object for inclusion in the archive."""

    return b"".join(storage.open_stream(key))


def _zip_archive(files: Mapping[str, bytes]) -> bytes:
    """Build an in-memory ZIP from already serialized archive members."""

    output = io.BytesIO()
    with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


def _tenant_table_names() -> tuple[str, ...]:
    """Return protected mapped tables, excluding intentional worker tables."""

    return tuple(sorted(tenant_tables() - exempt_tenant_tables()))


async def _run_export(  # noqa: PLR0915 -- generic table archive assembly is intentionally linear
    session: AsyncSession,
    tenant_id: UUID,
    export_id: UUID | None,
) -> None:
    export = await session.get(TenantExport, export_id) if export_id is not None else None
    if export is not None and export.tenant_id != tenant_id:
        raise ValueError("tenant export does not belong to job tenant")
    if export is None:
        export = TenantExport.new(tenant_id)
        session.add(export)
        await session.flush()

    export.status = "running"
    export.error = None
    await session.flush()

    try:
        files: dict[str, bytes] = {}
        row_counts: dict[str, int] = {}
        for table_name in _tenant_table_names():
            table = Base.metadata.tables[table_name]
            result = await session.execute(select(table).where(table.c.tenant_id == tenant_id))
            rows = [
                {column.name: _safe_value(row[column.name]) for column in table.columns}
                for row in result.mappings()
            ]
            content = b"".join(_json_line(cast("Mapping[str, object]", row)) for row in rows)
            filename = f"tables/{table_name}.jsonl"
            files[filename] = content
            row_counts[table_name] = len(rows)

        storage = _storage_from_settings()
        raw_files: list[dict[str, object]] = []
        raw_objects: list[tuple[str, str, int]] = []
        raw_total = 0
        raw_size_known = True
        result = await session.execute(
            select(Document.storage_key).where(Document.tenant_id == tenant_id)
        )
        for (storage_key,) in result:
            if not isinstance(storage_key, str):
                continue
            info = await asyncio.to_thread(storage.head, storage_key)
            if info is None:
                raw_size_known = False
                raw_files.append(
                    {"storage_key": storage_key, "included": False, "note": "object_not_found"}
                )
                continue
            raw_total += info.size
            raw_objects.append((storage_key, PurePosixPath(storage_key).name, info.size))

        include_raw = raw_size_known and raw_total < MAX_RAW_EXPORT_BYTES
        skip_reason = (
            "one or more raw files could not be found in storage"
            if not raw_size_known
            else "raw files exceed 2 GiB archive limit"
        )
        for index, (storage_key, filename, size) in enumerate(raw_objects):
            included = include_raw
            entry: dict[str, object] = {
                "storage_key": storage_key,
                "size": size,
                "included": included,
            }
            if included:
                member = f"raw/{index}-{filename or 'object'}"
                files[member] = await asyncio.to_thread(_read_storage_object, storage, storage_key)
                entry["archive_path"] = member
            else:
                entry["note"] = skip_reason
            raw_files.append(entry)

        manifest: dict[str, object] = {
            "tenant_id": str(tenant_id),
            "created_at": datetime.now(UTC).isoformat(),
            "row_counts": row_counts,
            "tables": {
                table_name: {
                    "path": f"tables/{table_name}.jsonl",
                    "row_count": row_counts[table_name],
                    "sha256": hashlib.sha256(files[f"tables/{table_name}.jsonl"]).hexdigest(),
                }
                for table_name in row_counts
            },
            "raw_files": raw_files,
        }
        manifest_bytes = (
            json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode("utf-8")
        files["manifest.json"] = manifest_bytes
        archive_bytes = _zip_archive(files)
        created_at = export.created_at or datetime.now(UTC)
        storage_key = _archive_key(tenant_id, created_at)
        await asyncio.to_thread(storage.put_bytes, storage_key, archive_bytes, "application/zip")

        export.status = "completed"
        export.storage_key = storage_key
        export.manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
        export.row_counts = row_counts
        await session.flush()
    except Exception as exc:
        export.status = "failed"
        export.error = str(exc)[:4096]
        await session.flush()


@job("tenant_export")
async def tenant_export(session: AsyncSession, payload: dict[str, object]) -> None:
    """Generate one tenant export; safe to invoke from the worker or directly."""

    raw_tenant_id = payload.get("tenant_id")
    if not isinstance(raw_tenant_id, str):
        raise ValueError("tenant export payload has no tenant_id")
    tenant_id = UUID(raw_tenant_id)
    raw_export_id = payload.get("export_id")
    export_id = UUID(raw_export_id) if isinstance(raw_export_id, str) else None
    open_tenant = current_tenant_id.get()
    if open_tenant is not None and open_tenant != tenant_id:
        raise ValueError("tenant export tenant does not match open tenant context")
    if open_tenant is None:
        async with with_tenant(session, tenant_id):
            await _run_export(session, tenant_id, export_id)
    else:
        await _run_export(session, tenant_id, export_id)


__all__ = [
    "EXPORT_DOWNLOAD_EXPIRY_SECONDS",
    "MAX_RAW_EXPORT_BYTES",
    "tenant_export",
]
