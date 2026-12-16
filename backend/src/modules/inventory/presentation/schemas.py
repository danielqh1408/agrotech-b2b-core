from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictInt, field_validator

from src.modules.inventory.contracts.dtos import (
    InventoryItemSnapshot,
    InventoryMovementSnapshot,
)
from src.modules.inventory.domain.enums import InventoryMovementType


def _reject_float_and_bool_decimal(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("Binary float and boolean inputs are forbidden; provide a string or int")
    if not isinstance(value, (Decimal, int, str)):
        raise ValueError("Expected a decimal string, integer, or Decimal")
    if isinstance(value, str) and not value.strip():
        raise ValueError("Decimal string must not be empty")
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Invalid decimal format") from exc
    if not parsed.is_finite():
        raise ValueError("Decimal value must be finite")
    return parsed


StrictDecimal = Annotated[Decimal, BeforeValidator(_reject_float_and_bool_decimal)]


class CreateInventoryItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    unit_of_measure: str = Field(min_length=1, max_length=32)
    min_stock_alert: StrictDecimal = Field(default=Decimal("0.0000"), ge=Decimal("0"))


class InventoryItemResponse(BaseModel):
    id: UUID
    organization_id: UUID
    sku: str
    name: str
    unit_of_measure: str
    current_stock: Decimal
    avg_unit_cost_cop: Decimal
    min_stock_alert: Decimal
    is_low_stock: bool
    version: int
    created_at: datetime

    @classmethod
    def from_snapshot(cls, snapshot: InventoryItemSnapshot) -> "InventoryItemResponse":
        return cls(
            id=snapshot.id,
            organization_id=snapshot.organization_id,
            sku=snapshot.sku,
            name=snapshot.name,
            unit_of_measure=snapshot.unit_of_measure,
            current_stock=snapshot.current_stock.value,
            avg_unit_cost_cop=snapshot.avg_unit_cost_cop.amount,
            min_stock_alert=snapshot.min_stock_alert.value,
            is_low_stock=snapshot.is_low_stock,
            version=snapshot.version,
            created_at=snapshot.created_at,
        )


class RecordInventoryPurchaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_event_id: UUID
    quantity: StrictDecimal = Field(gt=Decimal("0"))
    unit_cost_cop: StrictDecimal = Field(ge=Decimal("0"))
    occurred_at: datetime
    notes: str | None = Field(default=None, max_length=2000)
    expected_version: StrictInt | None = Field(default=None, ge=1)


class RecordInventoryConsumptionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_event_id: UUID
    quantity: StrictDecimal = Field(gt=Decimal("0"))
    target_lot_id: UUID
    occurred_at: datetime
    notes: str | None = Field(default=None, max_length=2000)
    expected_version: StrictInt | None = Field(default=None, ge=1)


class RecordInventoryAdjustmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_event_id: UUID
    quantity_delta: StrictDecimal
    occurred_at: datetime
    unit_cost_cop: StrictDecimal | None = Field(default=None, ge=Decimal("0"))
    notes: str | None = Field(default=None, max_length=2000)
    expected_version: StrictInt | None = Field(default=None, ge=1)

    @field_validator("quantity_delta")
    @classmethod
    def validate_non_zero_delta(cls, value: Decimal) -> Decimal:
        if value == Decimal("0"):
            raise ValueError("quantity_delta must be non-zero")
        return value


class InventoryMovementResponse(BaseModel):
    id: UUID
    organization_id: UUID
    item_id: UUID
    client_event_id: UUID
    movement_type: InventoryMovementType
    quantity_delta: Decimal
    unit_cost_cop: Decimal
    total_cost_cop: Decimal
    target_lot_id: UUID | None
    notes: str | None
    occurred_at: datetime
    created_at: datetime

    @classmethod
    def from_snapshot(cls, snapshot: InventoryMovementSnapshot) -> "InventoryMovementResponse":
        return cls(
            id=snapshot.id,
            organization_id=snapshot.organization_id,
            item_id=snapshot.item_id,
            client_event_id=snapshot.client_event_id,
            movement_type=snapshot.movement_type,
            quantity_delta=snapshot.quantity_delta,
            unit_cost_cop=snapshot.unit_cost_cop.amount,
            total_cost_cop=snapshot.total_cost_cop.to_total_cop(),
            target_lot_id=snapshot.target_lot_id,
            notes=snapshot.notes,
            occurred_at=snapshot.occurred_at,
            created_at=snapshot.created_at,
        )


class InventoryItemDetailResponse(BaseModel):
    item: InventoryItemResponse
    movements: list[InventoryMovementResponse]


class RecordInventoryMovementResponse(BaseModel):
    item: InventoryItemResponse
    movement: InventoryMovementResponse
    idempotent_replay: bool
