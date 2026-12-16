from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from src.modules.inventory.domain.enums import InventoryMovementType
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


@dataclass(frozen=True, slots=True)
class InventoryItemSnapshot:
    id: UUID
    organization_id: UUID
    sku: str
    name: str
    unit_of_measure: str
    current_stock: Quantity
    avg_unit_cost_cop: MoneyCOP
    min_stock_alert: Quantity
    is_low_stock: bool
    version: int
    created_at: datetime


@dataclass(frozen=True, slots=True)
class InventoryMovementSnapshot:
    id: UUID
    organization_id: UUID
    item_id: UUID
    client_event_id: UUID
    movement_type: InventoryMovementType
    quantity_delta: Decimal
    unit_cost_cop: MoneyCOP
    total_cost_cop: MoneyCOP
    target_lot_id: UUID | None
    notes: str | None
    occurred_at: datetime
    created_at: datetime
