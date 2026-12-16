from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from src.shared.kernel.errors import InvariantViolationError

INTERNAL_PRECISION = Decimal("0.0001")
COP_TOTAL_PRECISION = Decimal("0.01")


def _parse_decimal(raw: Decimal | int | str, field_name: str) -> Decimal:
    if isinstance(raw, (bool, float)):
        raise TypeError(f"{field_name} does not accept binary float or bool")
    if not isinstance(raw, (Decimal, int, str)):
        raise TypeError(f"{field_name} must be Decimal, int, or str")
    try:
        parsed = raw if isinstance(raw, Decimal) else Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"{field_name} is not a valid decimal value") from exc
    if not parsed.is_finite():
        raise ValueError(f"{field_name} must be a finite decimal")
    return parsed


@dataclass(frozen=True, slots=True)
class MoneyCOP:
    amount: Decimal

    def __post_init__(self) -> None:
        parsed = _parse_decimal(self.amount, "MoneyCOP.amount")
        quantized = parsed.quantize(INTERNAL_PRECISION, rounding=ROUND_HALF_UP)
        object.__setattr__(self, "amount", quantized)

    @classmethod
    def zero(cls) -> "MoneyCOP":
        return cls(Decimal("0.0000"))

    @classmethod
    def from_total(cls, raw: Decimal | int | str) -> "MoneyCOP":
        parsed = _parse_decimal(raw, "MoneyCOP.from_total")
        total = parsed.quantize(COP_TOTAL_PRECISION, rounding=ROUND_HALF_UP)
        return cls(total)

    def to_total_cop(self) -> Decimal:
        return self.amount.quantize(COP_TOTAL_PRECISION, rounding=ROUND_HALF_UP)

    def as_total(self) -> "MoneyCOP":
        return MoneyCOP(self.to_total_cop())

    def __add__(self, other: "MoneyCOP") -> "MoneyCOP":
        if not isinstance(other, MoneyCOP):
            raise TypeError("MoneyCOP addition requires MoneyCOP")
        return MoneyCOP(self.amount + other.amount)

    def __sub__(self, other: "MoneyCOP") -> "MoneyCOP":
        if not isinstance(other, MoneyCOP):
            raise TypeError("MoneyCOP subtraction requires MoneyCOP")
        return MoneyCOP(self.amount - other.amount)

    def multiply(self, factor: Decimal | int | str) -> "MoneyCOP":
        parsed = _parse_decimal(factor, "MoneyCOP.multiply")
        return MoneyCOP(self.amount * parsed)

    def divide(self, divisor: Decimal | int | str) -> "MoneyCOP":
        parsed = _parse_decimal(divisor, "MoneyCOP.divide")
        if parsed == Decimal("0"):
            raise InvariantViolationError("MoneyCOP division by zero is forbidden")
        return MoneyCOP(self.amount / parsed)


@dataclass(frozen=True, slots=True)
class WeightKg:
    value: Decimal

    def __post_init__(self) -> None:
        parsed = _parse_decimal(self.value, "WeightKg.value")
        quantized = parsed.quantize(INTERNAL_PRECISION, rounding=ROUND_HALF_UP)
        if quantized < Decimal("0"):
            raise InvariantViolationError("WeightKg cannot be negative")
        object.__setattr__(self, "value", quantized)

    @classmethod
    def zero(cls) -> "WeightKg":
        return cls(Decimal("0.0000"))

    def __add__(self, other: "WeightKg") -> "WeightKg":
        if not isinstance(other, WeightKg):
            raise TypeError("WeightKg addition requires WeightKg")
        return WeightKg(self.value + other.value)

    def __sub__(self, other: "WeightKg") -> "WeightKg":
        if not isinstance(other, WeightKg):
            raise TypeError("WeightKg subtraction requires WeightKg")
        return WeightKg(self.value - other.value)


@dataclass(frozen=True, slots=True)
class Quantity:
    value: Decimal

    def __post_init__(self) -> None:
        parsed = _parse_decimal(self.value, "Quantity.value")
        quantized = parsed.quantize(INTERNAL_PRECISION, rounding=ROUND_HALF_UP)
        if quantized < Decimal("0"):
            raise InvariantViolationError("Quantity cannot be negative")
        object.__setattr__(self, "value", quantized)

    @classmethod
    def zero(cls) -> "Quantity":
        return cls(Decimal("0.0000"))

    def is_zero(self) -> bool:
        return self.value == Decimal("0.0000")

    def __add__(self, other: "Quantity") -> "Quantity":
        if not isinstance(other, Quantity):
            raise TypeError("Quantity addition requires Quantity")
        return Quantity(self.value + other.value)

    def __sub__(self, other: "Quantity") -> "Quantity":
        if not isinstance(other, Quantity):
            raise TypeError("Quantity subtraction requires Quantity")
        return Quantity(self.value - other.value)
