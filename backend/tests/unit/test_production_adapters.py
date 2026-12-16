from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import ENUM as PG_ENUM
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.production.contracts import (
    LIVESTOCK_EVENT_RECORDED_V1,
    LOT_TRANSFERRED_V1,
    LivestockEventRecordedV1,
    LotTransferredV1,
    ProductionQueryPort,
)
from src.modules.production.domain.entities import LivestockEvent, ProductionLot
from src.modules.production.domain.enums import LivestockEventType, LotType
from src.modules.production.domain.exceptions import (
    DuplicateClientEventError,
    DuplicateLotCodeError,
    FarmNotFoundError,
)
from src.modules.production.infrastructure.models import (
    FarmModel,
    LivestockEventModel,
    ProductionLotModel,
)
from src.modules.production.infrastructure.query_adapter import SqlAlchemyProductionQueryAdapter
from src.modules.production.infrastructure.repository import (
    SqlAlchemyLivestockEventRepository,
    SqlAlchemyProductionLotRepository,
)
from src.shared.kernel.errors import ConcurrencyConflictError
from src.shared.kernel.events import DomainEvent
from src.shared.kernel.value_objects import MoneyCOP, WeightKg
from src.shared.outbox import EventRegistry, InProcessOutboxPump, OutboxEventModel


class _FakeConstraintOrigError(Exception):
    def __init__(self, constraint_name: str) -> None:
        super().__init__(constraint_name)
        self.constraint_name = constraint_name


class _FakeLotSession:
    def __init__(
        self,
        *,
        scalar_result: Any = None,
        integrity_constraint: str | None = None,
    ) -> None:
        self._scalar_result = scalar_result
        self._integrity_constraint = integrity_constraint

    def add(self, _obj: Any) -> None:
        return None

    async def flush(self) -> None:
        if self._integrity_constraint is not None:
            raise IntegrityError(
                statement="INSERT",
                params={},
                orig=_FakeConstraintOrigError(self._integrity_constraint),
            )

    async def scalar(self, _stmt: Any) -> Any:
        return self._scalar_result


def test_orm_models_align_with_migration_001() -> None:
    farm_table = FarmModel.__table__
    lot_table = ProductionLotModel.__table__
    event_table = LivestockEventModel.__table__

    assert farm_table.schema == "production"
    assert lot_table.schema == "production"
    assert event_table.schema == "production"

    sector_enum = cast(PG_ENUM, FarmModel.sector_type.property.columns[0].type)
    assert sector_enum.name == "sector_type_enum"
    assert sector_enum.schema == "production"
    assert sector_enum.create_type is False

    lot_type_enum = cast(PG_ENUM, ProductionLotModel.lot_type.property.columns[0].type)
    status_enum = cast(PG_ENUM, ProductionLotModel.status.property.columns[0].type)
    lock_enum = cast(PG_ENUM, ProductionLotModel.market_lock_status.property.columns[0].type)
    assert (lot_type_enum.name, lot_type_enum.create_type) == ("lot_type_enum", False)
    assert (status_enum.name, status_enum.create_type) == ("lot_status_enum", False)
    assert (lock_enum.name, lock_enum.create_type) == ("market_lock_status_enum", False)

    event_enum = cast(PG_ENUM, LivestockEventModel.event_type.property.columns[0].type)
    assert (event_enum.name, event_enum.schema, event_enum.create_type) == (
        "livestock_event_type_enum",
        "production",
        False,
    )

    lot_constraints = {c.name for c in lot_table.constraints}
    assert {
        "ck_production_lots_non_negative_quantities",
        "ck_production_lots_quantity_conservation",
        "ck_production_lots_non_negative_weight",
        "uq_production_lots_org_farm_code",
    }.issubset(lot_constraints)

    event_uniques = {
        c.name for c in event_table.constraints if isinstance(c, UniqueConstraint)
    }
    assert "uq_livestock_events_org_client_event" in event_uniques

    farm_checks = {
        c.name for c in farm_table.constraints if isinstance(c, CheckConstraint)
    }
    assert "ck_farms_non_negative_area" in farm_checks


@pytest.mark.parametrize(
    ("constraint_name", "expected_exc"),
    [
        ("uq_production_lots_org_farm_code", DuplicateLotCodeError),
        ("fk_production_lots_farm_id", FarmNotFoundError),
    ],
)
async def test_lot_repository_translates_integrity_errors(
    constraint_name: str,
    expected_exc: type[Exception],
) -> None:
    session = cast(AsyncSession, _FakeLotSession(integrity_constraint=constraint_name))
    org_id = uuid4()
    repo = SqlAlchemyProductionLotRepository(session, org_id)
    lot = ProductionLot.create(
        organization_id=org_id,
        farm_id=uuid4(),
        code="LOT-01",
        lot_type=LotType.FATTENING,
    )
    with pytest.raises(expected_exc):
        await repo.add(lot)


async def test_lot_repository_raises_concurrency_conflict_on_stale_version() -> None:
    session = cast(AsyncSession, _FakeLotSession(scalar_result=None))
    org_id = uuid4()
    repo = SqlAlchemyProductionLotRepository(session, org_id)
    lot = ProductionLot.create(
        organization_id=org_id,
        farm_id=uuid4(),
        code="LOT-02",
        lot_type=LotType.FATTENING,
    )
    with pytest.raises(ConcurrencyConflictError):
        await repo.update_with_optimistic_lock(lot, expected_version=1)


