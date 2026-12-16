from dataclasses import dataclass
from uuid import UUID

from src.shared.kernel.value_objects import MoneyCOP, Quantity


@dataclass(frozen=True, slots=True)
class InventoryItemBalanceDTO:
    organization_id: UUID
    item_id: UUID
    sku: str
    name: str
    unit_of_measure: str
    current_stock: Quantity
    avg_unit_cost: MoneyCOP
    min_stock_alert: Quantity
    version: int
