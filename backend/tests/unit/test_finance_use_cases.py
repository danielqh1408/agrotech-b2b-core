from datetime import UTC, date, datetime
from decimal import Decimal
from types import TracebackType
from uuid import UUID, uuid4

import pytest

from src.modules.finance.application import (
    CreateCapexAssetCommand,
    CreateCapexAssetUseCase,
    DeactivateCapexAssetCommand,
    DeactivateCapexAssetUseCase,
    GetLotFinancialSummaryQuery,
    GetLotFinancialSummaryUseCase,
    HandleInventoryConsumedEventUseCase,
    ListCapexAssetsQuery,
    ListCapexAssetsUseCase,
    ListLotExpensesQuery,
    ListLotExpensesUseCase,
    RecordLotExpenseCommand,
    RecordLotExpenseUseCase,
    SimulateLotSaleMarginCommand,
    SimulateLotSaleMarginUseCase,
)
from src.modules.finance.domain import (
    CapexAllocationMethod,
    CapexAsset,
    CapexAssetNotFoundError,
    ClosedTargetLotError,
    ConcurrencyConflictError,
    DuplicateClientEventError,
    DuplicateSourceEventError,
    ExpenseCategory,
    FinanceUnitOfWorkPort,
    LotExpense,
    MarginSimulationBasis,
    ReservedExpenseCategoryError,
    TargetLotNotFoundError,
)
from src.modules.inventory.contracts import InventoryConsumedV1
from src.modules.production.contracts import (
    FarmSnapshot,
    LivestockEventSnapshot,
    LotSnapshot,
)
from src.modules.production.domain.enums import (
    LivestockEventType,
    LotStatus,
    LotType,
    MarketLockStatus,
)
from src.shared.kernel.errors import InvariantViolationError
from src.shared.kernel.value_objects import MoneyCOP, Quantity, WeightKg


class InMemoryFinanceStore:
    def __init__(self) -> None:
        self.expenses: dict[tuple[UUID, UUID], LotExpense] = {}
        self.expenses_by_client: dict[tuple[UUID, UUID], LotExpense] = {}
        self.expenses_by_source: dict[tuple[UUID, UUID], LotExpense] = {}
        self.capex_assets: dict[tuple[UUID, UUID], CapexAsset] = {}
        self.lots: dict[tuple[UUID, UUID], LotSnapshot] = {}
        self.events: dict[tuple[UUID, UUID], list[LivestockEventSnapshot]] = {}
        self.simulate_duplicate_source_race = False


