"""Database engine and session handling (SQLAlchemy 2.0 async + asyncpg)."""
from collections.abc import AsyncIterator

from sqlalchemy.pool import NullPool
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings


def make_engine(url: str | None = None) -> AsyncEngine:
    """Builds an async engine. Overridable so scripts and tests can target another database."""
    # Tests start a fresh event loop per test, and pooled asyncpg connections cannot move between loops.
    pool = {"poolclass": NullPool} if settings.NODE_ENV == "test" else {"pool_pre_ping": True}
    return create_async_engine(url or settings.async_database_url, **pool)


engine: AsyncEngine = make_engine()
SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


def rebind(url: str) -> None:
    """Points the shared engine and session factory at another database (used by tests)."""
    global engine, SessionFactory
    engine = make_engine(url)
    SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, committed on success and rolled back on error."""
    async with SessionFactory() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
