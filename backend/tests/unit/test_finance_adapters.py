from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, cast
from uuid import uuid4

import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import ENUM as PG_ENUM
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.finance.application.use_cases import HandleInventoryConsumedEventUseCase
from src.modules.finance.contracts import FinanceQueryPort
from src.modules.finance.domain import (
    CapexAllocationMethod,
    CapexAsset,
    ConcurrencyConflictError,
    DuplicateClientEventError,
    DuplicateSourceEventError,
    ExpenseCategory,
    LotExpense,
)
from src.modules.finance.infrastructure import (
    FINANCE_INVENTORY_CONSUMPTION_CONSUMER,
    CapexAssetModel,
    LotExpenseModel,
    SqlAlchemyCapexAssetRepository,
    SqlAlchemyFinanceQueryAdapter,
    SqlAlchemyLotExpenseRepository,
    build_inventory_consumed_outbox_handler,
)
from src.modules.inventory.contracts import INVENTORY_CONSUMED_V1, InventoryConsumedV1
from src.modules.production.contracts import (
    FarmSnapshot,
    LivestockEventSnapshot,
    LotSnapshot,
)
from src.shared.kernel.value_objects import MoneyCOP, Quantity
from src.shared.outbox import EventRegistry, InProcessOutboxPump, OutboxEventModel


class _FakeConstraintOrigError(Exception):
    def __init__(self, constraint_name: str) -> None:
        super().__init__(constraint_name)
        self.constraint_name = constraint_name


class _FakeSession:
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


class _StubProductionQuery:
    async def get_farm(self, _org_id: Any, _farm_id: Any) -> FarmSnapshot | None:
        return None

    async def list_farms(self, _org_id: Any) -> list[FarmSnapshot]:
        return []

    async def get_lot(self, _org_id: Any, _lot_id: Any) -> LotSnapshot | None:
        return None

    async def list_active_lots(
        self,
        _org_id: Any,
        *,
        farm_id: Any = None,
    ) -> list[LotSnapshot]:
        return []

    async def list_lot_events(
        self,
        _org_id: Any,
        _lot_id: Any,
    ) -> list[LivestockEventSnapshot]:
        return []


def test_finance_orm_models_align_with_migration_001() -> None:
    expense_table = LotExpenseModel.__table__
    capex_table = CapexAssetModel.__table__

    assert expense_table.schema == "finance"
    assert capex_table.schema == "finance"
    assert len(expense_table.foreign_keys) == 0
    assert len(capex_table.foreign_keys) == 0

    category_enum = cast(PG_ENUM, LotExpenseModel.category.property.columns[0].type)
    assert (category_enum.name, category_enum.schema, category_enum.create_type) == (
        "expense_category_enum",
        "finance",
        False,
    )

    alloc_enum = cast(PG_ENUM, CapexAssetModel.allocation_method.property.columns[0].type)
    assert (alloc_enum.name, alloc_enum.schema, alloc_enum.create_type) == (
        "capex_allocation_method_enum",
        "finance",
        False,
    )

    expense_checks = {
        c.name for c in expense_table.constraints if isinstance(c, CheckConstraint)
    }
    expense_uniques = {
        c.name for c in expense_table.constraints if isinstance(c, UniqueConstraint)
    }
    assert "ck_lot_expenses_non_negative_labor_hours" in expense_checks
    assert {
        "uq_lot_expenses_org_client_event",
        "uq_lot_expenses_org_source_event",
    }.issubset(expense_uniques)

    capex_checks = {
        c.name for c in capex_table.constraints if isinstance(c, CheckConstraint)
    }
    assert {
        "ck_capex_assets_non_negative_cost",
        "ck_capex_assets_positive_life",
    }.issubset(capex_checks)


async def test_finance_repositories_translate_integrity_and_concurrency_errors() -> None:
    org_id = uuid4()
    now = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    expense = LotExpense.create_direct(
        expense_id=uuid4(),
        organization_id=org_id,
        lot_id=uuid4(),
        client_event_id=uuid4(),
        category=ExpenseCategory.VETERINARY,
        amount_cop=MoneyCOP.from_total(Decimal("85000.00")),
        labor_hours=None,
        description="Deworming",
        incurred_on=date(2026, 12, 16),
        created_at=now,
    )

    dup_client_repo = SqlAlchemyLotExpenseRepository(
        cast(AsyncSession, _FakeSession(integrity_constraint="uq_lot_expenses_org_client_event")),
        org_id,
    )
    with pytest.raises(DuplicateClientEventError):
        await dup_client_repo.add(expense)

    dup_source_repo = SqlAlchemyLotExpenseRepository(
        cast(AsyncSession, _FakeSession(integrity_constraint="uq_lot_expenses_org_source_event")),
        org_id,
    )
    with pytest.raises(DuplicateSourceEventError):
        await dup_source_repo.add(expense)

    capex_repo = SqlAlchemyCapexAssetRepository(
        cast(AsyncSession, _FakeSession(scalar_result=None)),
        org_id,
    )
    asset = CapexAsset.create(
        asset_id=uuid4(),
        organization_id=org_id,
        name="Bomba",
        initial_cost_cop=MoneyCOP.from_total(Decimal("1200000.00")),
        useful_life_months=12,
        start_date=date(2026, 12, 1),
        allocation_method=CapexAllocationMethod.EQUAL_PER_LOT,
        created_at=now,
    )
    with pytest.raises(ConcurrencyConflictError):
        await capex_repo.delete_with_optimistic_lock(asset.id, expected_version=1)