class FakeExpenseRepo:
    def __init__(self, store: InMemoryFinanceStore, org_id: UUID) -> None:
        self._store = store
        self._org_id = org_id

    async def add(self, expense: LotExpense) -> LotExpense:
        if self._store.simulate_duplicate_source_race and expense.source_event_id is not None:
            self._store.simulate_duplicate_source_race = False
            self._store.expenses[(self._org_id, expense.id)] = expense
            self._store.expenses_by_client[(self._org_id, expense.client_event_id)] = expense
            self._store.expenses_by_source[(self._org_id, expense.source_event_id)] = expense
            raise DuplicateSourceEventError("Race condition")
        if (self._org_id, expense.client_event_id) in self._store.expenses_by_client:
            raise DuplicateClientEventError("Duplicate client_event_id")
        if (
            expense.source_event_id is not None
            and (self._org_id, expense.source_event_id) in self._store.expenses_by_source
        ):
            raise DuplicateSourceEventError("Duplicate source_event_id")
        self._store.expenses[(self._org_id, expense.id)] = expense
        self._store.expenses_by_client[(self._org_id, expense.client_event_id)] = expense
        if expense.source_event_id is not None:
            self._store.expenses_by_source[(self._org_id, expense.source_event_id)] = expense
        return expense

    async def get_by_id(self, expense_id: UUID) -> LotExpense | None:
        return self._store.expenses.get((self._org_id, expense_id))

    async def get_by_client_event_id(
        self,
        client_event_id: UUID,
    ) -> LotExpense | None:
        return self._store.expenses_by_client.get((self._org_id, client_event_id))

    async def get_by_source_event_id(
        self,
        source_event_id: UUID,
    ) -> LotExpense | None:
        return self._store.expenses_by_source.get((self._org_id, source_event_id))

    async def list_by_lot_id(
        self,
        lot_id: UUID,
        *,
        category: ExpenseCategory | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> list[LotExpense]:
        items = [
            expense
            for (org, _), expense in self._store.expenses.items()
            if org == self._org_id and expense.lot_id == lot_id
        ]
        if category is not None:
            items = [item for item in items if item.category == category]
        if from_date is not None:
            items = [item for item in items if item.incurred_on >= from_date]
        if to_date is not None:
            items = [item for item in items if item.incurred_on <= to_date]
        return sorted(items, key=lambda item: (item.incurred_on, item.created_at, item.id))


class FakeCapexRepo:
    def __init__(self, store: InMemoryFinanceStore, org_id: UUID) -> None:
        self._store = store
        self._org_id = org_id

    async def add(self, asset: CapexAsset) -> CapexAsset:
        self._store.capex_assets[(self._org_id, asset.id)] = asset
        return asset

    async def get_by_id(self, asset_id: UUID) -> CapexAsset | None:
        return self._store.capex_assets.get((self._org_id, asset_id))

    async def get_by_id_for_update(self, asset_id: UUID) -> CapexAsset | None:
        return self._store.capex_assets.get((self._org_id, asset_id))

    async def list_all(
        self,
        *,
        target_lot_id: UUID | None = None,
    ) -> list[CapexAsset]:
        items = [
            asset
            for (org, _), asset in self._store.capex_assets.items()
            if org == self._org_id
        ]
        if target_lot_id is not None:
            items = [item for item in items if item.target_lot_id == target_lot_id]
        return sorted(items, key=lambda item: (item.start_date, item.created_at, item.id))

    async def delete_with_optimistic_lock(
        self,
        asset_id: UUID,
        *,
        expected_version: int,
    ) -> None:
        current = self._store.capex_assets.get((self._org_id, asset_id))
        if current is None or current.version != expected_version:
            raise ConcurrencyConflictError("Version conflict")
        del self._store.capex_assets[(self._org_id, asset_id)]


class FakeFinanceUoW:
    def __init__(self, store: InMemoryFinanceStore, organization_id: UUID) -> None:
        self._organization_id = organization_id
        self._expenses = FakeExpenseRepo(store, organization_id)
        self._capex_assets = FakeCapexRepo(store, organization_id)

    @property
    def organization_id(self) -> UUID:
        return self._organization_id

    @property
    def expenses(self) -> FakeExpenseRepo:
        return self._expenses

    @property
    def capex_assets(self) -> FakeCapexRepo:
        return self._capex_assets

    async def __aenter__(self) -> FinanceUnitOfWorkPort:
        return self

    async def __aexit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc_val: BaseException | None,
        _exc_tb: TracebackType | None,
    ) -> None:
        return None


class FakeProductionQuery:
    def __init__(self, store: InMemoryFinanceStore) -> None:
        self._store = store

    async def get_farm(self, _org_id: UUID, _farm_id: UUID) -> FarmSnapshot | None:
        return None

    async def list_farms(self, _org_id: UUID) -> list[FarmSnapshot]:
        return []

    async def get_lot(self, org_id: UUID, lot_id: UUID) -> LotSnapshot | None:
        return self._store.lots.get((org_id, lot_id))

    async def list_active_lots(
        self,
        org_id: UUID,
        *,
        farm_id: UUID | None = None,
    ) -> list[LotSnapshot]:
        return [
            lot
            for (org, _), lot in self._store.lots.items()
            if org == org_id
            and lot.status == LotStatus.ACTIVE
            and (farm_id is None or lot.farm_id == farm_id)
        ]

    async def list_lot_events(
        self,
        org_id: UUID,
        lot_id: UUID,
    ) -> list[LivestockEventSnapshot]:
        return list(self._store.events.get((org_id, lot_id), []))


