from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from src.modules.inventory.contracts.dtos import (
    InventoryItemSnapshot,
    InventoryMovementSnapshot,
)
from src.modules.inventory.domain.entities import InventoryItem, InventoryMovement
from src.shared.kernel.value_objects import MoneyCOP, Quantity


@dataclass(frozen=True, slots=True)
class CreateInventoryItemCommand:
    sku: str
    name: str
    unit_of_measure: str
    min_stock_alert: Quantity | None = None


@dataclass(frozen=True, slots=True)
class ListInventoryItemsQuery:
    low_stock_only: bool = False


@dataclass(frozen=True, slots=True)
class RecordInventoryPurchaseCommand:
    item_id: UUID
    client_event_id: UUID
    quantity: Quantity
    unit_cost_cop: MoneyCOP
    occurred_at: datetime
    notes: str | None = None
    expected_version: int | None = None


@dataclass(frozen=True, slots=True)
class RecordInventoryConsumptionCommand:
    item_id: UUID
    client_event_id: UUID
    quantity: Quantity
    target_lot_id: UUID
    occurred_at: datetime
    notes: str | None = None
    expected_version: int | None = None


@dataclass(frozen=True, slots=True)
class RecordInventoryAdjustmentCommand:
    item_id: UUID
    client_event_id: UUID
    quantity_delta: Decimal
    occurred_at: datetime
    unit_cost_cop: MoneyCOP | None = None
    notes: str | None = None
    expected_version: int | None = None


@dataclass(frozen=True, slots=True)
class InventoryItemDetailResult:
    item: InventoryItemSnapshot
    movements: list[InventoryMovementSnapshot]


@dataclass(frozen=True, slots=True)
class RecordInventoryMovementResult:
    item: InventoryItemSnapshot
    movement: InventoryMovementSnapshot
    idempotent_replay: bool


def to_item_snapshot(item: InventoryItem) -> InventoryItemSnapshot:
    return InventoryItemSnapshot(
        id=item.id,
        organization_id=item.organization_id,
        sku=item.sku,
        name=item.name,
        unit_of_measure=item.unit_of_measure.value,
        current_stock=item.current_stock,
        avg_unit_cost_cop=item.avg_unit_cost_cop,
        min_stock_alert=item.min_stock_alert,
        is_low_stock=item.is_low_stock,
        version=item.version,
        created_at=item.created_at,
    )


def to_movement_snapshot(movement: InventoryMovement) -> InventoryMovementSnapshot:
    return InventoryMovementSnapshot(
        id=movement.id,
        organization_id=movement.organization_id,
        item_id=movement.item_id,
        client_event_id=movement.client_event_id,
        movement_type=movement.movement_type,
        quantity_delta=movement.quantity_delta,
        unit_cost_cop=movement.unit_cost_cop,
        total_cost_cop=movement.total_cost_cop,
        target_lot_id=movement.target_lot_id,
        notes=movement.notes,
        occurred_at=movement.occurred_at,
        created_at=movement.created_at,
    )
