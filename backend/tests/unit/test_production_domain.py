from datetime import UTC, datetime
from decimal import Decimal
from typing import cast
from uuid import uuid4

import pytest

from src.modules.production.domain.entities import Farm, ProductionLot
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
    InvalidDaneMunicipalityCodeError,
    InvalidProductionFieldError,
    LotCloseConflictError,
    ReservationConflictError,
)
from src.modules.production.domain.strategies import (
    BovineBreedingStrategy,
    BovineFatteningStrategy,
)
from src.modules.production.domain.value_objects import (
    DaneMunicipalityCode,
    derive_market_lock_status,
    derive_transfer_client_event_ids,
    parse_area_hectares,
)
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


def test_dane_municipality_code_validation() -> None:
    assert DaneMunicipalityCode(" 05001 ").value == "05001"
    for bad in ("", "00000", "1234", "123456", "05A01"):
        with pytest.raises(InvalidDaneMunicipalityCodeError):
            DaneMunicipalityCode(bad)


def test_area_hectares_rejects_float_bool_and_non_positive() -> None:
    assert parse_area_hectares("125.55555") == Decimal("125.5556")
    assert parse_area_hectares(10) == Decimal("10.0000")

    with pytest.raises(TypeError):
        parse_area_hectares(cast(Decimal, 12.5))
    with pytest.raises(TypeError):
        parse_area_hectares(cast(Decimal, True))
    with pytest.raises(InvalidProductionFieldError):
        parse_area_hectares("0")
    with pytest.raises(InvalidProductionFieldError):
        parse_area_hectares("-5")


def test_farm_creation_enforces_domain_invariants() -> None:
    farm = Farm.create(
        organization_id=uuid4(),
        name="  Hacienda El Roble  ",
        sector_type=SectorType.LIVESTOCK_BOVINE,
        dane_municipality_code=DaneMunicipalityCode("68001"),
        total_area_hectares="250.75",
    )
    assert farm.name == "Hacienda El Roble"
    assert farm.total_area_hectares == Decimal("250.7500")

    with pytest.raises(InvalidProductionFieldError):
        Farm.create(
            organization_id=uuid4(),
            name="   ",
            sector_type=SectorType.LIVESTOCK_BOVINE,
            dane_municipality_code=DaneMunicipalityCode("68001"),
            total_area_hectares="10",
        )


def test_lot_conservation_reservations_and_market_lock_transitions() -> None:
    lot = ProductionLot.create(
        organization_id=uuid4(),
        farm_id=uuid4(),
        code="CEBA-001",
        lot_type=LotType.FATTENING,
        initial_head_count=20,
        initial_total_weight_kg=WeightKg(Decimal("7000.0000")),
    )
    assert lot.available_quantity == 20
    assert lot.committed_quantity == 0
    assert lot.market_lock_status == MarketLockStatus.UNLOCKED
    assert lot.last_avg_weight_kg.value == Decimal("350.0000")

    partially_reserved = lot.reserve_offer(8)
    assert partially_reserved.available_quantity == 12
    assert partially_reserved.committed_quantity == 8
    assert partially_reserved.market_lock_status == MarketLockStatus.RESERVED
    assert partially_reserved.version == 2

    fully_locked = partially_reserved.reserve_offer(12)
    assert fully_locked.available_quantity == 0
    assert fully_locked.committed_quantity == 20
    assert fully_locked.market_lock_status == MarketLockStatus.LOCKED
    assert fully_locked.version == 3

    with pytest.raises(ReservationConflictError):
        fully_locked.reserve_offer(1)

    released_partial = fully_locked.release_offer(5)
    assert released_partial.available_quantity == 5
    assert released_partial.committed_quantity == 15
    assert released_partial.market_lock_status == MarketLockStatus.RESERVED

    with pytest.raises(ReservationConflictError):
        released_partial.release_offer(16)

    released_all = released_partial.release_offer(15)
    assert released_all.available_quantity == 20
    assert released_all.committed_quantity == 0
    assert released_all.market_lock_status == MarketLockStatus.UNLOCKED

    assert derive_market_lock_status(0, 0) == MarketLockStatus.UNLOCKED


