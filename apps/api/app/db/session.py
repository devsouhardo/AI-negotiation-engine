"""Async SQLAlchemy session dependency."""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.engine import get_engine
from app.db.guard import install_tenant_guard

SessionLocal = async_sessionmaker[AsyncSession](expire_on_commit=False)

# Every database entry point imports this module, so this is where the
# tenant-context guard gets attached to the SQLAlchemy engine.
install_tenant_guard()


async def get_session() -> AsyncIterator[AsyncSession]:
    """Yield one closed-after-use session without opening a transaction."""

    async with SessionLocal(bind=get_engine()) as session:
        yield session
