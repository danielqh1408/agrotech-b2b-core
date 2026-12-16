from datetime import UTC, datetime
from decimal import Decimal
from types import TracebackType
from uuid import UUID, uuid4

import pytest

from src.modules.production.application.dtos import (
    CloseProductionLotCommand,
    CreateFarmCommand,
    CreateProductionLotCommand,
    ListProductionLotsQuery,
    RecordLivestockEventCommand,
    ReleaseLotOfferCommand,
    ReserveLotOfferCommand,
    TransferWeanedCalvesCommand,
)
from src.modules.production.application.use_cases import (
    CloseProductionLotUseCase,
    CreateFarmUseCase,
    CreateProductionLotUseCase,
    GetProductionLotDetailUseCase,
    ListFarmsUseCase,
    ListProductionLotsUseCase,
    RecordLivestockEventUseCase,
    ReleaseLotOfferUseCase,
    ReserveLotOfferUseCase,
    TransferWeanedCalvesUseCase,
)
from src.modules.production.contracts.events import (
    LIVESTOCK_EVENT_RECORDED_V1,
    LOT_TRANSFERRED_V1,
)
from src.modules.production.domain.entities import Farm, LivestockEvent, ProductionLot
from src.modules.production.domain.enums import (
    LivestockEventType,
    LotStatus,
    LotType,
    MarketLockStatus,
    SectorType,
)
from src.modules.production.domain.exceptions import (
    ClosedLotMutationError,
    DuplicateLotCodeError,
    InsufficientAvailableHeadsError,
    InvalidTransferError,
    LotCloseConflictError,
    UnsupportedVerticalError,
)
from src.modules.production.domain.ports import ProductionUnitOfWorkPort
from src.modules.production.domain.strategies import build_default_vertical_registry
from src.shared.kernel.errors import ConcurrencyConflictError
from src.shared.kernel.events import DomainEvent
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


class InMemoryProductionStore:
    def __init__(self) -> None:
        self.farms: dict[tuple[UUID, UUID], Farm] = {}
        self.lots: dict[tuple[UUID, UUID], ProductionLot] = {}
        self.events: dict[tuple[UUID, UUID], LivestockEvent] = {}
        self.outbox: list[DomainEvent] = []
        self.lock_order: list[UUID] = []


class FakeFarmRepo:
    def __init__(self, store: InMemoryProductionStore, org_id: UUID) -> None:
        self._store = store
        self._org_id = org_id

    async def add(self, farm: Farm) -> Farm:
        self._store.farms[(self._org_id, farm.id)] = farm
        return farm

    async def get_by_id(self, farm_id: UUID) -> Farm | None:
        return self._store.farms.get((self._org_id, farm_id))

    async def list_all(self) -> list[Farm]:
        return [
            farm for (org, _), farm in self._store.farms.items() if org == self._org_id
        ]


class FakeLotRepo:
    def __init__(self, store: InMemoryProductionStore, org_id: UUID) -> None:
        self._store = store
        self._org_id = org_id

    async def add(self, lot: ProductionLot) -> ProductionLot:
        if await self.exists_by_code(lot.code):
            raise DuplicateLotCodeError(f"Duplicate code {lot.code}")
        self._store.lots[(self._org_id, lot.id)] = lot
        return lot

    async def get_by_id(self, lot_id: UUID) -> ProductionLot | None:
        return self._store.lots.get((self._org_id, lot_id))

    async def get_by_id_for_update(self, lot_id: UUID) -> ProductionLot | None:
        self._store.lock_order.append(lot_id)
        return self._store.lots.get((self._org_id, lot_id))

    async def exists_by_code(self, code: str) -> bool:
        return any(
            lot.code == code
            for (org, _), lot in self._store.lots.items()
            if org == self._org_id
        )

    async def list_filtered(
        self,
        *,
        farm_id: UUID | None = None,
        lot_type: LotType | None = None,
        status: LotStatus | None = None,
    ) -> list[ProductionLot]:
        results: list[ProductionLot] = []
        for (org, _), lot in self._store.lots.items():
            if org != self._org_id:
                continue
            if farm_id is not None and lot.farm_id != farm_id:
                continue
            if lot_type is not None and lot.lot_type != lot_type:
                continue
            if status is not None and lot.status != status:
                continue
            results.append(lot)
        return results

    async def update_with_optimistic_lock(
        self,
        lot: ProductionLot,
        *,
        expected_version: int,
    ) -> ProductionLot:
        current = self._store.lots.get((self._org_id, lot.id))
        if current is None or current.version != expected_version:
            raise ConcurrencyConflictError("Optimistic lock mismatch")
        self._store.lots[(self._org_id, lot.id)] = lot
        return lot