def test_biological_events_and_committed_head_protection() -> None:
    breeding = BovineBreedingStrategy()
    fattening = BovineFatteningStrategy()
    now = datetime.now(UTC)

    breeding_lot = ProductionLot.create(
        organization_id=uuid4(),
        farm_id=uuid4(),
        code="CRIA-001",
        lot_type=LotType.BREEDING,
        initial_head_count=10,
        initial_total_weight_kg=WeightKg(Decimal("4000.0000")),
    )
    lot_after_birth, birth_event = breeding.apply_event(
        breeding_lot,
        event_id=uuid4(),
        client_event_id=uuid4(),
        event_type=LivestockEventType.BIRTH,
        head_count=2,
        weight_kg=WeightKg(Decimal("35.0000")),
        unit_cost_cop=None,
        occurred_at=now,
    )
    assert birth_event.head_delta == 2
    assert lot_after_birth.current_head_count == 12
    assert lot_after_birth.available_quantity == 12
    assert lot_after_birth.current_total_weight_kg.value == Decimal("4070.0000")

    lot_after_wean, wean_event = breeding.apply_event(
        lot_after_birth,
        event_id=uuid4(),
        client_event_id=uuid4(),
        event_type=LivestockEventType.WEANING,
        head_count=2,
        weight_kg=WeightKg(Decimal("180.0000")),
        unit_cost_cop=None,
        occurred_at=now,
    )
    assert wean_event.head_delta == 0
    assert lot_after_wean.current_head_count == 12

    fattening_lot = ProductionLot.create(
        organization_id=uuid4(),
        farm_id=uuid4(),
        code="CEBA-002",
        lot_type=LotType.FATTENING,
        initial_head_count=10,
        initial_total_weight_kg=WeightKg(Decimal("3000.0000")),
    )
    weighed_lot, weigh_event = fattening.apply_event(
        fattening_lot,
        event_id=uuid4(),
        client_event_id=uuid4(),
        event_type=LivestockEventType.WEIGHING,
        head_count=0,
        weight_kg=WeightKg(Decimal("365.5000")),
        unit_cost_cop=None,
        occurred_at=now,
    )
    assert weigh_event.head_delta == 0
    assert weighed_lot.current_head_count == 10
    assert weighed_lot.last_avg_weight_kg.value == Decimal("365.5000")
    assert weighed_lot.current_total_weight_kg.value == Decimal("3655.0000")

    reserved_lot = weighed_lot.reserve_offer(4)
    assert reserved_lot.available_quantity == 6
    with pytest.raises(InsufficientAvailableHeadsError):
        fattening.apply_event(
            reserved_lot,
            event_id=uuid4(),
            client_event_id=uuid4(),
            event_type=LivestockEventType.SALE,
            head_count=7,
            weight_kg=WeightKg(Decimal("370.0000")),
            unit_cost_cop=MoneyCOP(Decimal("2500000.0000")),
            occurred_at=now,
        )

    after_death, death_event = fattening.apply_event(
        reserved_lot,
        event_id=uuid4(),
        client_event_id=uuid4(),
        event_type=LivestockEventType.DEATH,
        head_count=1,
        weight_kg=None,
        unit_cost_cop=None,
        occurred_at=now,
    )
    assert death_event.head_delta == -1
    assert after_death.current_head_count == 9
    assert after_death.available_quantity == 5
    assert after_death.committed_quantity == 4


def test_close_lot_invariants_and_deterministic_transfer_ids() -> None:
    lot = ProductionLot.create(
        organization_id=uuid4(),
        farm_id=uuid4(),
        code="CLOSE-01",
        lot_type=LotType.FATTENING,
        initial_head_count=5,
        initial_total_weight_kg=WeightKg(Decimal("1500.0000")),
    )
    with pytest.raises(LotCloseConflictError):
        lot.close()

    reserved = lot.reserve_offer(5)
    with pytest.raises(LotCloseConflictError):
        reserved.close()

    released = reserved.release_offer(5)
    emptied = released.apply_biological_delta(
        head_delta=-5,
        new_total_weight_kg=WeightKg.zero(),
    )
    closed = emptied.close()
    assert closed.status == LotStatus.CLOSED
    assert closed.closed_at is not None

    with pytest.raises(ClosedLotMutationError):
        closed.close()
    with pytest.raises(ClosedLotMutationError):
        closed.reserve_offer(1)

    req_id = uuid4()
    out_a, in_a = derive_transfer_client_event_ids(req_id)
    out_b, in_b = derive_transfer_client_event_ids(req_id)
    assert out_a == out_b
    assert in_a == in_b
    assert out_a != in_a
    assert out_a != req_id