async def test_event_repository_translates_duplicate_client_event_id() -> None:
    session = cast(
        AsyncSession,
        _FakeLotSession(integrity_constraint="uq_livestock_events_org_client_event"),
    )
    org_id = uuid4()
    repo = SqlAlchemyLivestockEventRepository(session, org_id)
    event = LivestockEvent(
        id=uuid4(),
        organization_id=org_id,
        lot_id=uuid4(),
        client_event_id=uuid4(),
        event_type=LivestockEventType.BIRTH,
        head_delta=2,
        weight_kg=WeightKg(Decimal("34.0000")),
        unit_cost_cop=None,
        related_lot_id=None,
        notes=None,
        occurred_at=datetime.now(UTC),
        created_at=datetime.now(UTC),
    )
    with pytest.raises(DuplicateClientEventError):
        await repo.add(event)


def test_outbox_event_contracts_roundtrip_and_query_protocol() -> None:
    query_adapter = SqlAlchemyProductionQueryAdapter()
    assert isinstance(query_adapter, ProductionQueryPort)

    now = datetime.now(UTC)
    recorded = LivestockEventRecordedV1(
        event_id=uuid4(),
        organization_id=uuid4(),
        lot_id=uuid4(),
        client_event_id=uuid4(),
        livestock_event_id=uuid4(),
        event_type=LivestockEventType.PURCHASE,
        head_delta=15,
        weight_kg=WeightKg(Decimal("240.1250")),
        unit_cost_cop=MoneyCOP(Decimal("1850000.0000")),
        current_head_count=15,
        available_quantity=15,
        current_total_weight_kg=WeightKg(Decimal("3601.8750")),
        occurred_at=now,
    )
    domain_recorded = recorded.to_domain_event()
    assert domain_recorded.event_type == LIVESTOCK_EVENT_RECORDED_V1
    assert isinstance(domain_recorded.payload["weight_kg"], str)
    assert isinstance(domain_recorded.payload["unit_cost_cop"], str)
    assert LivestockEventRecordedV1.from_domain_event(domain_recorded) == recorded

    transferred = LotTransferredV1(
        event_id=uuid4(),
        organization_id=recorded.organization_id,
        client_event_id=uuid4(),
        source_lot_id=uuid4(),
        destination_lot_id=uuid4(),
        outbound_event_id=uuid4(),
        inbound_event_id=uuid4(),
        head_count=10,
        avg_weight_kg=WeightKg(Decimal("195.5000")),
        total_transferred_weight_kg=WeightKg(Decimal("1955.0000")),
        unit_value_cop=MoneyCOP(Decimal("1400000.0000")),
        total_transfer_value_cop=MoneyCOP(Decimal("14000000.0000")),
        occurred_at=now,
    )
    domain_transferred = transferred.to_domain_event()
    assert domain_transferred.event_type == LOT_TRANSFERRED_V1
    assert LotTransferredV1.from_domain_event(domain_transferred) == transferred


class _FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self) -> "_FakeResult":
        return self

    def all(self) -> list[Any]:
        return self._items


class _FakeSavepoint:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, _exc_type: Any, _exc_val: Any, _exc_tb: Any) -> None:
        return None


class _FakePumpSession:
    def __init__(self, events: list[OutboxEventModel]) -> None:
        self._events = events
        self.added: list[Any] = []

    async def begin(self) -> None:
        return None

    def begin_nested(self) -> _FakeSavepoint:
        return _FakeSavepoint()

    async def execute(self, stmt: Any) -> _FakeResult:
        sql_text = str(stmt)
        if "outbox_events" in sql_text:
            return _FakeResult(self._events)
        return _FakeResult([])

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def close(self) -> None:
        return None


async def test_in_process_outbox_pump_drains_production_events() -> None:
    org_id = uuid4()
    domain_event = LotTransferredV1(
        event_id=uuid4(),
        organization_id=org_id,
        client_event_id=uuid4(),
        source_lot_id=uuid4(),
        destination_lot_id=uuid4(),
        outbound_event_id=uuid4(),
        inbound_event_id=uuid4(),
        head_count=5,
        avg_weight_kg=WeightKg(Decimal("180.0000")),
        total_transferred_weight_kg=WeightKg(Decimal("900.0000")),
        unit_value_cop=MoneyCOP(Decimal("1200000.0000")),
        total_transfer_value_cop=MoneyCOP(Decimal("6000000.0000")),
        occurred_at=datetime.now(UTC),
    ).to_domain_event()

    event_row = OutboxEventModel(
        id=domain_event.event_id,
        organization_id=org_id,
        event_type=domain_event.event_type,
        aggregate_type=domain_event.aggregate_type,
        aggregate_id=domain_event.aggregate_id,
        payload=domain_event.payload,
        occurred_at=domain_event.occurred_at,
        created_at=domain_event.occurred_at,
    )
    fake_session = _FakePumpSession([event_row])

    delivered: list[UUID] = []

    async def _consumer(_session: AsyncSession, evt: DomainEvent) -> None:
        parsed = LotTransferredV1.from_domain_event(evt)
        delivered.append(parsed.event_id)

    registry = EventRegistry()
    registry.register(LOT_TRANSFERRED_V1, "finance.transfer_handler", _consumer)
    pump = InProcessOutboxPump(
        registry=registry,
        session_factory=cast(async_sessionmaker[AsyncSession], lambda: fake_session),
    )

    processed = await pump.drain_for_organization(org_id)
    assert processed == 1
    assert delivered == [domain_event.event_id]
    assert len(fake_session.added) == 1
