"""Typed request and response schemas for the approval engine."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.approval import ApprovalStatus
from app.models.negotiation import RiskTier
from app.schemas.subject_link import SubjectLink


class ApprovalRejectRequest(BaseModel):
    """A rejection always names why."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1)


class ApprovalApproveRequest(BaseModel):
    """An approval's note is optional, unlike a rejection's."""

    model_config = ConfigDict(extra="forbid")

    note: str | None = None


class ApprovalOut(BaseModel):
    """One approval row, with the display fields the queue needs."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    tenant_id: UUID
    subject_type: str
    subject_id: UUID
    risk_tier: RiskTier
    status: ApprovalStatus
    requested_by: UUID
    requested_by_name: str
    decided_by: UUID | None
    decided_by_name: str | None
    decided_at: datetime | None
    reason: str
    policy_result: dict[str, object]
    why_this_tier: list[str]
    subject_summary: str | None
    subject_link: SubjectLink | None
    # What approving does: send the drafted ask, or accept the supplier's counter (#785).
    action: Literal["send_ask", "accept_counter"]
    # An accept's start date for the agreed price; null for an ask.
    agreed_from: date | None
    allowed_actions: list[Literal["approve", "reject"]]
    created_at: datetime
    updated_at: datetime


__all__ = ["ApprovalApproveRequest", "ApprovalOut", "ApprovalRejectRequest"]
