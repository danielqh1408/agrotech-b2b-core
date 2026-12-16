from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from src.modules.production.domain.entities import LivestockEvent, ProductionLot
from src.modules.production.domain.enums import (
    LivestockEventType,
    LotType,
    SectorType,
)
from src.modules.production.domain.exceptions import (
    DisallowedLivestockEventError,
    InsufficientAvailableHeadsError,
    InvalidProductionFieldError,
    UnsupportedVerticalError,
)
from src.modules.production.domain.ports import ProductionVerticalPort, VerticalKPIResult
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


def _validate_lot_creation(
    initial_head_count: int,
    initial_total_weight_kg: WeightKg,
) -> None:
    if isinstance(initial_head_count, bool) or not isinstance(initial_head_count, int):
        raise TypeError("initial_head_count must be an integer")
    if initial_head_count < 0:
        raise InvalidProductionFieldError("initial_head_count must be non-negative")
    if initial_head_count == 0 and initial_total_weight_kg.value != Decimal("0.0000"):
        raise InvalidProductionFieldError(
            "initial_total_weight_kg must be 0 when initial_head_count is 0"
        )


def _apply_bovine_event(
    lot: ProductionLot,
    *,
    expected_lot_type: LotType,
    allowed_events: frozenset[LivestockEventType],
    event_id: UUID,
    client_event_id: UUID,
    event_type: LivestockEventType,
    head_count: int,
    weight_kg: WeightKg | None,
    unit_cost_cop: MoneyCOP | None,
    occurred_at: datetime,
    notes: str | None = None,
    created_at: datetime | None = None,
) -> tuple[ProductionLot, LivestockEvent]:
    lot.ensure_active()
    if lot.lot_type != expected_lot_type:
        raise DisallowedLivestockEventError(
            f"Strategy for {expected_lot_type.value} cannot process {lot.lot_type.value} lot"
        )
    if event_type not in allowed_events:
        raise DisallowedLivestockEventError(
            f"Event type '{event_type.value}' is not allowed on {expected_lot_type.value} lots"
        )
    if isinstance(head_count, bool) or not isinstance(head_count, int):
        raise TypeError("head_count must be an integer")

    if event_type == LivestockEventType.WEIGHING:
        if lot.current_head_count <= 0:
            raise InvalidProductionFieldError("Cannot record WEIGHING on an empty lot")
        if head_count != 0:
            raise InvalidProductionFieldError("WEIGHING head_count must be 0")
        if weight_kg is None or weight_kg.value <= Decimal("0"):
            raise InvalidProductionFieldError("WEIGHING requires a positive weight_kg")
        head_delta = 0
        new_total_weight = WeightKg(weight_kg.value * Decimal(lot.current_head_count))
    elif event_type in (LivestockEventType.PURCHASE, LivestockEventType.BIRTH):
        if head_count <= 0:
            raise InvalidProductionFieldError(f"{event_type.value} requires positive head_count")
        if weight_kg is not None and weight_kg.value <= Decimal("0"):
            raise InvalidProductionFieldError(
                f"{event_type.value} weight_kg must be positive when provided"
            )
        added_weight = (
            WeightKg(weight_kg.value * Decimal(head_count))
            if weight_kg is not None
            else WeightKg.zero()
        )
        head_delta = head_count
        new_total_weight = lot.current_total_weight_kg + added_weight
    elif event_type == LivestockEventType.WEANING:
        if lot.current_head_count <= 0:
            raise InvalidProductionFieldError("Cannot record WEANING on an empty lot")
        if head_count <= 0 or head_count > lot.current_head_count:
            raise InvalidProductionFieldError(
                "WEANING head_count must be between 1 and current_head_count"
            )
        head_delta = 0
        new_total_weight = lot.current_total_weight_kg
    else:
        if head_count <= 0:
            raise InvalidProductionFieldError(f"{event_type.value} requires positive head_count")
        if weight_kg is not None and weight_kg.value <= Decimal("0"):
            raise InvalidProductionFieldError(
                f"{event_type.value} weight_kg must be positive when provided"
            )
        if head_count > lot.available_quantity:
            raise InsufficientAvailableHeadsError(
                f"{event_type.value} head_count exceeds lot available_quantity"
            )
        head_delta = -head_count
        new_head_count = lot.current_head_count - head_count
        if new_head_count == 0:
            new_total_weight = WeightKg.zero()
        elif weight_kg is not None:
            removed_weight = weight_kg.value * Decimal(head_count)
            remaining = max(Decimal("0.0000"), lot.current_total_weight_kg.value - removed_weight)
            new_total_weight = WeightKg(remaining)
        else:
            proportional = (
                lot.current_total_weight_kg.value * Decimal(new_head_count)
            ) / Decimal(lot.current_head_count)
            new_total_weight = WeightKg(proportional)

    updated_lot = lot.apply_biological_delta(
        head_delta=head_delta,
        new_total_weight_kg=new_total_weight,
    )
    recorded_event = LivestockEvent(
        id=event_id,
        organization_id=lot.organization_id,
        lot_id=lot.id,
        client_event_id=client_event_id,
        event_type=event_type,
        head_delta=head_delta,
        weight_kg=weight_kg,
        unit_cost_cop=unit_cost_cop,
        related_lot_id=None,
        notes=notes,
        occurred_at=occurred_at,
        created_at=created_at or datetime.now(UTC),
    )
    return updated_lot, recorded_event


