from typing import Protocol, runtime_checkable
from uuid import UUID

from src.modules.production.contracts.dtos import (
    FarmSnapshot,
    LivestockEventSnapshot,
    LotSnapshot,
)


@runtime_checkable
class ProductionQueryPort(Protocol):
    async def get_farm(
        self,
        organization_id: UUID,
        farm_id: UUID,
    ) -> FarmSnapshot | None:
        ...

    async def list_farms(self, organization_id: UUID) -> list[FarmSnapshot]:
        ...

    async def get_lot(
        self,
        organization_id: UUID,
        lot_id: UUID,
    ) -> LotSnapshot | None:
        ...

    async def list_active_lots(
        self,
        organization_id: UUID,
        *,
        farm_id: UUID | None = None,
    ) -> list[LotSnapshot]:
        ...

    async def list_lot_events(
        self,
        organization_id: UUID,
        lot_id: UUID,
    ) -> list[LivestockEventSnapshot]:
        ...
