from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.inventory.application.dtos import to_item_snapshot, to_movement_snapshot
from src.modules.inventory.contracts.dtos import (
    InventoryItemSnapshot,
    InventoryMovementSnapshot,
)
from src.modules.inventory.infrastructure.repository import SqlAlchemyInventoryUnitOfWork
from src.shared.database import TenantUnitOfWork


class SqlAlchemyInventoryQueryAdapter:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._session_factory = session_factory

    def _open_uow(self, organization_id: UUID) -> SqlAlchemyInventoryUnitOfWork:
        tenant_uow = TenantUnitOfWork(
            organization_id=organization_id,
            session_factory=self._session_factory,
        )
        return SqlAlchemyInventoryUnitOfWork(tenant_uow)

    async def get_item(
        self,
        organization_id: UUID,
        item_id: UUID,
    ) -> InventoryItemSnapshot | None:
        async with self._open_uow(organization_id) as uow:
            item = await uow.items.get_by_id(item_id)
        return to_item_snapshot(item) if item is not None else None

    async def list_items(
        self,
        organization_id: UUID,
        *,
        low_stock_only: bool = False,
    ) -> list[InventoryItemSnapshot]:
        async with self._open_uow(organization_id) as uow:
            items = await uow.items.list_all(low_stock_only=low_stock_only)
        return [to_item_snapshot(item) for item in items]

    async def list_item_movements(
        self,
        organization_id: UUID,
        item_id: UUID,
    ) -> list[InventoryMovementSnapshot]:
        async with self._open_uow(organization_id) as uow:
            movements = await uow.movements.list_by_item_id(item_id)
        return [to_movement_snapshot(movement) for movement in movements]
