from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from uuid import UUID, uuid5

from src.modules.production.domain.enums import MarketLockStatus
from src.modules.production.domain.exceptions import (
    InvalidDaneMunicipalityCodeError,
    InvalidProductionFieldError,
)

AREA_PRECISION = Decimal("0.0001")
MAX_AREA_HECTARES = Decimal("9999999999.9999")
TRANSFER_EVENT_NAMESPACE = UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


@dataclass(frozen=True, slots=True)
class DaneMunicipalityCode:
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise InvalidDaneMunicipalityCodeError("dane_municipality_code must be a string")
        normalized = self.value.strip()
        if len(normalized) != 5 or not normalized.isdigit() or normalized == "00000":
            raise InvalidDaneMunicipalityCodeError(
                "dane_municipality_code must be a 5-digit non-zero DANE code"
            )
        object.__setattr__(self, "value", normalized)


def parse_area_hectares(raw: Decimal | int | str) -> Decimal:
    if isinstance(raw, (bool, float)):
        raise TypeError("total_area_hectares does not accept binary float or bool")
    if not isinstance(raw, (Decimal, int, str)):
        raise TypeError("total_area_hectares must be Decimal, int, or str")
    if isinstance(raw, str) and not raw.strip():
        raise InvalidProductionFieldError("total_area_hectares must not be empty")
    try:
        parsed = raw if isinstance(raw, Decimal) else Decimal(raw)
    except InvalidOperation as exc:
        raise InvalidProductionFieldError("total_area_hectares is not a valid decimal") from exc
    if not parsed.is_finite():
        raise InvalidProductionFieldError("total_area_hectares must be finite")
    quantized = parsed.quantize(AREA_PRECISION, rounding=ROUND_HALF_UP)
    if quantized <= Decimal("0") or quantized > MAX_AREA_HECTARES:
        raise InvalidProductionFieldError(
            "total_area_hectares must be greater than 0 and within column precision"
        )
    return quantized


def derive_market_lock_status(
    current_head_count: int,
    committed_quantity: int,
) -> MarketLockStatus:
    if committed_quantity == 0:
        return MarketLockStatus.UNLOCKED
    if committed_quantity < current_head_count:
        return MarketLockStatus.RESERVED
    return MarketLockStatus.LOCKED


def derive_transfer_client_event_ids(client_event_id: UUID) -> tuple[UUID, UUID]:
    if not isinstance(client_event_id, UUID):
        raise TypeError("client_event_id must be a UUID")
    out_id = uuid5(TRANSFER_EVENT_NAMESPACE, f"{client_event_id}:INTERNAL_TRANSFER_OUT")
    in_id = uuid5(TRANSFER_EVENT_NAMESPACE, f"{client_event_id}:INTERNAL_TRANSFER_IN")
    return out_id, in_id
