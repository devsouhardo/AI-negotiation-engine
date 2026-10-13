"""AI activity and audit surface (#272): read-only, buyers and admins.

Nothing here is writable and nothing here carries prompt or document text:
an action's ``input``/``output`` JSON stays in the database, only the tool
name, the verdict and the reason leave.
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, selectinload
from sqlalchemy.sql import ColumnElement

from app.auth.principal import Principal, current_principal
from app.db.like import LIKE_ESCAPE, contains_pattern
from app.db.tenant import tenant_session
from app.errors import NotFound
from app.models.agent import AgentRun, BlockCode
from app.models.audit import AuditLog
from app.models.contract import Contract
from app.models.document import Document
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation
from app.models.opportunity import Opportunity
from app.models.supplier import Supplier
from app.models.tenant import AppUser
from app.schemas.base import QueryDatetime
from app.schemas.subject_link import SubjectLink
from app.services.subject_link import subject_link
from app.tools.permissions import JOB_TOOLS, TOOL_MATRIX

router = APIRouter(prefix="/activity", tags=["activity"])


class StepOut(BaseModel):
    """One step of a run in the order it started: the model call or a tool (#796)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["model", "tool"]
    # The job on the model step, the tool's name on a tool step.
    name: str
    started_at: datetime
    # Null when nothing was timed: a tool request only recorded, or a row from before #796.
    duration_ms: int | None
    allowed: bool
    reason: str | None
    # Set on the model step only.
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: Decimal | None


class RunOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    kind: str
    model: str
    prompt_name: str
    prompt_version: str
    status: str
    reason: str | None
    # Which safety check held a blocked run; null otherwise, or when no code was recorded.
    block_code: BlockCode | None
    subject_type: str | None
    subject_id: UUID | None
    # What a person calls the subject (a file name, a supplier and item), and for a
    # document how it arrived (upload, email, gmail, graph, csv); null when unknown (#794).
    subject_name: str | None
    subject_source: str | None
    subject_link: SubjectLink | None
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal | None
    duration_ms: int
    request_id: str
    created_at: datetime
    steps: list[StepOut]
    # What this run's job may use on its own, from the registry in code (JOB_TOOLS).
    allowed_tools: list[str]


class RunCounts(BaseModel):
    """Runs per result under the job and time filters, ignoring the result filter (#794)."""

    model_config = ConfigDict(extra="forbid")

    all: int
    ok: int
    blocked: int
    error: int


class RunPage(BaseModel):
    items: list[RunOut]
    total: int
    limit: int
    offset: int
    counts: RunCounts


class ActivityCounts(BaseModel):
    """Every run and every audit row the tenant has, for the screen's tab labels."""

    model_config = ConfigDict(extra="forbid")

    runs: int
    audit: int


class AuditOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    actor_type: str
    actor_id: UUID | None
    # A person's name (else email) on a user row; null on APRON's own rows (#794).
    actor_name: str | None = None
    action: str
    entity_type: str
    entity_id: UUID | None
    entity_name: str | None
    entity_link: SubjectLink | None
    before: dict[str, object] | None
    after: dict[str, object] | None
    request_id: str | None
    job_id: UUID | None
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditOut]
    total: int
    limit: int
    offset: int


class ToolRuleOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str
    agent_may_call: bool
    requires: str


# Audit snapshots of a document row carry its parsed text under ``meta``; the
# activity surface never shows document or prompt text, so these keys are
# dropped from every before/after diff before it leaves (golden rule 4).
_TEXT_KEYS = frozenset({"meta", "text", "body", "raw", "prompt"})


def _redact(value: object) -> object:
    if isinstance(value, dict):
        return {key: _redact(nested) for key, nested in value.items() if key not in _TEXT_KEYS}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


async def _entity_name(  # noqa: PLR0911 -- one branch per named entity type
    session: AsyncSession, entity_type: str, entity_id: UUID | None
) -> str | None:
    """What a person calls the audited row: a name, title or reference (#621)."""

    if entity_id is None:
        return None
    if entity_type == "supplier":
        supplier = await session.get(Supplier, entity_id)
        return None if supplier is None else supplier.name
    if entity_type in {"item", "canonical_item"}:
        item = await session.get(CanonicalItem, entity_id)
        return None if item is None else item.name
    if entity_type == "document":
        document = await session.get(Document, entity_id)
        return None if document is None else document.filename
    if entity_type == "contract":
        contract = await session.get(Contract, entity_id)
        return None if contract is None else contract.reference
    pair: Opportunity | Negotiation | None = None
    if entity_type == "opportunity":
        pair = await session.get(Opportunity, entity_id)
    elif entity_type == "negotiation":
        pair = await session.get(Negotiation, entity_id)
    if pair is None:
        return None
    supplier = await session.get(Supplier, pair.supplier_id)
    item = (
        None
        if pair.canonical_item_id is None
        else await session.get(CanonicalItem, pair.canonical_item_id)
    )
    names = [row.name for row in (supplier, item) if row is not None]
    return ", ".join(names) or None


