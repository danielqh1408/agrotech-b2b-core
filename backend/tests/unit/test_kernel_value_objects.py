from decimal import Decimal
from typing import cast

import pytest

from src.shared.kernel.errors import InvariantViolationError
from src.shared.kernel.value_objects import MoneyCOP, Quantity, WeightKg


def test_money_cop_quantization_and_totals() -> None:
    value = MoneyCOP(Decimal("1250.55555"))
    assert value.amount == Decimal("1250.5556")
    assert value.to_total_cop() == Decimal("1250.56")
    assert value.as_total().amount == Decimal("1250.5600")

    from_total = MoneyCOP.from_total("999.995")
    assert from_total.amount == Decimal("1000.0000")


def test_money_cop_arithmetic() -> None:
    a = MoneyCOP(Decimal("100.2500"))
    b = MoneyCOP(Decimal("49.7500"))
    assert (a + b).amount == Decimal("150.0000")
    assert (a - b).amount == Decimal("50.5000")
    assert a.multiply(3).amount == Decimal("300.7500")
    assert a.divide("2").amount == Decimal("50.1250")

    with pytest.raises(InvariantViolationError):
        a.divide(0)


@pytest.mark.parametrize("bad_input", [12.5, 0.0, True, False])
def test_value_objects_reject_float_and_bool(bad_input: object) -> None:
    raw_decimal = cast(Decimal, bad_input)
    with pytest.raises(TypeError):
        MoneyCOP(raw_decimal)
    with pytest.raises(TypeError):
        WeightKg(raw_decimal)
    with pytest.raises(TypeError):
        Quantity(raw_decimal)
    with pytest.raises(TypeError):
        MoneyCOP.from_total(raw_decimal)
    with pytest.raises(TypeError):
        MoneyCOP.zero().multiply(raw_decimal)
    with pytest.raises(TypeError):
        MoneyCOP.zero().divide(raw_decimal)


def test_weight_and_quantity_invariants() -> None:
    w1 = WeightKg(Decimal("420.12345"))
    w2 = WeightKg(Decimal("30.0000"))
    assert w1.value == Decimal("420.1235")
    assert (w1 + w2).value == Decimal("450.1235")
    assert (w1 - w2).value == Decimal("390.1235")

    with pytest.raises(InvariantViolationError):
        WeightKg(Decimal("-0.0001"))

    with pytest.raises(InvariantViolationError):
        _ = w2 - w1

    q1 = Quantity(Decimal("15.5"))
    q2 = Quantity(Decimal("15.5"))
    assert q1.value == Decimal("15.5000")
    assert (q1 - q2).is_zero() is True

    with pytest.raises(InvariantViolationError):
        Quantity(Decimal("-1"))
