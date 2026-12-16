from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from src.modules.inventory.domain.cpp_calculator import (
    calculate_adjustment_valuation,
    calculate_consumption_valuation,
    calculate_purchase_cpp,
)
from src.modules.inventory.domain.enums import InventoryMovementType
from src.modules.inventory.domain.exceptions import InvalidInventoryOperationError
from src.modules.inventory.domain.value_objects import (
    UnitOfMeasure,
    normalize_item_name,
    normalize_notes,
    normalize_sku,
    parse_signed_quantity_delta,
    require_aware_datetime,
    require_non_negative_money,
)
from src.shared.kernel.value_objects import MoneyCOP, Quantity


@dataclass(frozen=True, slots=True)
class InventoryMovement:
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

    def __post_init__(self) -> None:
        if not isinstance(self.movement_type, InventoryMovementType):
            raise InvalidInventoryOperationError("Invalid movement_type")
        parsed_delta = parse_signed_quantity_delta(self.quantity_delta)
        object.__setattr__(self, "quantity_delta", parsed_delta)

        require_non_negative_money(self.unit_cost_cop, "unit_cost_cop")
        require_non_negative_money(self.total_cost_cop, "total_cost_cop")
        object.__setattr__(
            self,
            "total_cost_cop",
            MoneyCOP.from_total(self.total_cost_cop.amount),
        )

        if self.movement_type == InventoryMovementType.PURCHASE:
            if parsed_delta <= Decimal("0.0000"):
                raise InvalidInventoryOperationError(
                    "PURCHASE movement must have positive quantity_delta"
                )
            if self.target_lot_id is not None:
                raise InvalidInventoryOperationError(
                    "PURCHASE movement must not specify target_lot_id"
                )
        elif self.movement_type == InventoryMovementType.CONSUMPTION:
            if parsed_delta >= Decimal("0.0000"):
                raise InvalidInventoryOperationError(
                    "CONSUMPTION movement must have negative quantity_delta"
                )
            if self.target_lot_id is None:
                raise InvalidInventoryOperationError(
                    "CONSUMPTION movement requires target_lot_id"
                )
        elif (
            self.movement_type == InventoryMovementType.ADJUSTMENT
            and self.target_lot_id is not None
        ):
            raise InvalidInventoryOperationError(
                "ADJUSTMENT movement must not specify target_lot_id"
            )

        require_aware_datetime(self.occurred_at, "occurred_at")
        require_aware_datetime(self.created_at, "created_at")
        object.__setattr__(self, "notes", normalize_notes(self.notes))

    @property
    def quantity(self) -> Quantity:
        return Quantity(abs(self.quantity_delta))