class BovineBreedingStrategy:
    _ALLOWED_EVENTS: frozenset[LivestockEventType] = frozenset(
        {
            LivestockEventType.PURCHASE,
            LivestockEventType.BIRTH,
            LivestockEventType.WEANING,
            LivestockEventType.WEIGHING,
            LivestockEventType.DEATH,
            LivestockEventType.SALE,
            LivestockEventType.CULL_SALE,
        }
    )

    @property
    def sector_type(self) -> SectorType:
        return SectorType.LIVESTOCK_BOVINE

    @property
    def lot_type(self) -> LotType:
        return LotType.BREEDING

    @property
    def allowed_event_types(self) -> frozenset[LivestockEventType]:
        return self._ALLOWED_EVENTS

    def validate_lot_creation(
        self,
        initial_head_count: int,
        initial_total_weight_kg: WeightKg,
    ) -> None:
        _validate_lot_creation(initial_head_count, initial_total_weight_kg)

    def apply_event(
        self,
        lot: ProductionLot,
        *,
        event_id: UUID,
        client_event_id: UUID,
        event_type: LivestockEventType,
        head_count: int,
        weight_kg: WeightKg | None,
        unit_cost_cop: MoneyCOP | None,
        occurred_at: datetime,
        notes: str | None = None,
        created_at: datetime | None = None,
    ) -> tuple[ProductionLot, LivestockEvent]:
        return _apply_bovine_event(
            lot,
            expected_lot_type=LotType.BREEDING,
            allowed_events=self._ALLOWED_EVENTS,
            event_id=event_id,
            client_event_id=client_event_id,
            event_type=event_type,
            head_count=head_count,
            weight_kg=weight_kg,
            unit_cost_cop=unit_cost_cop,
            occurred_at=occurred_at,
            notes=notes,
            created_at=created_at,
        )

    def compute_lot_kpis(
        self,
        lot_id: UUID,
        cumulative_cost: MoneyCOP,
        current_head_count: int,
        total_weight_kg: WeightKg | None,
        *,
        weaned_head_count: int | None = None,
    ) -> VerticalKPIResult:
        effective_heads = weaned_head_count if weaned_head_count is not None else current_head_count
        if effective_heads <= 0:
            raise InvalidProductionFieldError(
                "Breeding KPI requires positive weaned or current head count"
            )
        unit_be = cumulative_cost.divide(effective_heads)
        biomass_be = (
            cumulative_cost.divide(total_weight_kg.value)
            if total_weight_kg is not None and total_weight_kg.value > Decimal("0")
            else None
        )
        return VerticalKPIResult(
            sector_type=self.sector_type,
            lot_type=self.lot_type,
            lot_id=lot_id,
            unit_break_even_cop=unit_be,
            biomass_break_even_cop=biomass_be,
            metrics={
                "current_head_count": Decimal(current_head_count),
                "effective_output_heads": Decimal(effective_heads),
            },
        )


