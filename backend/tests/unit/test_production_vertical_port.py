from datetime import UTC, datetime
from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

import pytest

from src.modules.production.domain.enums import LivestockEventType, LotType, SectorType
from src.modules.production.domain.exceptions import (
    DisallowedLivestockEventError,
    UnsupportedVerticalError,
)
from src.modules.production.domain.ports import ProductionVerticalPort, VerticalKPIResult
from src.modules.production.domain.strategies import (
    BovineBreedingStrategy,
    BovineFatteningStrategy,
    VerticalRegistry,
    build_default_vertical_registry,
)
from src.shared.database import TenantUnitOfWork
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


class StubAquacultureStrategy:
    @property
    def sector_type(self) -> SectorType:
        return SectorType.AQUACULTURE

    @property
    def lot_type(self) -> LotType:
        return LotType.FATTENING

    @property
    def allowed_event_types(self) -> frozenset[LivestockEventType]:
        return frozenset({LivestockEventType.PURCHASE, LivestockEventType.SALE})

    def validate_lot_creation(
        self,
        initial_head_count: int,
        initial_total_weight_kg: WeightKg,
    ) -> None:
        _ = (initial_head_count, initial_total_weight_kg)

    def apply_event(
        self,
        lot: object,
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
    ) -> tuple[object, object]:
        _ = (
            event_id,
            client_event_id,
            event_type,
            head_count,
            weight_kg,
            unit_cost_cop,
            occurred_at,
            notes,
            created_at,
        )
        return lot, lot

    def compute_lot_kpis(
        self,
        lot_id: UUID,
        cumulative_cost: MoneyCOP,
        current_head_count: int,
        total_weight_kg: WeightKg | None,
        *,
        weaned_head_count: int | None = None,
    ) -> VerticalKPIResult:
        _ = (weaned_head_count, total_weight_kg)
        return VerticalKPIResult(
            sector_type=self.sector_type,
            lot_type=self.lot_type,
            lot_id=lot_id,
            unit_break_even_cop=cumulative_cost.divide(current_head_count),
            biomass_break_even_cop=None,
            metrics={"current_head_count": Decimal(current_head_count)},
        )


def test_default_vertical_registry_and_bovine_kpis() -> None:
    registry = build_default_vertical_registry()
    assert registry.supported_sectors() == (SectorType.LIVESTOCK_BOVINE,)
    assert registry.supports_sector(SectorType.LIVESTOCK_BOVINE) is True
    assert registry.supports_sector(SectorType.AQUACULTURE) is False

    breeding = registry.resolve(SectorType.LIVESTOCK_BOVINE, LotType.BREEDING)
    fattening = registry.resolve(SectorType.LIVESTOCK_BOVINE, LotType.FATTENING)
    assert isinstance(breeding, BovineBreedingStrategy)
    assert isinstance(fattening, BovineFatteningStrategy)
    assert isinstance(breeding, ProductionVerticalPort)
    assert isinstance(fattening, ProductionVerticalPort)

    lot_id = uuid4()
    breeding_kpi = breeding.compute_lot_kpis(
        lot_id=lot_id,
        cumulative_cost=MoneyCOP(Decimal("12000000.0000")),
        current_head_count=30,
        total_weight_kg=WeightKg(Decimal("12000.0000")),
        weaned_head_count=15,
    )
    assert breeding_kpi.unit_break_even_cop.amount == Decimal("800000.0000")
    assert breeding_kpi.biomass_break_even_cop is not None
    assert breeding_kpi.biomass_break_even_cop.amount == Decimal("1000.0000")

    fattening_kpi = fattening.compute_lot_kpis(
        lot_id=lot_id,
        cumulative_cost=MoneyCOP(Decimal("1000000.0000")),
        current_head_count=10,
        total_weight_kg=WeightKg(Decimal("4000.0000")),
    )
    assert fattening_kpi.unit_break_even_cop.amount == Decimal("100000.0000")
    assert fattening_kpi.biomass_break_even_cop is not None
    assert fattening_kpi.biomass_break_even_cop.amount == Decimal("250.0000")


def test_vertical_registry_open_closed_extension_and_errors() -> None:
    registry = VerticalRegistry()
    registry.register(BovineFatteningStrategy())
    with pytest.raises(UnsupportedVerticalError):
        registry.register(BovineFatteningStrategy())
    with pytest.raises(UnsupportedVerticalError):
        registry.resolve(SectorType.AQUACULTURE, LotType.FATTENING)
    with pytest.raises(UnsupportedVerticalError):
        registry.ensure_sector_supported(SectorType.CROP)
    with pytest.raises(TypeError):
        registry.register(cast(ProductionVerticalPort, object()))

    ext_strategy = StubAquacultureStrategy()
    assert isinstance(ext_strategy, ProductionVerticalPort)
    registry.register(cast(ProductionVerticalPort, ext_strategy))
    assert registry.supports_sector(SectorType.AQUACULTURE) is True


def test_strategy_disallowed_events_raise_domain_error() -> None:
    breeding = BovineBreedingStrategy()
    fattening = BovineFatteningStrategy()
    assert LivestockEventType.BIRTH in breeding.allowed_event_types
    assert LivestockEventType.WEANING in breeding.allowed_event_types
    assert LivestockEventType.CULL_SALE in breeding.allowed_event_types
    assert LivestockEventType.BIRTH not in fattening.allowed_event_types
    assert LivestockEventType.WEANING not in fattening.allowed_event_types
    assert LivestockEventType.CULL_SALE not in fattening.allowed_event_types

    from src.modules.production.domain.entities import ProductionLot

    lot = ProductionLot.create(
        organization_id=uuid4(),
        farm_id=uuid4(),
        code="CEBA-01",
        lot_type=LotType.FATTENING,
        initial_head_count=10,
        initial_total_weight_kg=WeightKg(Decimal("3500.0000")),
    )
    for event_type in (
        LivestockEventType.BIRTH,
        LivestockEventType.WEANING,
        LivestockEventType.CULL_SALE,
        LivestockEventType.INTERNAL_TRANSFER_OUT,
    ):
        with pytest.raises(DisallowedLivestockEventError):
            fattening.apply_event(
                lot,
                event_id=uuid4(),
                client_event_id=uuid4(),
                event_type=event_type,
                head_count=1,
                weight_kg=None,
                unit_cost_cop=None,
                occurred_at=datetime.now(UTC),
            )


def test_tenant_unit_of_work_requires_uuid() -> None:
    invalid_org_id = cast(UUID, "not-a-uuid")
    with pytest.raises(TypeError):
        TenantUnitOfWork(invalid_org_id)
