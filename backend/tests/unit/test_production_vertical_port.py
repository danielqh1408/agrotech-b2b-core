from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

import pytest

from src.modules.production.domain.enums import LotType, SectorType
from src.modules.production.domain.ports import (
    ProductionVerticalFactory,
    ProductionVerticalPort,
    VerticalKPIResult,
)
from src.shared.database import TenantUnitOfWork
from src.shared.kernel.errors import InvariantViolationError
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


class StubBovineAdapter:
    @property
    def sector_type(self) -> SectorType:
        return SectorType.LIVESTOCK_BOVINE

    def validate_lot_creation(self, lot_type: LotType, initial_head_count: int) -> None:
        if initial_head_count <= 0:
            raise InvariantViolationError("initial_head_count must be positive")
        if lot_type not in (LotType.BREEDING, LotType.FATTENING):
            raise InvariantViolationError("Unsupported lot_type")

    def compute_lot_kpis(
        self,
        lot_id: UUID,
        cumulative_cost: MoneyCOP,
        current_head_count: int,
        total_weight_kg: WeightKg | None,
    ) -> VerticalKPIResult:
        if current_head_count <= 0:
            raise InvariantViolationError("current_head_count must be positive")
        unit_be = cumulative_cost.divide(current_head_count)
        biomass_be = (
            cumulative_cost.divide(total_weight_kg.value)
            if total_weight_kg is not None and total_weight_kg.value > Decimal("0")
            else None
        )
        return VerticalKPIResult(
            sector_type=self.sector_type,
            lot_id=lot_id,
            unit_break_even_cop=unit_be,
            biomass_break_even_cop=biomass_be,
            metrics={"head_count": Decimal(current_head_count)},
        )


def test_production_vertical_factory_contract() -> None:
    adapter = StubBovineAdapter()
    assert isinstance(adapter, ProductionVerticalPort)

    factory = ProductionVerticalFactory()
    factory.register(adapter)
    assert factory.supported_sectors() == (SectorType.LIVESTOCK_BOVINE,)

    resolved = factory.resolve(SectorType.LIVESTOCK_BOVINE)
    lot_id = uuid4()
    resolved.validate_lot_creation(LotType.FATTENING, 10)
    kpi = resolved.compute_lot_kpis(
        lot_id=lot_id,
        cumulative_cost=MoneyCOP(Decimal("1000000.0000")),
        current_head_count=10,
        total_weight_kg=WeightKg(Decimal("4000.0000")),
    )
    assert kpi.unit_break_even_cop.amount == Decimal("100000.0000")
    assert kpi.biomass_break_even_cop is not None
    assert kpi.biomass_break_even_cop.amount == Decimal("250.0000")

    with pytest.raises(InvariantViolationError):
        factory.register(adapter)

    with pytest.raises(InvariantViolationError):
        factory.resolve(SectorType.AQUACULTURE)


def test_tenant_unit_of_work_requires_uuid() -> None:
    invalid_org_id = cast(UUID, "not-a-uuid")
    with pytest.raises(TypeError):
        TenantUnitOfWork(invalid_org_id)