async def _actor_name(session: AsyncSession, row: AuditLog) -> str | None:
    if row.actor_type != "user" or row.actor_id is None:
        return None
    user = await session.get(AppUser, row.actor_id)
    return None if user is None else user.name or user.email


async def _audit_out(session: AsyncSession, row: AuditLog) -> AuditOut:
    return AuditOut(
        id=row.id,
        actor_type=row.actor_type,
        actor_id=row.actor_id,
        actor_name=await _actor_name(session, row),
        action=row.action,
        entity_type=row.entity_type,
        entity_id=row.entity_id,
        entity_name=await _entity_name(session, row.entity_type, row.entity_id),
        entity_link=await subject_link(session, row.entity_type, row.entity_id),
        before=cast("dict[str, object] | None", _redact(row.before)),
        after=cast("dict[str, object] | None", _redact(row.after)),
        request_id=row.request_id,
        job_id=row.job_id,
        created_at=row.created_at,
    )


async def _subject_source(session: AsyncSession, run: AgentRun) -> str | None:
    if run.subject_type != "document" or run.subject_id is None:
        return None
    document = await session.get(Document, run.subject_id)
    return None if document is None else document.source


def _steps(run: AgentRun) -> list[StepOut]:
    """The model call and each tool by start; the model call first on a tie."""

    model = StepOut(
        kind="model",
        name=run.kind,
        started_at=run.started_at or run.created_at,
        duration_ms=run.duration_ms,
        allowed=True,
        reason=None,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        cost_usd=run.cost_usd,
    )
    tools = [
        StepOut(
            kind="tool",
            name=action.tool,
            started_at=action.created_at,
            duration_ms=action.duration_ms,
            allowed=action.allowed,
            reason=action.reason,
            input_tokens=None,
            output_tokens=None,
            cost_usd=None,
        )
        for action in sorted(run.actions, key=lambda a: (a.created_at, a.id))
    ]
    return sorted([model, *tools], key=lambda step: step.started_at)


async def _run_out(session: AsyncSession, run: AgentRun) -> RunOut:
    return RunOut(
        id=run.id,
        kind=run.kind,
        model=run.model,
        prompt_name=run.prompt_name,
        prompt_version=run.prompt_version,
        status=run.status,
        reason=run.error,
        block_code=cast("BlockCode | None", run.block_code),
        subject_type=run.subject_type,
        subject_id=run.subject_id,
        subject_name=(
            None
            if run.subject_type is None
            else await _entity_name(session, run.subject_type, run.subject_id)
        ),
        subject_source=await _subject_source(session, run),
        subject_link=await subject_link(session, run.subject_type, run.subject_id),
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        cost_usd=run.cost_usd,
        duration_ms=run.duration_ms,
        request_id=run.request_id,
        created_at=run.created_at,
        steps=_steps(run),
        allowed_tools=list(JOB_TOOLS.get(run.kind, ())),
    )


def _named(name: str) -> ColumnElement[bool] | None:
    """Audit rows whose record a person would find by this name (#796).

    The names ``_entity_name`` shows: a supplier or item name, a file name, a
    contract reference, and an opportunity or negotiation by either of its names.
    RLS keeps every lookup inside the tenant. None for blank text.
    """

    pattern = contains_pattern(name)
    if pattern is None:
        return None
    suppliers = select(Supplier.id).where(Supplier.name.ilike(pattern, escape=LIKE_ESCAPE))
    items = select(CanonicalItem.id).where(CanonicalItem.name.ilike(pattern, escape=LIKE_ESCAPE))
    by_type = {
        "supplier": suppliers,
        "item": items,
        "canonical_item": items,
        "document": select(Document.id).where(Document.filename.ilike(pattern, escape=LIKE_ESCAPE)),
        "contract": select(Contract.id).where(
            Contract.reference.ilike(pattern, escape=LIKE_ESCAPE)
        ),
        "opportunity": select(Opportunity.id).where(
            or_(Opportunity.supplier_id.in_(suppliers), Opportunity.canonical_item_id.in_(items))
        ),
        "negotiation": select(Negotiation.id).where(
            or_(Negotiation.supplier_id.in_(suppliers), Negotiation.canonical_item_id.in_(items))
        ),
    }
    return or_(
        *(
            and_(AuditLog.entity_type == entity_type, AuditLog.entity_id.in_(ids))
            for entity_type, ids in by_type.items()
        )
    )


