from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from src.modules.inventory.domain.exceptions import InvalidInventoryOperationError
from src.shared.kernel.value_objects import INTERNAL_PRECISION, MoneyCOP


@dataclass(frozen=True, slots=True)
class UnitOfMeasure:
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise InvalidInventoryOperationError("unit_of_measure must be a string")
        normalized = self.value.strip().upper()
        if not normalized or len(normalized) > 32:
            raise InvalidInventoryOperationError(
                "unit_of_measure must be between 1 and 32 non-whitespace characters"
            )
        object.__setattr__(self, "value", normalized)


def normalize_sku(raw: str) -> str:
    if not isinstance(raw, str):
        raise InvalidInventoryOperationError("sku must be a string")
    normalized = raw.strip().upper()
    if not normalized or len(normalized) > 64:
        raise InvalidInventoryOperationError(
            "sku must be between 1 and 64 non-whitespace characters"
        )
    return normalized


def normalize_item_name(raw: str) -> str:
    if not isinstance(raw, str):
        raise InvalidInventoryOperationError("name must be a string")
    normalized = raw.strip()
    if not normalized or len(normalized) > 200:
        raise InvalidInventoryOperationError(
            "name must be between 1 and 200 non-whitespace characters"
        )
    return normalized


def normalize_notes(raw: str | None) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise InvalidInventoryOperationError("notes must be a string")
    normalized = raw.strip()
    if not normalized:
        return None
    if len(normalized) > 2000:
        raise InvalidInventoryOperationError("notes must not exceed 2000 characters")
    return normalized


def require_aware_datetime(value: datetime, field_name: str) -> datetime:
    if not isinstance(value, datetime):
        raise InvalidInventoryOperationError(f"{field_name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise InvalidInventoryOperationError(f"{field_name} must be timezone-aware")
    return value


def require_non_negative_money(value: MoneyCOP, field_name: str) -> MoneyCOP:
    if not isinstance(value, MoneyCOP):
        raise InvalidInventoryOperationError(f"{field_name} must be MoneyCOP")
    if value.amount < Decimal("0.0000"):
        raise InvalidInventoryOperationError(f"{field_name} cannot be negative")
    return value


def parse_signed_quantity_delta(raw: Decimal | int | str) -> Decimal:
    if isinstance(raw, (bool, float)):
        raise TypeError("quantity_delta does not accept binary float or bool")
    if not isinstance(raw, (Decimal, int, str)):
        raise TypeError("quantity_delta must be Decimal, int, or str")
    if isinstance(raw, str) and not raw.strip():
        raise ValueError("quantity_delta string must not be empty")
    try:
        parsed = raw if isinstance(raw, Decimal) else Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError("quantity_delta is not a valid decimal value") from exc
    if not parsed.is_finite():
        raise ValueError("quantity_delta must be a finite decimal")
    quantized = parsed.quantize(INTERNAL_PRECISION, rounding=ROUND_HALF_UP)
    if quantized == Decimal("0.0000"):
        raise InvalidInventoryOperationError("quantity_delta must be non-zero")
    return quantized