class FakeEventRepo:
    def __init__(self, store: InMemoryProductionStore, org_id: UUID) -> None:
        self._store = store
        self._org_id = org_id

    async def add(self, event: LivestockEvent) -> LivestockEvent:
        self._store.events[(self._org_id, event.client_event_id)] = event
        return event

    async def get_by_client_event_id(
        self,
        client_event_id: UUID,
    ) -> LivestockEvent | None:
        return self._store.events.get((self._org_id, client_event_id))

    async def list_by_lot_id(self, lot_id: UUID) -> list[LivestockEvent]:
        return [
            event
            for (org, _), event in self._store.events.items()
            if org == self._org_id and event.lot_id == lot_id
        ]


class FakeOutboxPort:
    def __init__(self, store: InMemoryProductionStore) -> None:
        self._store = store

    async def stage(self, event: DomainEvent) -> None:
        self._store.outbox.append(event)


class FakeProductionUoW:
    def __init__(self, store: InMemoryProductionStore, organization_id: UUID) -> None:
        self._store = store
        self._organization_id = organization_id
        self._farms = FakeFarmRepo(store, organization_id)
        self._lots = FakeLotRepo(store, organization_id)
        self._events = FakeEventRepo(store, organization_id)
        self._outbox = FakeOutboxPort(store)

    @property
    def organization_id(self) -> UUID:
        return self._organization_id

    @property
    def farms(self) -> FakeFarmRepo:
        return self._farms

    @property
    def lots(self) -> FakeLotRepo:
        return self._lots

    @property
    def events(self) -> FakeEventRepo:
        return self._events

    @property
    def outbox(self) -> FakeOutboxPort:
        return self._outbox

    async def __aenter__(self) -> ProductionUnitOfWorkPort:
        return self

    async def __aexit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc_val: BaseException | None,
        _exc_tb: TracebackType | None,
    ) -> None:
        return None


