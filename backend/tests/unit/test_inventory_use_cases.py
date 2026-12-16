from datetime import UTC, date, datetime
from decimal import Decimal
from types import TracebackType
from uuid import UUID, uuid4

import pytest

from src.modules.inventory.application import (
    CreateInventoryItemCommand,
    CreateInventoryItemUseCase,
    GetInventoryItemDetailUseCase,
    ListInventoryItemsQuery,
    ListInventoryItemsUseCase,
    ListInventoryMovementsUseCase,
    RecordInventoryAdjustmentCommand,
    RecordInventoryAdjustmentUseCase,
    RecordInventoryConsumptionCommand,
    RecordInventoryConsumptionUseCase,
    RecordInventoryPurchaseCommand,
    RecordInventoryPurchaseUseCase,
)
from src.modules.inventory.contracts import INVENTORY_CONSUMED_V1, InventoryConsumedV1
from src.modules.inventory.domain import (
    ClosedTargetLotError,
    ConcurrencyConflictError,
    DuplicateClientEventError,
    DuplicateInventoryItemError,
    InsufficientStockError,
    InventoryItem,
    InventoryItemNotFoundError,
    InventoryMovement,
    InventoryUnitOfWorkPort,
    TargetLotNotFoundError,
)
from src.modules.production.contracts import (
    FarmSnapshot,
    LivestockEventSnapshot,
    LotSnapshot,
)
from src.modules.production.domain.enums import LotStatus, LotType, MarketLockStatus
from src.shared.kernel.events import DomainEvent
from src.shared.kernel.value_objects import MoneyCOP, Quantity, WeightKg


class _FakeItemRepo:
    def __init__(self, uow: "_FakeInventoryUoW") -> None:
        self._uow = uow

    async def add(self, item: InventoryItem) -> InventoryItem:
        if await self.exists_by_sku(item.sku):
            raise DuplicateInventoryItemError(f"Duplicate SKU '{item.sku}'")
        self._uow.items_store[item.id] = item
        return item

    async def get_by_id(self, item_id: UUID) -> InventoryItem | None:
        return self._uow.items_store.get(item_id)

    async def get_by_id_for_update(self, item_id: UUID) -> InventoryItem | None:
        return self._uow.items_store.get(item_id)

    async def exists_by_sku(self, sku: str) -> bool:
        return any(item.sku == sku for item in self._uow.items_store.values())

    async def list_all(self, *, low_stock_only: bool = False) -> list[InventoryItem]:
        items = list(self._uow.items_store.values())
        if low_stock_only:
            return [item for item in items if item.is_low_stock]
        return items

    async def update_with_optimistic_lock(
        self,
        item: InventoryItem,
        *,
        expected_version: int,
    ) -> InventoryItem:
        current = self._uow.items_store.get(item.id)
        if current is None or current.version != expected_version:
            raise ConcurrencyConflictError("Version conflict")
        self._uow.items_store[item.id] = item
        return item


class _FakeMovementRepo:
    def __init__(self, uow: "_FakeInventoryUoW") -> None:
        self._uow = uow

    async def add(self, movement: InventoryMovement) -> InventoryMovement:
        if movement.client_event_id in self._uow.movements_by_client_event:
            raise DuplicateClientEventError("Duplicate client_event_id")
        self._uow.movements_by_client_event[movement.client_event_id] = movement
        self._uow.movements_list.append(movement)
        return movement

    async def get_by_client_event_id(
        self,
        client_event_id: UUID,
    ) -> InventoryMovement | None:
        return self._uow.movements_by_client_event.get(client_event_id)

    async def list_by_item_id(self, item_id: UUID) -> list[InventoryMovement]:
        return [m for m in self._uow.movements_list if m.item_id == item_id]


class _FakeOutbox:
    def __init__(self, uow: "_FakeInventoryUoW") -> None:
        self._uow = uow

    async def stage(self, event: DomainEvent) -> None:
        self._uow.staged_events.append(event)


class _FakeInventoryUoW:
    def __init__(self, organization_id: UUID) -> None:
        self._organization_id = organization_id
        self.items_store: dict[UUID, InventoryItem] = {}
        self.movements_by_client_event: dict[UUID, InventoryMovement] = {}
        self.movements_list: list[InventoryMovement] = []
        self.staged_events: list[DomainEvent] = []
        self._items = _FakeItemRepo(self)
        self._movements = _FakeMovementRepo(self)
        self._outbox = _FakeOutbox(self)

    @property
    def organization_id(self) -> UUID:
        return self._organization_id

    @property
    def items(self) -> _FakeItemRepo:
        return self._items

    @property
    def movements(self) -> _FakeMovementRepo:
        return self._movements

    @property
    def outbox(self) -> _FakeOutbox:
        return self._outbox

    async def __aenter__(self) -> InventoryUnitOfWorkPort:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        return None


