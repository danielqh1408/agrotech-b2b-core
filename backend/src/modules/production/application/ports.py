from typing import Protocol
from uuid import UUID

from src.modules.production.contracts.dtos import LotSnapshotDTO


class ProductionLotRepositoryPort(Protocol):
    async def get_lot_snapshot(
        self,
        organization_id: UUID,
        lot_id: UUID,
    ) -> LotSnapshotDTO | None:
        ...