def _seed_lot(
    store: InMemoryFinanceStore,
    *,
    org_id: UUID,
    farm_id: UUID,
    lot_id: UUID,
    lot_type: LotType = LotType.FATTENING,
    status: LotStatus = LotStatus.ACTIVE,
    heads: int = 20,
    total_weight_kg: Decimal = Decimal("6000.0000"),
    opened_at: datetime = datetime(2026, 12, 1, 8, 0, tzinfo=UTC),
) -> LotSnapshot:
    lot = LotSnapshot(
        id=lot_id,
        organization_id=org_id,
        farm_id=farm_id,
        code="CEBA-10",
        lot_type=lot_type,
        status=status,
        current_head_count=heads,
        available_quantity=heads,
        committed_quantity=0,
        market_lock_status=MarketLockStatus.UNLOCKED,
        current_total_weight_kg=WeightKg(total_weight_kg),
        last_avg_weight_kg=(
            WeightKg(total_weight_kg / Decimal(heads)) if heads > 0 else WeightKg.zero()
        ),
        version=1,
        opened_at=opened_at,
        closed_at=opened_at if status == LotStatus.CLOSED else None,
    )
    store.lots[(org_id, lot_id)] = lot
    return lot


async def test_record_and_list_lot_expenses_use_cases() -> None:
    store = InMemoryFinanceStore()
    org_id = uuid4()
    farm_id = uuid4()
    active_lot_id = uuid4()
    closed_lot_id = uuid4()
    _seed_lot(store, org_id=org_id, farm_id=farm_id, lot_id=active_lot_id)
    _seed_lot(
        store,
        org_id=org_id,
        farm_id=farm_id,
        lot_id=closed_lot_id,
        status=LotStatus.CLOSED,
        heads=0,
        total_weight_kg=Decimal("0.0000"),
    )

    production_query = FakeProductionQuery(store)
    record_uc = RecordLotExpenseUseCase(production_query)
    list_uc = ListLotExpensesUseCase(production_query)

    with pytest.raises(ReservedExpenseCategoryError):
        await record_uc.execute(
            FakeFinanceUoW(store, org_id),
            RecordLotExpenseCommand(
                lot_id=active_lot_id,
                client_event_id=uuid4(),
                category=ExpenseCategory.INVENTORY_CONSUMPTION,
                amount_cop=MoneyCOP.from_total(Decimal("50000.00")),
                labor_hours=None,
                description="Manual inventory consumption",
                incurred_on=date(2026, 12, 10),
            ),
        )

    with pytest.raises(TargetLotNotFoundError):
        await record_uc.execute(
            FakeFinanceUoW(store, org_id),
            RecordLotExpenseCommand(
                lot_id=uuid4(),
                client_event_id=uuid4(),
                category=ExpenseCategory.VETERINARY,
                amount_cop=MoneyCOP.from_total(Decimal("50000.00")),
                labor_hours=None,
                description="Missing lot",
                incurred_on=date(2026, 12, 10),
            ),
        )

    with pytest.raises(ClosedTargetLotError):
        await record_uc.execute(
            FakeFinanceUoW(store, org_id),
            RecordLotExpenseCommand(
                lot_id=closed_lot_id,
                client_event_id=uuid4(),
                category=ExpenseCategory.VETERINARY,
                amount_cop=MoneyCOP.from_total(Decimal("50000.00")),
                labor_hours=None,
                description="Closed lot",
                incurred_on=date(2026, 12, 10),
            ),
        )

    labor_key = uuid4()
    labor_res = await record_uc.execute(
        FakeFinanceUoW(store, org_id),
        RecordLotExpenseCommand(
            lot_id=active_lot_id,
            client_event_id=labor_key,
            category=ExpenseCategory.LABOR,
            amount_cop=MoneyCOP.zero(),
            labor_hours=Decimal("8.00"),
            description="Owner pasture rotation",
            incurred_on=date(2026, 12, 5),
        ),
    )
    assert labor_res.idempotent_replay is False
    assert labor_res.expense.labor_hours == Decimal("8.0000")

    replay_res = await record_uc.execute(
        FakeFinanceUoW(store, org_id),
        RecordLotExpenseCommand(
            lot_id=active_lot_id,
            client_event_id=labor_key,
            category=ExpenseCategory.LABOR,
            amount_cop=MoneyCOP.zero(),
            labor_hours=Decimal("8.00"),
            description="Owner pasture rotation",
            incurred_on=date(2026, 12, 5),
        ),
    )
    assert replay_res.idempotent_replay is True
    assert replay_res.expense.id == labor_res.expense.id

    with pytest.raises(DuplicateClientEventError):
        await record_uc.execute(
            FakeFinanceUoW(store, org_id),
            RecordLotExpenseCommand(
                lot_id=closed_lot_id,
                client_event_id=labor_key,
                category=ExpenseCategory.LABOR,
                amount_cop=MoneyCOP.zero(),
                labor_hours=Decimal("4.00"),
                description="Different lot reuse",
                incurred_on=date(2026, 12, 5),
            ),
        )

    await record_uc.execute(
        FakeFinanceUoW(store, org_id),
        RecordLotExpenseCommand(
            lot_id=active_lot_id,
            client_event_id=uuid4(),
            category=ExpenseCategory.FEED_MINERALS,
            amount_cop=MoneyCOP.from_total(Decimal("250000.00")),
            labor_hours=None,
            description="Feed supplement",
            incurred_on=date(2026, 12, 8),
        ),
    )

    filtered = await list_uc.execute(
        FakeFinanceUoW(store, org_id),
        ListLotExpensesQuery(
            lot_id=active_lot_id,
            category=ExpenseCategory.LABOR,
            from_date=date(2026, 12, 1),
            to_date=date(2026, 12, 6),
        ),
    )
    assert len(filtered) == 1
    assert filtered[0].id == labor_res.expense.id


