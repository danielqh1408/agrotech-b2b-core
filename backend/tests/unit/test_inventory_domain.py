from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, cast
from uuid import uuid4

import pytest

from src.modules.inventory.contracts import (
    INVENTORY_CONSUMED_V1,
    InventoryConsumedV1,
)
from src.modules.inventory.domain import (
    InsufficientStockError,
    InvalidInventoryOperationError,
    InventoryItem,
    InventoryMovement,
    InventoryMovementType,
    UnitOfMeasure,
    calculate_adjustment_valuation,
    calculate_consumption_valuation,
    calculate_purchase_cpp,
    normalize_item_name,
    normalize_sku,
    parse_signed_quantity_delta,
)
from src.shared.kernel.events import DomainEvent
from src.shared.kernel.value_objects import MoneyCOP, Quantity


def test_unit_of_measure_and_normalizers() -> None:
    uom = UnitOfMeasure("  kg ")
    assert uom.value == "KG"
    assert normalize_sku("  sal-min-01 ") == "SAL-MIN-01"
    assert normalize_item_name("  Sal Mineralizada 8%  ") == "Sal Mineralizada 8%"

    with pytest.raises(InvalidInventoryOperationError):
        UnitOfMeasure("   ")
    with pytest.raises(InvalidInventoryOperationError):
        UnitOfMeasure("X" * 33)
    with pytest.raises(InvalidInventoryOperationError):
        normalize_sku("")
    with pytest.raises(InvalidInventoryOperationError):
        normalize_item_name("  ")


@pytest.mark.parametrize("bad_value", [1.5, True, False])
def test_parse_signed_quantity_delta_rejects_float_and_bool(bad_value: object) -> None:
    with pytest.raises(TypeError):
        parse_signed_quantity_delta(cast(Any, bad_value))


def test_parse_signed_quantity_delta_rejects_zero_and_non_finite() -> None:
    with pytest.raises(InvalidInventoryOperationError):
        parse_signed_quantity_delta(Decimal("0.0000"))
    with pytest.raises(ValueError):
        parse_signed_quantity_delta(Decimal("NaN"))
    with pytest.raises(ValueError):
        parse_signed_quantity_delta("   ")
    assert parse_signed_quantity_delta("-2.34565") == Decimal("-2.3457")


def test_cpp_purchase_from_zero_stock_and_weighted_average_precision() -> None:
    first = calculate_purchase_cpp(
        current_stock=Quantity.zero(),
        current_avg_unit_cost=MoneyCOP.zero(),
        purchase_qty=Quantity(Decimal("10.0000")),
        purchase_unit_cost=MoneyCOP(Decimal("2500.0000")),
    )
    assert first.new_stock == Quantity(Decimal("10.0000"))
    assert first.new_avg_unit_cost == MoneyCOP(Decimal("2500.0000"))
    assert first.total_cost == MoneyCOP.from_total(Decimal("25000.00"))

    second = calculate_purchase_cpp(
        current_stock=first.new_stock,
        current_avg_unit_cost=first.new_avg_unit_cost,
        purchase_qty=Quantity(Decimal("5.0000")),
        purchase_unit_cost=MoneyCOP(Decimal("3100.3333")),
    )
    assert second.new_stock == Quantity(Decimal("15.0000"))
    assert second.new_avg_unit_cost == MoneyCOP(Decimal("2700.1111"))
    assert second.total_cost == MoneyCOP.from_total(Decimal("15501.67"))
    assert second.total_cost.to_total_cop() == Decimal("15501.67")


def test_cpp_zero_cost_purchase_allowed() -> None:
    res = calculate_purchase_cpp(
        current_stock=Quantity(Decimal("10.0000")),
        current_avg_unit_cost=MoneyCOP(Decimal("1000.0000")),
        purchase_qty=Quantity(Decimal("10.0000")),
        purchase_unit_cost=MoneyCOP.zero(),
    )
    assert res.new_stock == Quantity(Decimal("20.0000"))
    assert res.new_avg_unit_cost == MoneyCOP(Decimal("500.0000"))
    assert res.total_cost == MoneyCOP.zero()