class BovineFatteningStrategy:
    _ALLOWED_EVENTS: frozenset[LivestockEventType] = frozenset(
        {
            LivestockEventType.PURCHASE,
            LivestockEventType.WEIGHING,
            LivestockEventType.DEATH,
            LivestockEventType.SALE,
        }
    )

    @property
    def sector_type(self) -> SectorType:
        return SectorType.LIVESTOCK_BOVINE

    @property
    def lot_type(self) -> LotType:
        return LotType.FATTENING

    @property
    def allowed_event_types(self) -> frozenset[LivestockEventType]:
        return self._ALLOWED_EVENTS

    def validate_lot_creation(
        self,
        initial_head_count: int,
        initial_total_weight_kg: WeightKg,
    ) -> None:
        _validate_lot_creation(initial_head_count, initial_total_weight_kg)

    def apply_event(
        self,
        lot: ProductionLot,
        *,
        event_id: UUID,
        client_event_id: UUID,
        event_type: LivestockEventType,
        head_count: int,
        weight_kg: WeightKg | None,
        unit_cost_cop: MoneyCOP | None,
        occurred_at: datetime,
        notes: str | None = None,
        created_at: datetime | None = None,
    ) -> tuple[ProductionLot, LivestockEvent]:
        return _apply_bovine_event(
            lot,
            expected_lot_type=LotType.FATTENING,
            allowed_events=self._ALLOWED_EVENTS,
            event_id=event_id,
            client_event_id=client_event_id,
            event_type=event_type,
            head_count=head_count,
            weight_kg=weight_kg,
            unit_cost_cop=unit_cost_cop,
            occurred_at=occurred_at,
            notes=notes,
            created_at=created_at,
        )

    def compute_lot_kpis(
        self,
        lot_id: UUID,
        cumulative_cost: MoneyCOP,
        current_head_count: int,
        total_weight_kg: WeightKg | None,
        *,
        weaned_head_count: int | None = None,
    ) -> VerticalKPIResult:
        _ = weaned_head_count
        if current_head_count <= 0:
            raise InvalidProductionFieldError("Fattening KPI requires positive current_head_count")
        unit_be = cumulative_cost.divide(current_head_count)
        biomass_be = (
            cumulative_cost.divide(total_weight_kg.value)
            if total_weight_kg is not None and total_weight_kg.value > Decimal("0")
            else None
        )
        return VerticalKPIResult(
            sector_type=self.sector_type,
            lot_type=self.lot_type,
            lot_id=lot_id,
            unit_break_even_cop=unit_be,
            biomass_break_even_cop=biomass_be,
            metrics={"current_head_count": Decimal(current_head_count)},
        )


class VerticalRegistry:
    def __init__(self) -> None:
        self._strategies: dict[tuple[SectorType, LotType], ProductionVerticalPort] = {}

    def register(self, strategy: ProductionVerticalPort) -> None:
        if not isinstance(strategy, ProductionVerticalPort):
            raise TypeError("strategy must satisfy ProductionVerticalPort")
        key = (strategy.sector_type, strategy.lot_type)
        if key in self._strategies:
            raise UnsupportedVerticalError(
                "Production strategy for "
                f"({strategy.sector_type.value}, {strategy.lot_type.value}) is already registered"
            )
        self._strategies[key] = strategy

    def resolve(self, sector_type: SectorType, lot_type: LotType) -> ProductionVerticalPort:
        strategy = self._strategies.get((sector_type, lot_type))
        if strategy is None:
            raise UnsupportedVerticalError(
                f"Unsupported production vertical: ({sector_type.value}, {lot_type.value})"
            )
        return strategy

    def supports_sector(self, sector_type: SectorType) -> bool:
        return any(registered_sector == sector_type for registered_sector, _ in self._strategies)

    def ensure_sector_supported(self, sector_type: SectorType) -> None:
        if not self.supports_sector(sector_type):
            raise UnsupportedVerticalError(
                f"Unsupported production vertical sector: '{sector_type.value}'"
            )

    def supported_sectors(self) -> tuple[SectorType, ...]:
        seen: list[SectorType] = []
        for sector_type, _ in self._strategies:
            if sector_type not in seen:
                seen.append(sector_type)
        return tuple(seen)


def build_default_vertical_registry() -> VerticalRegistry:
    registry = VerticalRegistry()
    registry.register(BovineBreedingStrategy())
    registry.register(BovineFatteningStrategy())
    return registry
