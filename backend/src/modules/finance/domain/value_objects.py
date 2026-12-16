from datetime import datetime
from decimal import Decimal, InvalidOperation
from uuid import NAMESPACE_URL, UUID, uuid5

from src.modules.finance.domain.exceptions import InvalidFinanceFieldError
from src.shared.kernel.value_objects import MoneyCOP, Quantity

MAX_LABOR_HOURS = Decimal("999999.9999")


def normalize_expense_description(raw: str) -> str:
    if not isinstance(raw, str):
        raise InvalidFinanceFieldError("description must be a string")
    stripped = raw.strip()
    if not stripped:
        raise InvalidFinanceFieldError("description must not be empty")
    if len(stripped) > 2000:
        raise InvalidFinanceFieldError("description must not exceed 2000 characters")
    return stripped


def normalize_asset_name(raw: str) -> str:
    if not isinstance(raw, str):
        raise InvalidFinanceFieldError("name must be a string")
    stripped = raw.strip()
    if not stripped:
        raise InvalidFinanceFieldError("name must not be empty")
    if len(stripped) > 200:
        raise InvalidFinanceFieldError("name must not exceed 200 characters")
    return stripped


def parse_labor_hours(raw: Decimal | int | str | None) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, (bool, float)):
        raise TypeError("labor_hours does not accept binary float or bool")
    if not isinstance(raw, (Decimal, int, str)):
        raise TypeError("labor_hours must be Decimal, int, or str")
    try:
        decimal_raw = raw if isinstance(raw, Decimal) else Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError("labor_hours is not a valid decimal value") from exc
    parsed = Quantity(decimal_raw).value
    if parsed > MAX_LABOR_HOURS:
        raise InvalidFinanceFieldError("labor_hours exceeds maximum allowed precision")
    return parsed


def require_non_negative_money(value: MoneyCOP, field_name: str) -> MoneyCOP:
    if not isinstance(value, MoneyCOP):
        raise InvalidFinanceFieldError(f"{field_name} must be MoneyCOP")
    if value.amount < Decimal("0"):
        raise InvalidFinanceFieldError(f"{field_name} must be non-negative")
    return value


def require_positive_money(value: MoneyCOP, field_name: str) -> MoneyCOP:
    require_non_negative_money(value, field_name)
    if value.amount <= Decimal("0"):
        raise InvalidFinanceFieldError(f"{field_name} must be greater than zero")
    return value


def require_positive_int(value: int, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field_name} must be an integer")
    if value <= 0:
        raise InvalidFinanceFieldError(f"{field_name} must be greater than zero")
    return value


def require_aware_datetime(value: datetime, field_name: str) -> datetime:
    if not isinstance(value, datetime):
        raise InvalidFinanceFieldError(f"{field_name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise InvalidFinanceFieldError(f"{field_name} must be timezone-aware")
    return value


def derive_inventory_consumption_client_event_id(source_event_id: UUID) -> UUID:
    return uuid5(
        NAMESPACE_URL,
        f"agrotech:finance:inventory-consumption:{source_event_id}",
    )