async def test_capex_and_inventory_outbox_and_financial_summary_use_cases() -> None:
    store = InMemoryFinanceStore()
    org_id = uuid4()
    farm_id = uuid4()
    lot_a = uuid4()
    lot_b = uuid4()
    _seed_lot(
        store,
        org_id=org_id,
        farm_id=farm_id,
        lot_id=lot_a,
        heads=20,
        total_weight_kg=Decimal("7000.0000"),
    )
    _seed_lot(
        store,
        org_id=org_id,
        farm_id=farm_id,
        lot_id=lot_b,
        heads=30,
        total_weight_kg=Decimal("9000.0000"),
    )
    store.events[(org_id, lot_a)] = [
        LivestockEventSnapshot(
            id=uuid4(),
            organization_id=org_id,
            lot_id=lot_a,
            client_event_id=uuid4(),
            event_type=LivestockEventType.PURCHASE,
            head_delta=20,
            weight_kg=WeightKg(Decimal("300.0000")),
            unit_cost_cop=MoneyCOP(Decimal("1800000.0000")),
            related_lot_id=None,
            notes=None,
            occurred_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
            created_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
        )
    ]

    production_query = FakeProductionQuery(store)
    create_capex_uc = CreateCapexAssetUseCase(production_query)
    list_capex_uc = ListCapexAssetsUseCase()
    deactivate_capex_uc = DeactivateCapexAssetUseCase()
    handle_inv_uc = HandleInventoryConsumedEventUseCase()
    summary_uc = GetLotFinancialSummaryUseCase(production_query)
    sim_uc = SimulateLotSaleMarginUseCase(production_query)

    created_capex = await create_capex_uc.execute(
        FakeFinanceUoW(store, org_id),
        CreateCapexAssetCommand(
            name="Bascual Ganadera",
            initial_cost_cop=MoneyCOP.from_total(Decimal("3600000.00")),
            useful_life_months=12,
            start_date=date(2026, 12, 1),
            allocation_method=CapexAllocationMethod.BY_HEAD_COUNT,
            target_lot_id=None,
        ),
    )
    listed = await list_capex_uc.execute(
        FakeFinanceUoW(store, org_id),
        ListCapexAssetsQuery(),
    )
    assert [item.id for item in listed] == [created_capex.id]

    consumed_event = InventoryConsumedV1(
        event_id=uuid4(),
        movement_id=uuid4(),
        organization_id=org_id,
        farm_id=farm_id,
        item_id=uuid4(),
        item_name="Melaza",
        unit_of_measure="KG",
        target_lot_id=lot_a,
        movement_date=date(2026, 12, 5),
        occurred_at=datetime(2026, 12, 5, 10, 0, tzinfo=UTC),
        quantity=Quantity(Decimal("50.0000")),
        unit_cost_cop=MoneyCOP(Decimal("2000.0000")),
        total_cost_cop=MoneyCOP.from_total(Decimal("100000.00")),
        client_event_id=uuid4(),
        notes="Racion diaria",
    )

    with pytest.raises(InvariantViolationError):
        await handle_inv_uc.execute(FakeFinanceUoW(store, uuid4()), consumed_event)

    first_inv = await handle_inv_uc.execute(FakeFinanceUoW(store, org_id), consumed_event)
    assert first_inv.idempotent_replay is False
    assert first_inv.expense.category == ExpenseCategory.INVENTORY_CONSUMPTION

    second_inv = await handle_inv_uc.execute(FakeFinanceUoW(store, org_id), consumed_event)
    assert second_inv.idempotent_replay is True
    assert second_inv.expense.id == first_inv.expense.id

    race_event = InventoryConsumedV1(
        event_id=uuid4(),
        movement_id=uuid4(),
        organization_id=org_id,
        farm_id=farm_id,
        item_id=uuid4(),
        item_name="Sal 8%",
        unit_of_measure="KG",
        target_lot_id=lot_a,
        movement_date=date(2026, 12, 6),
        occurred_at=datetime(2026, 12, 6, 10, 0, tzinfo=UTC),
        quantity=Quantity(Decimal("20.0000")),
        unit_cost_cop=MoneyCOP(Decimal("2500.0000")),
        total_cost_cop=MoneyCOP.from_total(Decimal("50000.00")),
        client_event_id=uuid4(),
        notes=None,
    )
    store.simulate_duplicate_source_race = True
    race_res = await handle_inv_uc.execute(FakeFinanceUoW(store, org_id), race_event)
    assert race_res.idempotent_replay is True

    summary = await summary_uc.execute(
        FakeFinanceUoW(store, org_id),
        GetLotFinancialSummaryQuery(
            lot_id=lot_a,
            as_of_date=date(2026, 12, 10),
            target_sale_weight_kg=WeightKg(Decimal("450.0000")),
        ),
    )
    assert summary.acquisition_and_transfer_in_cost_cop.to_total_cop() == Decimal("36000000.00")
    assert summary.inventory_consumption_expenses_cop.to_total_cop() == Decimal("150000.00")
    assert summary.capex_amortization_cop.to_total_cop() == Decimal("40000.00")
    assert summary.total_cost_cop.to_total_cop() == Decimal("36190000.00")
    assert summary.current_break_even_per_kg_cop == Decimal("5170.0000")

    sim = await sim_uc.execute(
        FakeFinanceUoW(store, org_id),
        SimulateLotSaleMarginCommand(
            lot_id=lot_a,
            simulated_unit_price_cop=MoneyCOP.from_total(Decimal("6000.00")),
            basis=MarginSimulationBasis.CURRENT,
            as_of_date=date(2026, 12, 10),
        ),
    )
    assert sim.estimated_revenue_cop.to_total_cop() == Decimal("42000000.00")
    assert sim.estimated_profit_cop.to_total_cop() == Decimal("5810000.00")

    with pytest.raises(ConcurrencyConflictError):
        await deactivate_capex_uc.execute(
            FakeFinanceUoW(store, org_id),
            DeactivateCapexAssetCommand(asset_id=created_capex.id, expected_version=99),
        )

    deactivated = await deactivate_capex_uc.execute(
        FakeFinanceUoW(store, org_id),
        DeactivateCapexAssetCommand(asset_id=created_capex.id, expected_version=1),
    )
    assert deactivated.is_active is False
    assert deactivated.version == 2

    with pytest.raises(CapexAssetNotFoundError):
        await deactivate_capex_uc.execute(
            FakeFinanceUoW(store, org_id),
            DeactivateCapexAssetCommand(asset_id=created_capex.id),
        )
