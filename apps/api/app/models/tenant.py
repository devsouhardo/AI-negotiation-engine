"""Tenant, user and membership models: the tables everything else hangs off."""

import re
import secrets
from enum import StrEnum
from typing import Self
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Text, UniqueConstraint, false
from sqlalchemy.dialects.postgresql import CITEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin

_SLUG_PATTERN = re.compile(r"^[a-z0-9-]{3,40}$")


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:40].rstrip("-")


class Role(StrEnum):
    ADMIN = "admin"
    BUYER = "buyer"


class Tenant(TimestampMixin, Base):
    """A Better Auth organization. Not tenant-scoped: it is the tenant."""

    __tablename__ = "tenant"

    name: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    auth_org_id: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    ingest_key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)

    __table_args__ = (CheckConstraint(f"slug ~ '{_SLUG_PATTERN.pattern}'", name="valid_slug"),)

    @classmethod
    def new(cls, name: str, auth_org_id: str, slug: str | None = None) -> Self:
        """Build a tenant, deriving the slug from ``name`` unless given explicitly."""

        candidate = slug if slug is not None else _slugify(name)
        if not _SLUG_PATTERN.match(candidate):
            raise ValueError(f"invalid slug: {candidate!r}")
        return cls(
            name=name,
            slug=candidate,
            auth_org_id=auth_org_id,
            ingest_key=secrets.token_urlsafe(18),
        )


class AppUser(TimestampMixin, Base):
    """A Better Auth user. Not tenant-scoped: one user may belong to several tenants."""

    __tablename__ = "app_user"

    auth_user_id: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    email: Mapped[str] = mapped_column(CITEXT, nullable=False)
    name: Mapped[str | None] = mapped_column(Text)
    is_operator: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


class Membership(TenantMixin, TimestampMixin, Base):
    """A user's role within a tenant. The first RLS-protected table."""

    __tablename__ = "membership"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)

    user: Mapped["AppUser"] = relationship()

    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id"),
        CheckConstraint(
            f"role IN ({', '.join(repr(role.value) for role in Role)})",
            name="valid_role",
        ),
    )