def test_consumption_valuation_exact_zero_and_insufficient_stock() -> None:
    res = calculate_consumption_valuation(
        current_stock=Quantity(Decimal("12.5000")),
        current_avg_unit_cost=MoneyCOP(Decimal("1234.5678")),
        consumed_qty=Quantity(Decimal("12.5000")),
    )
    assert res.new_stock == Quantity.zero()
    assert res.unit_cost == MoneyCOP(Decimal("1234.5678"))
    assert res.total_cost.to_total_cop() == Decimal("15432.10")

    with pytest.raises(InsufficientStockError):
        calculate_consumption_valuation(
            current_stock=Quantity(Decimal("5.0000")),
            current_avg_unit_cost=MoneyCOP(Decimal("1000.0000")),
            consumed_qty=Quantity(Decimal("5.0001")),
        )


def test_adjustment_valuation_positive_negative_and_override_rules() -> None:
    neg = calculate_adjustment_valuation(
        current_stock=Quantity(Decimal("10.0000")),
        current_avg_unit_cost=MoneyCOP(Decimal("1500.0000")),
        quantity_delta=Decimal("-4.0000"),
    )
    assert neg.new_stock == Quantity(Decimal("6.0000"))
    assert neg.new_avg_unit_cost == MoneyCOP(Decimal("1500.0000"))
    assert neg.unit_cost == MoneyCOP(Decimal("1500.0000"))
    assert neg.total_cost.to_total_cop() == Decimal("6000.00")

    pos_zero = calculate_adjustment_valuation(
        current_stock=Quantity.zero(),
        current_avg_unit_cost=MoneyCOP.zero(),
        quantity_delta=Decimal("3.0000"),
        unit_cost_override=MoneyCOP(Decimal("2200.0000")),
    )
    assert pos_zero.new_stock == Quantity(Decimal("3.0000"))
    assert pos_zero.new_avg_unit_cost == MoneyCOP(Decimal("2200.0000"))
    assert pos_zero.total_cost.to_total_cop() == Decimal("6600.00")

    with pytest.raises(InsufficientStockError):
        calculate_adjustment_valuation(
            current_stock=Quantity(Decimal("2.0000")),
            current_avg_unit_cost=MoneyCOP(Decimal("1000.0000")),
            quantity_delta=Decimal("-2.5000"),
        )

    with pytest.raises(InvalidInventoryOperationError):
        calculate_adjustment_valuation(
            current_stock=Quantity(Decimal("5.0000")),
            current_avg_unit_cost=MoneyCOP(Decimal("1000.0000")),
            quantity_delta=Decimal("-1.0000"),
            unit_cost_override=MoneyCOP(Decimal("500.0000")),
        )


def test_inventory_item_lifecycle_and_low_stock_flag() -> None:
    org_id = uuid4()
    item_id = uuid4()
    lot_id = uuid4()
    now = datetime(2026, 12, 15, 14, 0, tzinfo=UTC)

    item = InventoryItem.create(
        item_id=item_id,
        organization_id=org_id,
        sku="sal-8",
        name="Sal Mineralizada",
        unit_of_measure=UnitOfMeasure("kg"),
        min_stock_alert=Quantity(Decimal("20.0000")),
        created_at=now,
    )
    assert item.is_low_stock is True
    assert item.version == 1

    item_after_purchase, purchase_mov = item.record_purchase(
        movement_id=uuid4(),
        client_event_id=uuid4(),
        quantity=Quantity(Decimal("50.0000")),
        unit_cost_cop=MoneyCOP(Decimal("2000.0000")),
        occurred_at=now,
        notes="Lote inicial",
    )
    assert item_after_purchase.current_stock == Quantity(Decimal("50.0000"))
    assert item_after_purchase.avg_unit_cost_cop == MoneyCOP(Decimal("2000.0000"))
    assert item_after_purchase.is_low_stock is False
    assert item_after_purchase.version == 2
    assert purchase_mov.movement_type == InventoryMovementType.PURCHASE

    item_after_consume, consume_mov = item_after_purchase.record_consumption(
        movement_id=uuid4(),
        client_event_id=uuid4(),
        quantity=Quantity(Decimal("30.0000")),
        target_lot_id=lot_id,
        occurred_at=now,
    )
    assert item_after_consume.current_stock == Quantity(Decimal("20.0000"))
    assert item_after_consume.avg_unit_cost_cop == MoneyCOP(Decimal("2000.0000"))
    assert item_after_consume.is_low_stock is True
    assert item_after_consume.version == 3
    assert consume_mov.quantity_delta == Decimal("-30.0000")
    assert consume_mov.quantity == Quantity(Decimal("30.0000"))
    assert consume_mov.target_lot_id == lot_id

    item_zero, _ = item_after_consume.record_consumption(
        movement_id=uuid4(),
        client_event_id=uuid4(),
        quantity=Quantity(Decimal("20.0000")),
        target_lot_id=lot_id,
        occurred_at=now,
    )
    assert item_zero.current_stock == Quantity.zero()
    assert item_zero.avg_unit_cost_cop == MoneyCOP(Decimal("2000.0000"))
    assert item_zero.is_low_stock is True


