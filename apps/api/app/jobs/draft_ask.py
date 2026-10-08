"""Job handler: draft a negotiation's next ask (#754).

``POST /negotiations/{id}/draft`` queues this instead of calling the model inside the
request. The worker runs it in the tenant's transaction; ``draft_ask`` holds no row
lock across the model call and checks the negotiation unchanged before it writes.
A model failure, or a negotiation that moved meanwhile, is left on the negotiation
as ``draft_error`` for the buyer to read rather than retried: the buyer drafts again.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.errors import ModelTimeout, ProviderError
from app.ai.provider import Provider
from app.auth.principal import Principal
from app.errors import AppError
from app.jobs.registry import job
from app.models.negotiation import Negotiation
from app.services import negotiations as negotiations_service


def _provider(session: AsyncSession) -> Provider:
    """Build the provider for the draft; a test seam. A buyer is watching it, so the
    request deadline applies, not the job one."""

    return Provider(session=session, call_kind="request")


def _reason(exc: Exception) -> str:
    if isinstance(exc, ModelTimeout):
        return "The model took too long to draft this ask. Draft again."
    if isinstance(exc, ProviderError):
        return "The model could not draft this ask. Draft again."
    return str(exc)


@job(negotiations_service.DRAFT_JOB)
async def draft_ask(session: AsyncSession, payload: dict[str, object]) -> None:
    """Write the requested draft, or the reason it could not be written."""

    negotiation = await session.get(Negotiation, UUID(str(payload["negotiation_id"])))
    requested_at = datetime.fromisoformat(str(payload["requested_at"]))
    if negotiation is None or negotiation.draft_requested_at != requested_at:
        return  # a newer request superseded this one, or the negotiation is gone
    try:
        await negotiations_service.draft_ask(
            session,
            negotiation,
            _provider(session),
            Principal.model_validate(payload["actor"]),
            buyer_name=str(payload["buyer_name"]),
            tenant_name=str(payload["tenant_name"]),
        )
    except (ProviderError, AppError) as exc:
        # draft_ask raises these before it writes anything, so the provider's
        # agent_run row is the only write and it stays.
        negotiation.draft_requested_at = None
        negotiation.draft_error = _reason(exc)
        await session.flush()


__all__ = ["draft_ask"]