class _FakeProductionQuery:
    def __init__(self) -> None:
        self.lots: dict[tuple[UUID, UUID], LotSnapshot] = {}

    async def get_farm(self, organization_id: UUID, farm_id: UUID) -> FarmSnapshot | None:
        return None

    async def list_farms(self, organization_id: UUID) -> list[FarmSnapshot]:
        return []

    async def get_lot(self, organization_id: UUID, lot_id: UUID) -> LotSnapshot | None:
        return self.lots.get((organization_id, lot_id))

    async def list_active_lots(
        self,
        organization_id: UUID,
        *,
        farm_id: UUID | None = None,
    ) -> list[LotSnapshot]:
        return []

    async def list_lot_events(
        self,
        organization_id: UUID,
        lot_id: UUID,
    ) -> list[LivestockEventSnapshot]:
        return []


def _make_lot(
    *,
    org_id: UUID,
    farm_id: UUID,
    lot_id: UUID,
    status: LotStatus = LotStatus.ACTIVE,
) -> LotSnapshot:
    now = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)
    return LotSnapshot(
        id=lot_id,
        organization_id=org_id,
        farm_id=farm_id,
        code="CEBA-01",
        lot_type=LotType.FATTENING,
        status=status,
        current_head_count=20,
        available_quantity=20,
        committed_quantity=0,
        market_lock_status=MarketLockStatus.UNLOCKED,
        current_total_weight_kg=WeightKg(Decimal("6000.0000")),
        last_avg_weight_kg=WeightKg(Decimal("300.0000")),
        version=1,
        opened_at=now,
        closed_at=now if status == LotStatus.CLOSED else None,
    )


async def test_create_list_detail_and_duplicate_sku() -> None:
    org_id = uuid4()
    uow = _FakeInventoryUoW(org_id)
    create_uc = CreateInventoryItemUseCase()
    list_uc = ListInventoryItemsUseCase()
    detail_uc = GetInventoryItemDetailUseCase()

    created = await create_uc.execute(
        uow,
        CreateInventoryItemCommand(
            sku="  sal-08 ",
            name="Sal Mineralizada",
            unit_of_measure="kg",
            min_stock_alert=Quantity(Decimal("10.0000")),
        ),
    )
    assert created.sku == "SAL-08"
    assert created.unit_of_measure == "KG"
    assert created.is_low_stock is True

    with pytest.raises(DuplicateInventoryItemError):
        await create_uc.execute(
            uow,
            CreateInventoryItemCommand(
                sku="SAL-08",
                name="Otra Sal",
                unit_of_measure="KG",
            ),
        )

    listed = await list_uc.execute(uow, ListInventoryItemsQuery(low_stock_only=True))
    assert len(listed) == 1
    assert listed[0].id == created.id

    detail = await detail_uc.execute(uow, created.id)
    assert detail.item.id == created.id
    assert detail.movements == []

    with pytest.raises(InventoryItemNotFoundError):
        await detail_uc.execute(uow, uuid4())


