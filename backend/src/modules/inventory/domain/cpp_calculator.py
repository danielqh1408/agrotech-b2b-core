from dataclasses import dataclass
from decimal import Decimal

from src.modules.inventory.domain.exceptions import (
    InsufficientStockError,
    InvalidInventoryOperationError,
)
from src.modules.inventory.domain.value_objects import (
    parse_signed_quantity_delta,
    require_non_negative_money,
)
from src.shared.kernel.value_objects import MoneyCOP, Quantity


@dataclass(frozen=True, slots=True)
class PurchaseValuationResult:
    new_stock: Quantity
    new_avg_unit_cost: MoneyCOP
    total_cost: MoneyCOP


@dataclass(frozen=True, slots=True)
class ConsumptionValuationResult:
    new_stock: Quantity
    unit_cost: MoneyCOP
    total_cost: MoneyCOP


@dataclass(frozen=True, slots=True)
class AdjustmentValuationResult:
    new_stock: Quantity
    new_avg_unit_cost: MoneyCOP
    unit_cost: MoneyCOP
    total_cost: MoneyCOP


def calculate_purchase_cpp(
    current_stock: Quantity,
    current_avg_unit_cost: MoneyCOP,
    purchase_qty: Quantity,
    purchase_unit_cost: MoneyCOP,
) -> PurchaseValuationResult:
    if not isinstance(current_stock, Quantity):
        raise InvalidInventoryOperationError("current_stock must be Quantity")
    if not isinstance(purchase_qty, Quantity):
        raise InvalidInventoryOperationError("purchase_qty must be Quantity")
    if purchase_qty.value <= Decimal("0.0000"):
        raise InvalidInventoryOperationError("purchase quantity must be greater than zero")
    require_non_negative_money(current_avg_unit_cost, "current_avg_unit_cost")
    require_non_negative_money(purchase_unit_cost, "purchase_unit_cost")

    new_stock = current_stock + purchase_qty
    purchase_value = purchase_qty.value * purchase_unit_cost.amount
    total_cost = MoneyCOP.from_total(purchase_value)

    if current_stock.is_zero():
        new_avg_unit_cost = purchase_unit_cost
    else:
        prior_value = current_stock.value * current_avg_unit_cost.amount
        new_avg_unit_cost = MoneyCOP((prior_value + purchase_value) / new_stock.value)

    return PurchaseValuationResult(
        new_stock=new_stock,
        new_avg_unit_cost=new_avg_unit_cost,
        total_cost=total_cost,
    )


def calculate_consumption_valuation(
    current_stock: Quantity,
    current_avg_unit_cost: MoneyCOP,
    consumed_qty: Quantity,
) -> ConsumptionValuationResult:
    if not isinstance(current_stock, Quantity):
        raise InvalidInventoryOperationError("current_stock must be Quantity")
    if not isinstance(consumed_qty, Quantity):
        raise InvalidInventoryOperationError("consumed_qty must be Quantity")
    if consumed_qty.value <= Decimal("0.0000"):
        raise InvalidInventoryOperationError("consumption quantity must be greater than zero")
    require_non_negative_money(current_avg_unit_cost, "current_avg_unit_cost")

    if consumed_qty.value > current_stock.value:
        raise InsufficientStockError(
            f"Insufficient stock: requested {consumed_qty.value}, "
            f"available {current_stock.value}"
        )

    new_stock = current_stock - consumed_qty
    total_cost = MoneyCOP.from_total(consumed_qty.value * current_avg_unit_cost.amount)
    return ConsumptionValuationResult(
        new_stock=new_stock,
        unit_cost=current_avg_unit_cost,
        total_cost=total_cost,
    )


def calculate_adjustment_valuation(
    current_stock: Quantity,
    current_avg_unit_cost: MoneyCOP,
    quantity_delta: Decimal,
    unit_cost_override: MoneyCOP | None = None,
) -> AdjustmentValuationResult:
    if not isinstance(current_stock, Quantity):
        raise InvalidInventoryOperationError("current_stock must be Quantity")
    require_non_negative_money(current_avg_unit_cost, "current_avg_unit_cost")
    delta = parse_signed_quantity_delta(quantity_delta)

    next_stock_raw = current_stock.value + delta
    if next_stock_raw < Decimal("0.0000"):
        raise InsufficientStockError(
            f"Insufficient stock for adjustment {delta}: available {current_stock.value}"
        )

    if delta < Decimal("0.0000"):
        if unit_cost_override is not None:
            raise InvalidInventoryOperationError(
                "Negative stock adjustments cannot override unit_cost_cop"
            )
        effective_unit_cost = current_avg_unit_cost
        new_avg_unit_cost = current_avg_unit_cost
        total_cost = MoneyCOP.from_total(abs(delta) * effective_unit_cost.amount)
    elif unit_cost_override is not None:
        require_non_negative_money(unit_cost_override, "unit_cost_cop")
        if current_stock.is_zero():
            effective_unit_cost = unit_cost_override
            new_avg_unit_cost = unit_cost_override
            total_cost = MoneyCOP.from_total(delta * effective_unit_cost.amount)
        else:
            purchase_res = calculate_purchase_cpp(
                current_stock=current_stock,
                current_avg_unit_cost=current_avg_unit_cost,
                purchase_qty=Quantity(delta),
                purchase_unit_cost=unit_cost_override,
            )
            effective_unit_cost = unit_cost_override
            new_avg_unit_cost = purchase_res.new_avg_unit_cost
            total_cost = purchase_res.total_cost
    else:
        effective_unit_cost = current_avg_unit_cost
        new_avg_unit_cost = current_avg_unit_cost
        total_cost = MoneyCOP.from_total(delta * effective_unit_cost.amount)

    return AdjustmentValuationResult(
        new_stock=Quantity(next_stock_raw),
        new_avg_unit_cost=new_avg_unit_cost,
        unit_cost=effective_unit_cost,
        total_cost=total_cost,
    )
