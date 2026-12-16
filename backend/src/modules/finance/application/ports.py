from typing import Protocol
from uuid import UUID

from src.modules.finance.contracts.dtos import LotCostSummaryDTO


class LotExpenseRepositoryPort(Protocol):
    async def get_lot_cost_summary(
        self,
        organization_id: UUID,
        lot_id: UUID,
    ) -> LotCostSummaryDTO | None:
        ...
