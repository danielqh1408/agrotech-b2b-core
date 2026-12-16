from types import TracebackType
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from src.shared.config import get_settings


class Base(DeclarativeBase):
    pass


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_direct_db_url() -> str:
    return get_settings().direct_db_url


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            get_settings().pooled_db_url,
            pool_pre_ping=True,
            connect_args={"statement_cache_size": 0},
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _session_factory


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


class TenantUnitOfWork:
    def __init__(
        self,
        organization_id: UUID,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        if not isinstance(organization_id, UUID):
            raise TypeError("organization_id must be a UUID instance")
        self._organization_id = organization_id
        self._session_factory = session_factory
        self._session: AsyncSession | None = None

    @property
    def organization_id(self) -> UUID:
        return self._organization_id

    async def __aenter__(self) -> AsyncSession:
        factory = self._session_factory or get_session_factory()
        session = factory()
        self._session = session
        await session.begin()
        await session.execute(
            text(f"SET LOCAL app.current_organization_id = '{self._organization_id}'")
        )
        return session

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if self._session is None:
            return
        try:
            if exc_type is None:
                await self._session.commit()
            else:
                await self._session.rollback()
        finally:
            await self._session.close()
            self._session = None