def _window(
    column: InstrumentedAttribute[datetime], from_: datetime | None, to: datetime | None
) -> list[ColumnElement[bool]]:
    filters: list[ColumnElement[bool]] = []
    if from_ is not None:
        filters.append(column >= from_)
    if to is not None:
        filters.append(column <= to)
    return filters


@router.get("/runs", response_model=RunPage)
async def list_runs(  # noqa: PLR0913, PLR0917 -- list filters plus pagination
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    kind: Annotated[str | None, Query(pattern=r"^[^\x00]*$")] = None,
    status: Annotated[str | None, Query(pattern=r"^[^\x00]*$")] = None,
    from_: Annotated[QueryDatetime | None, Query(alias="from")] = None,
    to: QueryDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=9_223_372_036_854_775_807)] = 0,
) -> RunPage:
    """Agent runs with their actions, newest first; a blocked run carries its reason."""

    filters = [AgentRun.tenant_id == principal.tenant_id]
    if kind is not None:
        filters.append(AgentRun.kind.startswith(kind, autoescape=True))
    filters += _window(AgentRun.created_at, from_, to)
    by_status = dict(
        (
            await session.execute(
                select(AgentRun.status, func.count()).where(*filters).group_by(AgentRun.status)
            )
        )
        .tuples()
        .all()
    )
    counts = RunCounts(
        all=sum(by_status.values()),
        ok=by_status.get("ok", 0),
        blocked=by_status.get("blocked", 0),
        error=by_status.get("error", 0),
    )
    if status is not None:
        filters.append(AgentRun.status == status)
    total = counts.all if status is None else by_status.get(status, 0)
    runs = (
        await session.scalars(
            select(AgentRun)
            .options(selectinload(AgentRun.actions))
            .where(*filters)
            .order_by(AgentRun.created_at.desc(), AgentRun.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return RunPage(
        items=[await _run_out(session, run) for run in runs],
        total=total,
        limit=limit,
        offset=offset,
        counts=counts,
    )


@router.get("/counts", response_model=ActivityCounts)
async def activity_counts(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ActivityCounts:
    """How many runs and audit rows the tenant has, unfiltered, for the tab labels."""

    runs = await session.scalar(
        select(func.count()).select_from(AgentRun).where(AgentRun.tenant_id == principal.tenant_id)
    )
    audit = await session.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.tenant_id == principal.tenant_id)
    )
    return ActivityCounts(runs=int(runs or 0), audit=int(audit or 0))


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(
    run_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> RunOut:
    run = await session.scalar(
        select(AgentRun)
        .options(selectinload(AgentRun.actions))
        .where(AgentRun.id == run_id, AgentRun.tenant_id == principal.tenant_id)
    )
    if run is None:
        raise NotFound(f"Agent run {run_id} was not found")
    return await _run_out(session, run)


@router.get("/audit", response_model=AuditPage)
async def list_audit(  # noqa: PLR0913, PLR0917 -- list filters plus pagination
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    entity_type: Annotated[str | None, Query(pattern=r"^[^\x00]*$")] = None,
    entity_id: UUID | None = None,
    entity_name: Annotated[str | None, Query(pattern=r"^[^\x00]*$")] = None,
    action: Annotated[str | None, Query(pattern=r"^[^\x00]*$")] = None,
    from_: Annotated[QueryDatetime | None, Query(alias="from")] = None,
    to: QueryDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=9_223_372_036_854_775_807)] = 0,
) -> AuditPage:
    """The audit log newest first; ``entity_type`` and ``entity_id`` follow one entity,
    ``entity_name`` finds records by what a person calls them."""

    filters = [AuditLog.tenant_id == principal.tenant_id]
    if entity_type is not None:
        filters.append(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        filters.append(AuditLog.entity_id == entity_id)
    named = None if entity_name is None else _named(entity_name)
    if named is not None:
        filters.append(named)
    if action is not None:
        filters.append(AuditLog.action == action)
    filters += _window(AuditLog.created_at, from_, to)

    total = int(
        await session.scalar(select(func.count()).select_from(AuditLog).where(*filters)) or 0
    )
    rows = (
        await session.scalars(
            select(AuditLog)
            .where(*filters)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return AuditPage(
        items=[await _audit_out(session, row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/tools", response_model=list[ToolRuleOut])
async def list_tools(
    _: Annotated[Principal, Depends(current_principal)],
) -> list[ToolRuleOut]:
    """The permission matrix verbatim, in code order."""

    return [
        ToolRuleOut(tool=name, agent_may_call=rule.agent_may_call, requires=rule.requires)
        for name, rule in TOOL_MATRIX.items()
    ]


__all__ = ["router"]