async def test_purchase_consumption_outbox_replay_and_adjustments() -> None:
    org_id = uuid4()
    farm_id = uuid4()
    active_lot_id = uuid4()
    closed_lot_id = uuid4()
    uow = _FakeInventoryUoW(org_id)
    prod_query = _FakeProductionQuery()
    prod_query.lots[(org_id, active_lot_id)] = _make_lot(
        org_id=org_id,
        farm_id=farm_id,
        lot_id=active_lot_id,
        status=LotStatus.ACTIVE,
    )
    prod_query.lots[(org_id, closed_lot_id)] = _make_lot(
        org_id=org_id,
        farm_id=farm_id,
        lot_id=closed_lot_id,
        status=LotStatus.CLOSED,
    )

    create_uc = CreateInventoryItemUseCase()
    purchase_uc = RecordInventoryPurchaseUseCase()
    consume_uc = RecordInventoryConsumptionUseCase(production_query=prod_query)
    adjust_uc = RecordInventoryAdjustmentUseCase()
    movements_uc = ListInventoryMovementsUseCase()
    now = datetime(2026, 12, 15, 16, 0, tzinfo=UTC)

    item = await create_uc.execute(
        uow,
        CreateInventoryItemCommand(
            sku="CONC-01",
            name="Concentrado Engorde",
            unit_of_measure="KG",
            min_stock_alert=Quantity(Decimal("5.0000")),
        ),
    )

    purchase_event_id = uuid4()
    p1 = await purchase_uc.execute(
        uow,
        RecordInventoryPurchaseCommand(
            item_id=item.id,
            client_event_id=purchase_event_id,
            quantity=Quantity(Decimal("10.0000")),
            unit_cost_cop=MoneyCOP(Decimal("2000.0000")),
            occurred_at=now,
            expected_version=1,
        ),
    )
    assert p1.idempotent_replay is False
    assert p1.item.current_stock == Quantity(Decimal("10.0000"))
    assert p1.item.is_low_stock is False
    assert uow.staged_events == []

    p1_replay = await purchase_uc.execute(
        uow,
        RecordInventoryPurchaseCommand(
            item_id=item.id,
            client_event_id=purchase_event_id,
            quantity=Quantity(Decimal("10.0000")),
            unit_cost_cop=MoneyCOP(Decimal("2000.0000")),
            occurred_at=now,
        ),
    )
    assert p1_replay.idempotent_replay is True
    assert p1_replay.movement.id == p1.movement.id
    assert len(uow.movements_list) == 1

    with pytest.raises(ConcurrencyConflictError):
        await purchase_uc.execute(
            uow,
            RecordInventoryPurchaseCommand(
                item_id=item.id,
                client_event_id=uuid4(),
                quantity=Quantity(Decimal("5.0000")),
                unit_cost_cop=MoneyCOP(Decimal("2500.0000")),
                occurred_at=now,
                expected_version=1,
            ),
        )

    with pytest.raises(TargetLotNotFoundError):
        await consume_uc.execute(
            uow,
            RecordInventoryConsumptionCommand(
                item_id=item.id,
                client_event_id=uuid4(),
                quantity=Quantity(Decimal("2.0000")),
                target_lot_id=uuid4(),
                occurred_at=now,
            ),
        )

    with pytest.raises(ClosedTargetLotError):
        await consume_uc.execute(
            uow,
            RecordInventoryConsumptionCommand(
                item_id=item.id,
                client_event_id=uuid4(),
                quantity=Quantity(Decimal("2.0000")),
                target_lot_id=closed_lot_id,
                occurred_at=now,
            ),
        )

    with pytest.raises(InsufficientStockError):
        await consume_uc.execute(
            uow,
            RecordInventoryConsumptionCommand(
                item_id=item.id,
                client_event_id=uuid4(),
                quantity=Quantity(Decimal("15.0000")),
                target_lot_id=active_lot_id,
                occurred_at=now,
            ),
        )
    assert len(uow.movements_list) == 1
    assert uow.staged_events == []

    consume_event_id = uuid4()
    c1 = await consume_uc.execute(
        uow,
        RecordInventoryConsumptionCommand(
            item_id=item.id,
            client_event_id=consume_event_id,
            quantity=Quantity(Decimal("10.0000")),
            target_lot_id=active_lot_id,
            occurred_at=now,
            notes="Racion completa",
        ),
    )
    assert c1.idempotent_replay is False
    assert c1.item.current_stock == Quantity.zero()
    assert c1.item.avg_unit_cost_cop == MoneyCOP(Decimal("2000.0000"))
    assert c1.item.is_low_stock is True
    assert len(uow.staged_events) == 1
    staged = uow.staged_events[0]
    assert staged.event_type == INVENTORY_CONSUMED_V1
    parsed_event = InventoryConsumedV1.from_domain_event(staged)
    assert parsed_event.farm_id == farm_id
    assert parsed_event.movement_date == date(2026, 12, 15)
    assert parsed_event.total_cost_cop == MoneyCOP.from_total(Decimal("20000.00"))

    c1_replay = await consume_uc.execute(
        uow,
        RecordInventoryConsumptionCommand(
            item_id=item.id,
            client_event_id=consume_event_id,
            quantity=Quantity(Decimal("10.0000")),
            target_lot_id=active_lot_id,
            occurred_at=now,
        ),
    )
    assert c1_replay.idempotent_replay is True
    assert c1_replay.movement.id == c1.movement.id
    assert len(uow.staged_events) == 1

    with pytest.raises(DuplicateClientEventError):
        await adjust_uc.execute(
            uow,
            RecordInventoryAdjustmentCommand(
                item_id=item.id,
                client_event_id=consume_event_id,
                quantity_delta=Decimal("1.0000"),
                occurred_at=now,
            ),
        )

    a1 = await adjust_uc.execute(
        uow,
        RecordInventoryAdjustmentCommand(
            item_id=item.id,
            client_event_id=uuid4(),
            quantity_delta=Decimal("4.0000"),
            occurred_at=now,
            notes="Conteo fisico",
        ),
    )
    assert a1.item.current_stock == Quantity(Decimal("4.0000"))
    assert a1.item.avg_unit_cost_cop == MoneyCOP(Decimal("2000.0000"))
    assert len(uow.staged_events) == 1

    movs = await movements_uc.execute(uow, item.id)
    assert len(movs) == 3