def test_query_adapter_satisfies_finance_query_port() -> None:
    adapter = SqlAlchemyFinanceQueryAdapter(production_query_port=_StubProductionQuery())
    assert isinstance(adapter, FinanceQueryPort)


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


class _FakeOutboxSession:
    def __init__(self, events: list[OutboxEventModel]) -> None:
        self._events = events
        self.executed_sql: list[str] = []
        self.expenses_by_source: dict[tuple[Any, Any], LotExpenseModel] = {}
        self.added_rows: list[Any] = []
        self._pending: list[Any] = []

    async def begin(self) -> None:
        return None

    def begin_nested(self) -> _FakeSavepoint:
        return _FakeSavepoint()

    async def execute(self, stmt: Any) -> _FakeResult:
        sql_text = str(stmt)
        self.executed_sql.append(sql_text)
        if "outbox_events" in sql_text:
            return _FakeResult(self._events)
        if "outbox_deliveries" in sql_text:
            return _FakeResult(
                [
                    row
                    for row in self.added_rows
                    if row.__class__.__name__ == "OutboxDeliveryModel"
                ]
            )
        return _FakeResult([])

    async def scalar(self, stmt: Any) -> Any:
        sql_text = str(stmt)
        if "finance.lot_expenses" in sql_text:
            compiled = stmt.compile()
            params = compiled.params
            source_id = params.get("source_event_id_1")
            org_id = params.get("organization_id_1")
            if source_id is not None and org_id is not None:
                return self.expenses_by_source.get((org_id, source_id))
        return None

    def add(self, obj: Any) -> None:
        self._pending.append(obj)
        self.added_rows.append(obj)
        if isinstance(obj, LotExpenseModel) and obj.source_event_id is not None:
            self.expenses_by_source[(obj.organization_id, obj.source_event_id)] = obj

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def close(self) -> None:
        return None


async def test_outbox_pump_delivers_inventory_consumed_with_rls_and_idempotency() -> None:
    org_id = uuid4()
    lot_id = uuid4()
    event = InventoryConsumedV1(
        event_id=uuid4(),
        movement_id=uuid4(),
        organization_id=org_id,
        farm_id=uuid4(),
        item_id=uuid4(),
        item_name="Sal Mineralizada 8%",
        unit_of_measure="KG",
        target_lot_id=lot_id,
        movement_date=date(2026, 12, 16),
        occurred_at=datetime(2026, 12, 16, 11, 30, tzinfo=UTC),
        quantity=Quantity(Decimal("15.0000")),
        unit_cost_cop=MoneyCOP(Decimal("2500.0000")),
        total_cost_cop=MoneyCOP.from_total(Decimal("37500.00")),
        client_event_id=uuid4(),
        notes="Potrero 2",
    ).to_domain_event()

    outbox_row = OutboxEventModel(
        id=event.event_id,
        organization_id=org_id,
        event_type=event.event_type,
        aggregate_type=event.aggregate_type,
        aggregate_id=event.aggregate_id,
        payload=event.payload,
        occurred_at=event.occurred_at,
        created_at=event.occurred_at,
    )
    fake_session = _FakeOutboxSession([outbox_row])

    registry = EventRegistry()
    registry.register(
        INVENTORY_CONSUMED_V1,
        FINANCE_INVENTORY_CONSUMPTION_CONSUMER,
        build_inventory_consumed_outbox_handler(HandleInventoryConsumedEventUseCase()),
    )
    pump = InProcessOutboxPump(
        registry=registry,
        session_factory=cast(async_sessionmaker[AsyncSession], lambda: fake_session),
    )

    first_processed = await pump.drain_for_organization(org_id)
    assert first_processed == 1
    assert f"SET LOCAL app.current_organization_id = '{org_id}'" in fake_session.executed_sql
    persisted_expenses = [
        row for row in fake_session.added_rows if isinstance(row, LotExpenseModel)
    ]
    assert len(persisted_expenses) == 1
    assert persisted_expenses[0].category == ExpenseCategory.INVENTORY_CONSUMPTION
    assert persisted_expenses[0].amount_cop == Decimal("37500.00")
    assert persisted_expenses[0].source_event_id == event.event_id

    second_processed = await pump.drain_for_organization(org_id)
    assert second_processed == 0
    assert len(
        [row for row in fake_session.added_rows if isinstance(row, LotExpenseModel)]
    ) == 1