def test_inventory_movement_invariants() -> None:
    now = datetime(2026, 12, 15, 14, 0, tzinfo=UTC)
    with pytest.raises(InvalidInventoryOperationError):
        InventoryMovement(
            id=uuid4(),
            organization_id=uuid4(),
            item_id=uuid4(),
            client_event_id=uuid4(),
            movement_type=InventoryMovementType.CONSUMPTION,
            quantity_delta=Decimal("-5.0000"),
            unit_cost_cop=MoneyCOP(Decimal("1000.0000")),
            total_cost_cop=MoneyCOP.from_total(Decimal("5000.00")),
            target_lot_id=None,
            notes=None,
            occurred_at=now,
            created_at=now,
        )

    with pytest.raises(InvalidInventoryOperationError):
        InventoryMovement(
            id=uuid4(),
            organization_id=uuid4(),
            item_id=uuid4(),
            client_event_id=uuid4(),
            movement_type=InventoryMovementType.PURCHASE,
            quantity_delta=Decimal("-5.0000"),
            unit_cost_cop=MoneyCOP(Decimal("1000.0000")),
            total_cost_cop=MoneyCOP.from_total(Decimal("5000.00")),
            target_lot_id=None,
            notes=None,
            occurred_at=now,
            created_at=now,
        )


def test_inventory_consumed_v1_outbox_serialization_roundtrip() -> None:
    occurred = datetime(2026, 12, 15, 15, 30, tzinfo=UTC)
    contract_event = InventoryConsumedV1(
        event_id=uuid4(),
        movement_id=uuid4(),
        organization_id=uuid4(),
        farm_id=uuid4(),
        item_id=uuid4(),
        item_name="Concentrado Bovino",
        unit_of_measure="KG",
        target_lot_id=uuid4(),
        movement_date=date(2026, 12, 15),
        occurred_at=occurred,
        quantity=Quantity(Decimal("12.5000")),
        unit_cost_cop=MoneyCOP(Decimal("1234.5678")),
        total_cost_cop=MoneyCOP.from_total(Decimal("15432.10")),
        client_event_id=uuid4(),
        notes="Suplemento tarde",
    )
    domain_event = contract_event.to_domain_event()
    assert domain_event.event_type == INVENTORY_CONSUMED_V1
    assert domain_event.aggregate_type == "inventory_item"
    assert isinstance(domain_event.payload["quantity"], str)
    assert isinstance(domain_event.payload["unit_cost_cop"], str)
    assert isinstance(domain_event.payload["total_cost_cop"], str)
    assert domain_event.payload["quantity"] == "12.5000"
    assert domain_event.payload["unit_cost_cop"] == "1234.5678"
    assert domain_event.payload["total_cost_cop"] == "15432.10"
    assert domain_event.payload["movement_date"] == "2026-12-15"

    restored = InventoryConsumedV1.from_domain_event(domain_event)
    assert restored == contract_event

    wrong = DomainEvent(
        event_id=uuid4(),
        organization_id=uuid4(),
        event_type="other.event.v1",
        aggregate_type="inventory_item",
        aggregate_id=uuid4(),
        occurred_at=occurred,
        payload={},
    )
    with pytest.raises(ValueError):
        InventoryConsumedV1.from_domain_event(wrong)
