"""Shared polyfactory primitives for API tests."""

from typing import ClassVar, TypeVar
from uuid import UUID

from polyfactory.factories.sqlalchemy_factory import (
    SQLAlchemyFactory,
    SQLAlchemyPersistenceMethod,
)
from sqlalchemy.ext.asyncio import AsyncSession

ModelT = TypeVar("ModelT")


class BaseFactory(SQLAlchemyFactory[ModelT]):
    """Base SQLAlchemy factory; concrete factories provide their model and session."""

    __is_base_factory__ = True
    __async_session__: ClassVar[AsyncSession | None] = None
    __persistence_method__ = SQLAlchemyPersistenceMethod.FLUSH


class TenantIds:
    """Stable tenant ids for tests that exercise isolation boundaries."""

    first = UUID("00000000-0000-0000-0000-000000000001")
    second = UUID("00000000-0000-0000-0000-000000000002")

    @classmethod
    def pair(cls) -> tuple[UUID, UUID]:
        return cls.first, cls.second
