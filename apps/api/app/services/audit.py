"""Write append-only audit records and safely snapshot mapped rows."""

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import cast
from uuid import UUID

from sqlalchemy import inspect as sqlalchemy_inspect
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.state import InstanceState

from app.auth.principal import Principal
from app.logging import job_id_var, request_id_var, tenant_id_var, user_id_var
from app.models.audit import AuditLog

type JSONPrimitive = bool | int | float | str | None
type JSONValue = JSONPrimitive | list[JSONValue] | dict[str, JSONValue]
type Actor = Principal | UUID

_SECRET_KEY_PARTS = ("token", "secret", "authorization")


def _reject_secret_key(key: str) -> None:
    lowered = key.lower()
    if any(part in lowered for part in _SECRET_KEY_PARTS):
        raise ValueError(f"secret-like key is not allowed in an audit snapshot: {key!r}")


def _safe_value(value: object) -> JSONValue:
    """Convert one value to JSON-compatible data without permitting secret keys."""

    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return _safe_value(value.value)
    if isinstance(value, Mapping):
        result: dict[str, JSONValue] = {}
        for key, nested in value.items():
            if not isinstance(key, str):
                raise TypeError("audit snapshot mapping keys must be strings")
            _reject_secret_key(key)
            result[key] = _safe_value(nested)
        return result
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_safe_value(item) for item in value]
    raise TypeError(f"audit snapshot cannot serialise {type(value).__name__}")


def snapshot(model: object) -> dict[str, JSONValue]:
    """Return a JSON-safe snapshot of a mapped row or mapping.

    SQLAlchemy's mapper columns are used rather than ``__dict__`` so internal
    state and relationship objects never enter the audit payload. Mapping
    inputs are supported for callers that already have business-field data.
    """

    if isinstance(model, Mapping):
        value = _safe_value(model)
    else:
        inspection = sqlalchemy_inspect(model, raiseerr=False)
        if not isinstance(inspection, InstanceState):
            raise TypeError("snapshot expects a SQLAlchemy mapped row or mapping")
        values = {
            attribute.key: getattr(model, attribute.key)
            for attribute in inspection.mapper.column_attrs
        }
        value = _safe_value(values)
    if not isinstance(value, dict):
        raise TypeError("audit snapshot must produce a dictionary")
    return value


def _context_uuid(value: str | None) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(value)
    except ValueError as exc:
        raise ValueError(f"audit context value is not a UUID: {value!r}") from exc


def _tenant_id(actor: Actor | None) -> UUID:
    tenant_id = _context_uuid(tenant_id_var.get())
    if tenant_id is not None:
        return tenant_id
    if isinstance(actor, Principal):
        return actor.tenant_id
    raise RuntimeError("audit() requires tenant context")


def _actor_values(actor: Actor | None) -> tuple[str, UUID | None]:
    if isinstance(actor, Principal):
        return "user", actor.user_id
    if isinstance(actor, UUID):
        return "agent", actor

    user_id = _context_uuid(user_id_var.get())
    if user_id is not None:
        return "user", user_id
    return "system", None


async def audit(  # noqa: PLR0913 -- public helper signature is the audit contract
    session: AsyncSession,
    *,
    action: str,
    entity_type: str,
    entity_id: UUID | None,
    before: dict[str, object] | None = None,
    after: dict[str, object] | None = None,
    actor: Actor | None = None,
    global_row: bool = False,
) -> AuditLog:
    """Add an audit row to the caller's current transaction.

    The row is intentionally not committed or flushed here. A failed caller
    transaction therefore rolls back its audit record together with the
    mutation it describes.

    ``global_row=True`` writes a row with ``tenant_id=None`` instead of
    resolving one from context or ``actor``, for events with no tenant of
    their own (a global job's failure). The caller must ensure no ambient
    tenant context is open, matching the RLS policy that permits this.
    """

    actor_type, actor_id = _actor_values(actor)
    job_id = _context_uuid(job_id_var.get())
    row = AuditLog.new(
        tenant_id=None if global_row else _tenant_id(actor),
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=None if before is None else cast("dict[str, object]", snapshot(before)),
        after=None if after is None else cast("dict[str, object]", snapshot(after)),
        request_id=request_id_var.get(),
        job_id=job_id,
    )
    session.add(row)
    return row


__all__ = ["Actor", "JSONValue", "audit", "snapshot"]
