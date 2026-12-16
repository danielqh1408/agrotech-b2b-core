from datetime import date
from typing import Protocol, runtime_checkable
from uuid import UUID

from src.modules.finance.contracts.dtos import (
    LotCostSummaryDTO,
    LotFinancialSummarySnapshot,
)
from src.shared.kernel.value_objects import WeightKg


@runtime_checkable
class FinanceQueryPort(Protocol):
    async def get_lot_cost_summary(
        self,
        organization_id: UUID,
        lot_id: UUID,
    ) -> LotCostSummaryDTO | None:
        ...

    async def get_lot_financial_summary(
        self,
        organization_id: UUID,
        lot_id: UUID,
        *,
        as_of_date: date | None = None,
        target_sale_weight_kg: WeightKg | None = None,
    ) -> LotFinancialSummarySnapshot | None:
        ...
