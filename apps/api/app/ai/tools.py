"""The dispatch registry: which tools a model may request and which code may run them (#275).

This is the enforcement half of the matrix the activity screen shows from
``app.tools.permissions``. Only the seven model-facing calls exist here; a
human-only action (``create_po``, ``change_policy``, ``modify_contract``) has
no entry at all, so a model output naming one is denied by the generic
unknown-tool path, not by a stub it could still reach. ``allowed_callers``
names the control-plane module that is permitted to act on a request: the
model layer itself is never in that set, so a request that reaches
``dispatch`` from ``app.ai`` is denied even for a real tool.

``dispatch`` never runs anything. It records every request as an
``agent_action`` row (``allowed`` decided here, from this constant and the
caller, never from the payload) and the permitted ones are returned for the
caller to execute. A denial also writes an ``audit_log`` ``tool_denied`` row.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent import AgentAction, AgentRun
from app.services.audit import audit


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    allowed_callers: frozenset[str]
    mutates: bool


class ToolRequest(BaseModel):
    """One structured tool request as a model would emit it: data, not a call."""

    model_config = ConfigDict(extra="forbid")

    tool: str
    payload: dict[str, object] = Field(default_factory=dict)


def _spec(name: str, *callers: str, mutates: bool) -> ToolSpec:
    return ToolSpec(name, frozenset(callers), mutates)


TOOL_MATRIX: dict[str, ToolSpec] = {
    "extract_quote": _spec("extract_quote", "app.jobs.extract_quote", mutates=True),
    "classify_document": _spec("classify_document", "app.jobs.classify_document", mutates=True),
    "extract_contract": _spec("extract_contract", "app.jobs.extract_contract", mutates=True),
    "classify_reply": _spec("classify_reply", "app.jobs.classify_reply", mutates=True),
    "draft_ask": _spec("draft_ask", "app.services.negotiations", mutates=True),
    "search_evidence": _spec("search_evidence", "app.services.evidence", mutates=False),
    "send_supplier_message": _spec(
        "send_supplier_message", "app.services.negotiations", mutates=True
    ),
}

_DENIED_OUTPUT: dict[str, object] = {"error": "tool_not_permitted"}


def _denial_reason(request: ToolRequest, caller: str) -> str | None:
    spec = TOOL_MATRIX.get(request.tool)
    if spec is None:
        return "tool_not_permitted"
    if caller not in spec.allowed_callers:
        return "caller_not_permitted"
    return None


async def dispatch(
    session: AsyncSession,
    run_id: UUID,
    requests: Sequence[ToolRequest],
    *,
    caller: str,
) -> list[AgentAction]:
    """Record every request against ``run_id``; deny anything the matrix does not permit.

    ``caller`` is the module asking, supplied by the control plane, never by
    the model. The returned rows carry ``allowed``; a caller executes only
    the permitted ones.
    """

    run = await session.get(AgentRun, run_id)
    if run is None:
        raise LookupError(f"agent run {run_id} was not found")
    actions: list[AgentAction] = []
    for request in requests:
        reason = _denial_reason(request, caller)
        action = AgentAction(
            tenant_id=run.tenant_id,
            run_id=run.id,
            tool=request.tool,
            input=request.payload,
            output=None if reason is None else dict(_DENIED_OUTPUT),
            allowed=reason is None,
            reason=reason,
        )
        session.add(action)
        if reason is not None:
            await audit(
                session,
                action="tool_denied",
                entity_type="agent_run",
                entity_id=run.id,
                after=cast(
                    "dict[str, object]",
                    {"tool": request.tool, "caller": caller, "reason": reason},
                ),
                actor=run.id,
            )
        actions.append(action)
    await session.flush()
    return actions


__all__ = ["TOOL_MATRIX", "ToolRequest", "ToolSpec", "dispatch"]
