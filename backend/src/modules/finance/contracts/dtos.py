from dataclasses import dataclass
from uuid import UUID

from src.shared.kernel.value_objects import MoneyCOP


@dataclass(frozen=True, slots=True)
class LotCostSummaryDTO:
    organization_id: UUID
    lot_id: UUID
    direct_expenses: MoneyCOP
    allocated_capex: MoneyCOP
    total_cumulative_cost: MoneyCOP
