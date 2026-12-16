from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from src.modules.production.domain.enums import (
    LivestockEventType,
    LotStatus,
    LotType,
    MarketLockStatus,
    SectorType,
)
from src.modules.production.domain.exceptions import (
    ClosedLotMutationError,
    InsufficientAvailableHeadsError,
    InvalidProductionFieldError,
    LotCloseConflictError,
    ReservationConflictError,
)
from src.modules.production.domain.value_objects import (
    DaneMunicipalityCode,
    derive_market_lock_status,
    parse_area_hectares,
)
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


def _validate_non_empty_text(value: str, field_name: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise InvalidProductionFieldError(f"{field_name} must be a string")
    stripped = value.strip()
    if not stripped:
        raise InvalidProductionFieldError(f"{field_name} must not be empty")
    if len(stripped) > max_length:
        raise InvalidProductionFieldError(
            f"{field_name} must not exceed {max_length} characters"
        )
    return stripped


def _validate_int_not_bool(value: int, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field_name} must be an integer")
    return value


@dataclass(frozen=True, slots=True)
class Farm:
    id: UUID
    organization_id: UUID
    name: str
    sector_type: SectorType
    dane_municipality_code: DaneMunicipalityCode
    total_area_hectares: Decimal
    created_at: datetime

    def __post_init__(self) -> None:
        clean_name = _validate_non_empty_text(self.name, "name", 200)
        object.__setattr__(self, "name", clean_name)
        if not isinstance(self.sector_type, SectorType):
            raise InvalidProductionFieldError("Invalid sector_type")
        if not isinstance(self.dane_municipality_code, DaneMunicipalityCode):
            raise InvalidProductionFieldError("Invalid dane_municipality_code")
        validated_area = parse_area_hectares(self.total_area_hectares)
        object.__setattr__(self, "total_area_hectares", validated_area)

    @classmethod
    def create(
        cls,
        *,
        organization_id: UUID,
        name: str,
        sector_type: SectorType,
        dane_municipality_code: DaneMunicipalityCode,
        total_area_hectares: Decimal | int | str,
        farm_id: UUID | None = None,
        created_at: datetime | None = None,
    ) -> "Farm":
        return cls(
            id=farm_id or uuid4(),
            organization_id=organization_id,
            name=name,
            sector_type=sector_type,
            dane_municipality_code=dane_municipality_code,
            total_area_hectares=parse_area_hectares(total_area_hectares),
            created_at=created_at or datetime.now(UTC),
        )


@dataclass(frozen=True, slots=True)
class ProductionLot:
    id: UUID
    organization_id: UUID
    farm_id: UUID
    code: str
    lot_type: LotType
    status: LotStatus
    current_head_count: int
    available_quantity: int
    committed_quantity: int
    market_lock_status: MarketLockStatus
    current_total_weight_kg: WeightKg
    version: int
    opened_at: datetime
    closed_at: datetime | None = None

    def __post_init__(self) -> None:
        clean_code = _validate_non_empty_text(self.code, "code", 64)
        object.__setattr__(self, "code", clean_code)
        if not isinstance(self.lot_type, LotType):
            raise InvalidProductionFieldError("Invalid lot_type")
        if not isinstance(self.status, LotStatus):
            raise InvalidProductionFieldError("Invalid lot status")
        if not isinstance(self.market_lock_status, MarketLockStatus):
            raise InvalidProductionFieldError("Invalid market_lock_status")

        head_count = _validate_int_not_bool(self.current_head_count, "current_head_count")
        available = _validate_int_not_bool(self.available_quantity, "available_quantity")
        committed = _validate_int_not_bool(self.committed_quantity, "committed_quantity")
        version = _validate_int_not_bool(self.version, "version")

        if head_count < 0 or available < 0 or committed < 0:
            raise InvalidProductionFieldError("Lot quantities must be non-negative")
        if available + committed != head_count:
            raise InvalidProductionFieldError(
                "available_quantity + committed_quantity must equal current_head_count"
            )
        if version < 1:
            raise InvalidProductionFieldError("version must be >= 1")
        if not isinstance(self.current_total_weight_kg, WeightKg):
            raise InvalidProductionFieldError("current_total_weight_kg must be WeightKg")
        if head_count == 0 and self.current_total_weight_kg.value != Decimal("0.0000"):
            raise InvalidProductionFieldError(
                "current_total_weight_kg must be 0 when current_head_count is 0"
            )
        expected_lock = derive_market_lock_status(head_count, committed)
        if self.market_lock_status != expected_lock:
            raise InvalidProductionFieldError(
                f"market_lock_status must be {expected_lock.value} for current quantities"
            )
        if self.status == LotStatus.CLOSED and self.closed_at is None:
            raise InvalidProductionFieldError("closed_at is required when lot is CLOSED")
        if self.status == LotStatus.ACTIVE and self.closed_at is not None:
            raise InvalidProductionFieldError("closed_at must be None when lot is ACTIVE")

    @property
    def last_avg_weight_kg(self) -> WeightKg:
        if self.current_head_count == 0:
            return WeightKg.zero()
        return WeightKg(self.current_total_weight_kg.value / Decimal(self.current_head_count))

    @classmethod
    def create(
        cls,
        *,
        organization_id: UUID,
        farm_id: UUID,
        code: str,
        lot_type: LotType,
        initial_head_count: int = 0,
        initial_total_weight_kg: WeightKg | None = None,
        lot_id: UUID | None = None,
        opened_at: datetime | None = None,
    ) -> "ProductionLot":
        heads = _validate_int_not_bool(initial_head_count, "initial_head_count")
        if heads < 0:
            raise InvalidProductionFieldError("initial_head_count must be non-negative")
        weight = initial_total_weight_kg or WeightKg.zero()
        if heads == 0 and weight.value != Decimal("0.0000"):
            raise InvalidProductionFieldError(
                "initial_total_weight_kg must be 0 when initial_head_count is 0"
            )
        return cls(
            id=lot_id or uuid4(),
            organization_id=organization_id,
            farm_id=farm_id,
            code=code,
            lot_type=lot_type,
            status=LotStatus.ACTIVE,
            current_head_count=heads,
            available_quantity=heads,
            committed_quantity=0,
            market_lock_status=MarketLockStatus.UNLOCKED,
            current_total_weight_kg=weight,
            version=1,
            opened_at=opened_at or datetime.now(UTC),
            closed_at=None,
        )

    def ensure_active(self) -> None:
        if self.status != LotStatus.ACTIVE:
            raise ClosedLotMutationError("Closed production lots cannot be mutated")

    def apply_biological_delta(
        self,
        *,
        head_delta: int,
        new_total_weight_kg: WeightKg,
    ) -> "ProductionLot":
        self.ensure_active()
        delta = _validate_int_not_bool(head_delta, "head_delta")
        if delta < 0 and abs(delta) > self.available_quantity:
            raise InsufficientAvailableHeadsError(
                "Requested head reduction exceeds available_quantity"
            )
        new_head_count = self.current_head_count + delta
        new_available = self.available_quantity + delta
        if new_head_count < 0 or new_available < 0:
            raise InsufficientAvailableHeadsError("Lot quantities cannot become negative")
        resolved_weight = WeightKg.zero() if new_head_count == 0 else new_total_weight_kg
        return replace(
            self,
            current_head_count=new_head_count,
            available_quantity=new_available,
            market_lock_status=derive_market_lock_status(
                new_head_count,
                self.committed_quantity,
            ),
            current_total_weight_kg=resolved_weight,
            version=self.version + 1,
        )

    def reserve_offer(self, head_count: int) -> "ProductionLot":
        self.ensure_active()
        qty = _validate_int_not_bool(head_count, "head_count")
        if qty <= 0:
            raise InvalidProductionFieldError("Reservation head_count must be positive")
        if qty > self.available_quantity:
            raise ReservationConflictError(
                "Cannot reserve more heads than available_quantity"
            )
        new_available = self.available_quantity - qty
        new_committed = self.committed_quantity + qty
        return replace(
            self,
            available_quantity=new_available,
            committed_quantity=new_committed,
            market_lock_status=derive_market_lock_status(
                self.current_head_count,
                new_committed,
            ),
            version=self.version + 1,
        )

    def release_offer(self, head_count: int) -> "ProductionLot":
        self.ensure_active()
        qty = _validate_int_not_bool(head_count, "head_count")
        if qty <= 0:
            raise InvalidProductionFieldError("Release head_count must be positive")
        if qty > self.committed_quantity:
            raise ReservationConflictError(
                "Cannot release more heads than committed_quantity"
            )
        new_available = self.available_quantity + qty
        new_committed = self.committed_quantity - qty
        return replace(
            self,
            available_quantity=new_available,
            committed_quantity=new_committed,
            market_lock_status=derive_market_lock_status(
                self.current_head_count,
                new_committed,
            ),
            version=self.version + 1,
        )

    def close(self, closed_at: datetime | None = None) -> "ProductionLot":
        if self.status == LotStatus.CLOSED:
            raise ClosedLotMutationError("Production lot is already closed")
        if self.committed_quantity > 0:
            raise LotCloseConflictError(
                "Cannot close a production lot with committed heads"
            )
        if self.current_head_count > 0:
            raise LotCloseConflictError(
                "Cannot close a production lot while current_head_count is greater than 0"
            )
        return replace(
            self,
            status=LotStatus.CLOSED,
            closed_at=closed_at or datetime.now(UTC),
            version=self.version + 1,
        )


@dataclass(frozen=True, slots=True)
class LivestockEvent:
    id: UUID
    organization_id: UUID
    lot_id: UUID
    client_event_id: UUID
    event_type: LivestockEventType
    head_delta: int
    weight_kg: WeightKg | None
    unit_cost_cop: MoneyCOP | None
    related_lot_id: UUID | None
    notes: str | None
    occurred_at: datetime
    created_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.event_type, LivestockEventType):
            raise InvalidProductionFieldError("Invalid event_type")
        _validate_int_not_bool(self.head_delta, "head_delta")
        if self.weight_kg is not None and not isinstance(self.weight_kg, WeightKg):
            raise InvalidProductionFieldError("weight_kg must be WeightKg or None")
        if self.unit_cost_cop is not None and not isinstance(self.unit_cost_cop, MoneyCOP):
            raise InvalidProductionFieldError("unit_cost_cop must be MoneyCOP or None")
        if self.notes is not None:
            stripped = self.notes.strip()
            object.__setattr__(self, "notes", stripped if stripped else None)