async def test_farm_lot_event_idempotency_and_reservation_use_cases() -> None:
    store = InMemoryProductionStore()
    org_id = uuid4()
    registry = build_default_vertical_registry()

    create_farm_uc = CreateFarmUseCase(registry)
    list_farms_uc = ListFarmsUseCase()
    create_lot_uc = CreateProductionLotUseCase(registry)
    list_lots_uc = ListProductionLotsUseCase()
    detail_uc = GetProductionLotDetailUseCase()
    record_uc = RecordLivestockEventUseCase(registry)
    reserve_uc = ReserveLotOfferUseCase()
    release_uc = ReleaseLotOfferUseCase()
    close_uc = CloseProductionLotUseCase()

    with pytest.raises(UnsupportedVerticalError):
        await create_farm_uc.execute(
            FakeProductionUoW(store, org_id),
            CreateFarmCommand(
                name="Piscicola",
                sector_type=SectorType.AQUACULTURE,
                dane_municipality_code="05001",
                total_area_hectares="10",
            ),
        )

    farm = await create_farm_uc.execute(
        FakeProductionUoW(store, org_id),
        CreateFarmCommand(
            name="Finca La Pradera",
            sector_type=SectorType.LIVESTOCK_BOVINE,
            dane_municipality_code="05001",
            total_area_hectares="120.50",
        ),
    )
    farms = await list_farms_uc.execute(FakeProductionUoW(store, org_id))
    assert len(farms) == 1
    assert farms[0].id == farm.id

    lot = await create_lot_uc.execute(
        FakeProductionUoW(store, org_id),
        CreateProductionLotCommand(
            farm_id=farm.id,
            code="LOTE-CEBA-1",
            lot_type=LotType.FATTENING,
            initial_head_count=10,
            initial_avg_weight_kg=WeightKg(Decimal("320.0000")),
        ),
    )
    assert lot.current_head_count == 10
    assert lot.current_total_weight_kg.value == Decimal("3200.0000")

    with pytest.raises(DuplicateLotCodeError):
        await create_lot_uc.execute(
            FakeProductionUoW(store, org_id),
            CreateProductionLotCommand(
                farm_id=farm.id,
                code="LOTE-CEBA-1",
                lot_type=LotType.FATTENING,
            ),
        )

    purchase_client_id = uuid4()
    now = datetime.now(UTC)
    first_result = await record_uc.execute(
        FakeProductionUoW(store, org_id),
        RecordLivestockEventCommand(
            lot_id=lot.id,
            client_event_id=purchase_client_id,
            event_type=LivestockEventType.PURCHASE,
            head_count=5,
            weight_kg=WeightKg(Decimal("300.0000")),
            unit_cost_cop=MoneyCOP(Decimal("1900000.0000")),
            occurred_at=now,
            expected_version=1,
        ),
    )
    assert first_result.idempotent_replay is False
    assert first_result.lot.current_head_count == 15
    assert first_result.lot.version == 2
    assert len(store.outbox) == 1
    assert store.outbox[0].event_type == LIVESTOCK_EVENT_RECORDED_V1

    replay_result = await record_uc.execute(
        FakeProductionUoW(store, org_id),
        RecordLivestockEventCommand(
            lot_id=lot.id,
            client_event_id=purchase_client_id,
            event_type=LivestockEventType.PURCHASE,
            head_count=5,
            weight_kg=WeightKg(Decimal("300.0000")),
            unit_cost_cop=MoneyCOP(Decimal("1900000.0000")),
            occurred_at=now,
            expected_version=1,
        ),
    )
    assert replay_result.idempotent_replay is True
    assert replay_result.event.id == first_result.event.id
    assert len(store.outbox) == 1

    with pytest.raises(ConcurrencyConflictError):
        await record_uc.execute(
            FakeProductionUoW(store, org_id),
            RecordLivestockEventCommand(
                lot_id=lot.id,
                client_event_id=uuid4(),
                event_type=LivestockEventType.WEIGHING,
                head_count=0,
                weight_kg=WeightKg(Decimal("340.0000")),
                unit_cost_cop=None,
                occurred_at=now,
                expected_version=1,
            ),
        )

    reserved = await reserve_uc.execute(
        FakeProductionUoW(store, org_id),
        ReserveLotOfferCommand(lot_id=lot.id, head_count=10, expected_version=2),
    )
    assert reserved.available_quantity == 5
    assert reserved.committed_quantity == 10
    assert reserved.market_lock_status == MarketLockStatus.RESERVED

    with pytest.raises(InsufficientAvailableHeadsError):
        await record_uc.execute(
            FakeProductionUoW(store, org_id),
            RecordLivestockEventCommand(
                lot_id=lot.id,
                client_event_id=uuid4(),
                event_type=LivestockEventType.SALE,
                head_count=6,
                weight_kg=WeightKg(Decimal("350.0000")),
                unit_cost_cop=MoneyCOP(Decimal("2500000.0000")),
                occurred_at=now,
            ),
        )

    with pytest.raises(LotCloseConflictError):
        await close_uc.execute(
            FakeProductionUoW(store, org_id),
            CloseProductionLotCommand(lot_id=lot.id),
        )

    await release_uc.execute(
        FakeProductionUoW(store, org_id),
        ReleaseLotOfferCommand(lot_id=lot.id, head_count=10),
    )
    await record_uc.execute(
        FakeProductionUoW(store, org_id),
        RecordLivestockEventCommand(
            lot_id=lot.id,
            client_event_id=uuid4(),
            event_type=LivestockEventType.SALE,
            head_count=15,
            weight_kg=WeightKg(Decimal("420.0000")),
            unit_cost_cop=MoneyCOP(Decimal("3100000.0000")),
            occurred_at=now,
        ),
    )
    closed = await close_uc.execute(
        FakeProductionUoW(store, org_id),
        CloseProductionLotCommand(lot_id=lot.id),
    )
    assert closed.status == LotStatus.CLOSED

    with pytest.raises(ClosedLotMutationError):
        await record_uc.execute(
            FakeProductionUoW(store, org_id),
            RecordLivestockEventCommand(
                lot_id=lot.id,
                client_event_id=uuid4(),
                event_type=LivestockEventType.PURCHASE,
                head_count=2,
                weight_kg=None,
                unit_cost_cop=None,
                occurred_at=now,
            ),
        )

    listed_closed = await list_lots_uc.execute(
        FakeProductionUoW(store, org_id),
        ListProductionLotsQuery(status=LotStatus.CLOSED),
    )
    assert [item.id for item in listed_closed] == [lot.id]

    detail = await detail_uc.execute(FakeProductionUoW(store, org_id), lot.id)
    assert len(detail.events) == 2