@dataclass(frozen=True, slots=True)
class InventoryItem:
    id: UUID
    organization_id: UUID
    sku: str
    name: str
    unit_of_measure: UnitOfMeasure
    current_stock: Quantity
    avg_unit_cost_cop: MoneyCOP
    min_stock_alert: Quantity
    version: int
    created_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "sku", normalize_sku(self.sku))
        object.__setattr__(self, "name", normalize_item_name(self.name))
        if not isinstance(self.unit_of_measure, UnitOfMeasure):
            raise InvalidInventoryOperationError("unit_of_measure must be UnitOfMeasure")
        if not isinstance(self.current_stock, Quantity):
            raise InvalidInventoryOperationError("current_stock must be Quantity")
        require_non_negative_money(self.avg_unit_cost_cop, "avg_unit_cost_cop")
        if not isinstance(self.min_stock_alert, Quantity):
            raise InvalidInventoryOperationError("min_stock_alert must be Quantity")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise InvalidInventoryOperationError("version must be a positive integer")
        require_aware_datetime(self.created_at, "created_at")

    @property
    def is_low_stock(self) -> bool:
        return self.current_stock.value <= self.min_stock_alert.value

    @classmethod
    def create(
        cls,
        *,
        item_id: UUID,
        organization_id: UUID,
        sku: str,
        name: str,
        unit_of_measure: UnitOfMeasure,
        min_stock_alert: Quantity | None = None,
        created_at: datetime | None = None,
    ) -> "InventoryItem":
        return cls(
            id=item_id,
            organization_id=organization_id,
            sku=sku,
            name=name,
            unit_of_measure=unit_of_measure,
            current_stock=Quantity.zero(),
            avg_unit_cost_cop=MoneyCOP.zero(),
            min_stock_alert=min_stock_alert if min_stock_alert is not None else Quantity.zero(),
            version=1,
            created_at=created_at or datetime.now(UTC),
        )

    def record_purchase(
        self,
        *,
        movement_id: UUID,
        client_event_id: UUID,
        quantity: Quantity,
        unit_cost_cop: MoneyCOP,
        occurred_at: datetime,
        notes: str | None = None,
        created_at: datetime | None = None,
    ) -> tuple["InventoryItem", InventoryMovement]:
        valuation = calculate_purchase_cpp(
            current_stock=self.current_stock,
            current_avg_unit_cost=self.avg_unit_cost_cop,
            purchase_qty=quantity,
            purchase_unit_cost=unit_cost_cop,
        )
        updated_item = replace(
            self,
            current_stock=valuation.new_stock,
            avg_unit_cost_cop=valuation.new_avg_unit_cost,
            version=self.version + 1,
        )
        movement = InventoryMovement(
            id=movement_id,
            organization_id=self.organization_id,
            item_id=self.id,
            client_event_id=client_event_id,
            movement_type=InventoryMovementType.PURCHASE,
            quantity_delta=quantity.value,
            unit_cost_cop=unit_cost_cop,
            total_cost_cop=valuation.total_cost,
            target_lot_id=None,
            notes=notes,
            occurred_at=occurred_at,
            created_at=created_at or datetime.now(UTC),
        )
        return updated_item, movement

    def record_consumption(
        self,
        *,
        movement_id: UUID,
        client_event_id: UUID,
        quantity: Quantity,
        target_lot_id: UUID,
        occurred_at: datetime,
        notes: str | None = None,
        created_at: datetime | None = None,
    ) -> tuple["InventoryItem", InventoryMovement]:
        valuation = calculate_consumption_valuation(
            current_stock=self.current_stock,
            current_avg_unit_cost=self.avg_unit_cost_cop,
            consumed_qty=quantity,
        )
        updated_item = replace(
            self,
            current_stock=valuation.new_stock,
            version=self.version + 1,
        )
        movement = InventoryMovement(
            id=movement_id,
            organization_id=self.organization_id,
            item_id=self.id,
            client_event_id=client_event_id,
            movement_type=InventoryMovementType.CONSUMPTION,
            quantity_delta=-quantity.value,
            unit_cost_cop=valuation.unit_cost,
            total_cost_cop=valuation.total_cost,
            target_lot_id=target_lot_id,
            notes=notes,
            occurred_at=occurred_at,
            created_at=created_at or datetime.now(UTC),
        )
        return updated_item, movement

    def record_adjustment(
        self,
        *,
        movement_id: UUID,
        client_event_id: UUID,
        quantity_delta: Decimal,
        occurred_at: datetime,
        unit_cost_cop: MoneyCOP | None = None,
        notes: str | None = None,
        created_at: datetime | None = None,
    ) -> tuple["InventoryItem", InventoryMovement]:
        valuation = calculate_adjustment_valuation(
            current_stock=self.current_stock,
            current_avg_unit_cost=self.avg_unit_cost_cop,
            quantity_delta=quantity_delta,
            unit_cost_override=unit_cost_cop,
        )
        normalized_delta = parse_signed_quantity_delta(quantity_delta)
        updated_item = replace(
            self,
            current_stock=valuation.new_stock,
            avg_unit_cost_cop=valuation.new_avg_unit_cost,
            version=self.version + 1,
        )
        movement = InventoryMovement(
            id=movement_id,
            organization_id=self.organization_id,
            item_id=self.id,
            client_event_id=client_event_id,
            movement_type=InventoryMovementType.ADJUSTMENT,
            quantity_delta=normalized_delta,
            unit_cost_cop=valuation.unit_cost,
            total_cost_cop=valuation.total_cost,
            target_lot_id=None,
            notes=notes,
            occurred_at=occurred_at,
            created_at=created_at or datetime.now(UTC),
        )
        return updated_item, movement
