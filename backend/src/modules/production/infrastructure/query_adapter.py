from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.production.application.dtos import (
    to_farm_snapshot,
    to_livestock_event_snapshot,
    to_lot_snapshot,
)
from src.modules.production.contracts.dtos import (
    FarmSnapshot,
    LivestockEventSnapshot,
    LotSnapshot,
)
from src.modules.production.domain.enums import LotStatus
from src.modules.production.infrastructure.repository import SqlAlchemyProductionUnitOfWork
from src.shared.database import TenantUnitOfWork


class SqlAlchemyProductionQueryAdapter:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._session_factory = session_factory

    def _open_uow(self, organization_id: UUID) -> SqlAlchemyProductionUnitOfWork:
        tenant_uow = TenantUnitOfWork(
            organization_id=organization_id,
            session_factory=self._session_factory,
        )
        return SqlAlchemyProductionUnitOfWork(tenant_uow)

    async def get_farm(
        self,
        organization_id: UUID,
        farm_id: UUID,
    ) -> FarmSnapshot | None:
        async with self._open_uow(organization_id) as uow:
            farm = await uow.farms.get_by_id(farm_id)
        return to_farm_snapshot(farm) if farm is not None else None

    async def list_farms(self, organization_id: UUID) -> list[FarmSnapshot]:
        async with self._open_uow(organization_id) as uow:
            farms = await uow.farms.list_all()
        return [to_farm_snapshot(farm) for farm in farms]

    async def get_lot(
        self,
        organization_id: UUID,
        lot_id: UUID,
    ) -> LotSnapshot | None:
        async with self._open_uow(organization_id) as uow:
            lot = await uow.lots.get_by_id(lot_id)
        return to_lot_snapshot(lot) if lot is not None else None

    async def list_active_lots(
        self,
        organization_id: UUID,
        *,
        farm_id: UUID | None = None,
    ) -> list[LotSnapshot]:
        async with self._open_uow(organization_id) as uow:
            lots = await uow.lots.list_filtered(
                farm_id=farm_id,
                status=LotStatus.ACTIVE,
            )
        return [to_lot_snapshot(lot) for lot in lots]

    async def list_lot_events(
        self,
        organization_id: UUID,
        lot_id: UUID,
    ) -> list[LivestockEventSnapshot]:
        async with self._open_uow(organization_id) as uow:
            events = await uow.events.list_by_lot_id(lot_id)
        return [to_livestock_event_snapshot(event) for event in events]