async def test_transfer_weaned_calves_locking_order_and_idempotency() -> None:
    store = InMemoryProductionStore()
    org_id = uuid4()
    farm_id = uuid4()
    now = datetime.now(UTC)

    small_id = UUID("00000000-0000-0000-0000-000000000001")
    large_id = UUID("ffffffff-ffff-ffff-ffff-ffffffffffff")

    source_lot = ProductionLot.create(
        lot_id=large_id,
        organization_id=org_id,
        farm_id=farm_id,
        code="CRIA-SRC",
        lot_type=LotType.BREEDING,
        initial_head_count=12,
        initial_total_weight_kg=WeightKg(Decimal("2400.0000")),
    )
    dest_lot = ProductionLot.create(
        lot_id=small_id,
        organization_id=org_id,
        farm_id=farm_id,
        code="CEBA-DST",
        lot_type=LotType.FATTENING,
        initial_head_count=4,
        initial_total_weight_kg=WeightKg(Decimal("1200.0000")),
    )
    store.lots[(org_id, source_lot.id)] = source_lot
    store.lots[(org_id, dest_lot.id)] = dest_lot

    transfer_uc = TransferWeanedCalvesUseCase()

    with pytest.raises(InvalidTransferError):
        await transfer_uc.execute(
            FakeProductionUoW(store, org_id),
            TransferWeanedCalvesCommand(
                client_event_id=uuid4(),
                source_lot_id=source_lot.id,
                destination_lot_id=dest_lot.id,
                head_count=3,
                unit_value_cop=MoneyCOP.zero(),
                occurred_at=now,
            ),
        )

    with pytest.raises(InvalidTransferError):
        await transfer_uc.execute(
            FakeProductionUoW(store, org_id),
            TransferWeanedCalvesCommand(
                client_event_id=uuid4(),
                source_lot_id=dest_lot.id,
                destination_lot_id=source_lot.id,
                head_count=2,
                unit_value_cop=MoneyCOP(Decimal("1500000.0000")),
                occurred_at=now,
            ),
        )

    assert store.lock_order == [small_id, large_id]
    store.lock_order.clear()
    transfer_key = uuid4()
    result = await transfer_uc.execute(
        FakeProductionUoW(store, org_id),
        TransferWeanedCalvesCommand(
            client_event_id=transfer_key,
            source_lot_id=source_lot.id,
            destination_lot_id=dest_lot.id,
            head_count=5,
            unit_value_cop=MoneyCOP(Decimal("1400000.0000")),
            avg_weight_kg=WeightKg(Decimal("190.0000")),
            occurred_at=now,
        ),
    )
    assert store.lock_order == [small_id, large_id]
    assert result.idempotent_replay is False
    assert result.source_lot.current_head_count == 7
    assert result.destination_lot.current_head_count == 9
    assert result.destination_lot.current_total_weight_kg.value == Decimal("2150.0000")
    assert result.outbound_event.event_type == LivestockEventType.INTERNAL_TRANSFER_OUT
    assert result.outbound_event.head_delta == -5
    assert result.outbound_event.related_lot_id == dest_lot.id
    assert result.inbound_event.event_type == LivestockEventType.INTERNAL_TRANSFER_IN
    assert result.inbound_event.head_delta == 5
    assert result.inbound_event.related_lot_id == source_lot.id
    assert len(store.outbox) == 1
    assert store.outbox[0].event_type == LOT_TRANSFERRED_V1

    replay = await transfer_uc.execute(
        FakeProductionUoW(store, org_id),
        TransferWeanedCalvesCommand(
            client_event_id=transfer_key,
            source_lot_id=source_lot.id,
            destination_lot_id=dest_lot.id,
            head_count=5,
            unit_value_cop=MoneyCOP(Decimal("1400000.0000")),
            avg_weight_kg=WeightKg(Decimal("190.0000")),
            occurred_at=now,
        ),
    )
    assert replay.idempotent_replay is True
    assert replay.outbound_event.id == result.outbound_event.id
    assert replay.inbound_event.id == result.inbound_event.id
    assert len(store.outbox) == 1
