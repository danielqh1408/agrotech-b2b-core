from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from src.shared.kernel.value_objects import MoneyCOP, Quantity


@dataclass(frozen=True, slots=True)
class InventoryConsumptionPostedPayload:
    organization_id: UUID
    source_event_id: UUID
    item_id: UUID
    target_lot_id: UUID
    consumed_quantity: Quantity
    unit_cost: MoneyCOP
    total_cost: MoneyCOP
    occurred_at: datetime
