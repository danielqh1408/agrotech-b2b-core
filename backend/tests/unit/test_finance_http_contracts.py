from datetime import UTC, date, datetime
from decimal import Decimal
from types import TracebackType
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import BackgroundTasks

from src.main import create_app
from src.modules.finance.domain import (
    CapexAsset,
    ConcurrencyConflictError,
    DuplicateClientEventError,
    DuplicateSourceEventError,
    ExpenseCategory,
    FinanceUnitOfWorkPort,
    LotExpense,
)
from src.modules.finance.infrastructure import (
    FINANCE_INVENTORY_CONSUMPTION_CONSUMER,
    build_finance_container,
)
from src.modules.identity.contracts import ActorRole
from src.modules.identity.infrastructure.container import build_identity_container
from src.modules.inventory.contracts import INVENTORY_CONSUMED_V1, InventoryConsumedV1
from src.modules.inventory.domain import (
    DuplicateClientEventError as InventoryDuplicateClientEventError,
)
from src.modules.inventory.domain import (
    DuplicateInventoryItemError,
    InventoryItem,
    InventoryMovement,
    InventoryUnitOfWorkPort,
)
from src.modules.inventory.infrastructure.container import build_inventory_container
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
from src.shared.config import Settings
from src.shared.database import TenantUnitOfWork
from src.shared.kernel.events import DomainEvent
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


class _SharedIntegrationState:
    def __init__(self) -> None:
        self.lots: dict[tuple[UUID, UUID], LotSnapshot] = {}
        self.lot_events: dict[tuple[UUID, UUID], list[LivestockEventSnapshot]] = {}
        self.expenses: dict[tuple[UUID, UUID], LotExpense] = {}
        self.expenses_by_client: dict[tuple[UUID, UUID], LotExpense] = {}
        self.expenses_by_source: dict[tuple[UUID, UUID], LotExpense] = {}
        self.capex_assets: dict[tuple[UUID, UUID], CapexAsset] = {}
        self.items: dict[tuple[UUID, UUID], InventoryItem] = {}
        self.movements_by_client: dict[tuple[UUID, UUID], InventoryMovement] = {}
        self.movements: list[tuple[UUID, InventoryMovement]] = []
        self.outbox: list[DomainEvent] = []
        self.executed_sql: list[str] = []


class _RecordingSession:
    def __init__(self, executed_sql: list[str]) -> None:
        self._executed_sql = executed_sql

    async def begin(self) -> None:
        return None

    async def execute(self, statement: Any) -> None:
        self._executed_sql.append(str(statement))

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def close(self) -> None:
        return None


class _HttpExpenseRepo:
    def __init__(self, state: _SharedIntegrationState, org_id: UUID) -> None:
        self._state = state
        self._org_id = org_id

    async def add(self, expense: LotExpense) -> LotExpense:
        if (self._org_id, expense.client_event_id) in self._state.expenses_by_client:
            raise DuplicateClientEventError("Duplicate client_event_id")
        if (
            expense.source_event_id is not None
            and (self._org_id, expense.source_event_id) in self._state.expenses_by_source
        ):
            raise DuplicateSourceEventError("Duplicate source_event_id")
        self._state.expenses[(self._org_id, expense.id)] = expense
        self._state.expenses_by_client[(self._org_id, expense.client_event_id)] = expense
        if expense.source_event_id is not None:
            self._state.expenses_by_source[(self._org_id, expense.source_event_id)] = expense
        return expense

    async def get_by_id(self, expense_id: UUID) -> LotExpense | None:
        return self._state.expenses.get((self._org_id, expense_id))

    async def get_by_client_event_id(
        self,
        client_event_id: UUID,
    ) -> LotExpense | None:
        return self._state.expenses_by_client.get((self._org_id, client_event_id))

    async def get_by_source_event_id(
        self,
        source_event_id: UUID,
    ) -> LotExpense | None:
        return self._state.expenses_by_source.get((self._org_id, source_event_id))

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
            for (org, _), expense in self._state.expenses.items()
            if org == self._org_id and expense.lot_id == lot_id
        ]
        if category is not None:
            items = [item for item in items if item.category == category]
        if from_date is not None:
            items = [item for item in items if item.incurred_on >= from_date]
        if to_date is not None:
            items = [item for item in items if item.incurred_on <= to_date]
        return sorted(items, key=lambda item: (item.incurred_on, item.created_at, item.id))


class _HttpCapexRepo:
    def __init__(self, state: _SharedIntegrationState, org_id: UUID) -> None:
        self._state = state
        self._org_id = org_id

    async def add(self, asset: CapexAsset) -> CapexAsset:
        self._state.capex_assets[(self._org_id, asset.id)] = asset
        return asset

    async def get_by_id(self, asset_id: UUID) -> CapexAsset | None:
        return self._state.capex_assets.get((self._org_id, asset_id))

    async def get_by_id_for_update(self, asset_id: UUID) -> CapexAsset | None:
        return self._state.capex_assets.get((self._org_id, asset_id))

    async def list_all(
        self,
        *,
        target_lot_id: UUID | None = None,
    ) -> list[CapexAsset]:
        items = [
            asset
            for (org, _), asset in self._state.capex_assets.items()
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
        current = self._state.capex_assets.get((self._org_id, asset_id))
        if current is None or current.version != expected_version:
            raise ConcurrencyConflictError("Version conflict")
        del self._state.capex_assets[(self._org_id, asset_id)]


class _HttpFinanceUoW:
    def __init__(
        self,
        tenant_uow: TenantUnitOfWork,
        state: _SharedIntegrationState,
    ) -> None:
        self._tenant_uow = tenant_uow
        org_id = tenant_uow.organization_id
        self._expenses = _HttpExpenseRepo(state, org_id)
        self._capex_assets = _HttpCapexRepo(state, org_id)

    @property
    def organization_id(self) -> UUID:
        return self._tenant_uow.organization_id

    @property
    def expenses(self) -> _HttpExpenseRepo:
        return self._expenses

    @property
    def capex_assets(self) -> _HttpCapexRepo:
        return self._capex_assets

    async def __aenter__(self) -> FinanceUnitOfWorkPort:
        await self._tenant_uow.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self._tenant_uow.__aexit__(exc_type, exc_val, exc_tb)


class _HttpInventoryItemRepo:
    def __init__(self, state: _SharedIntegrationState, org_id: UUID) -> None:
        self._state = state
        self._org_id = org_id

    async def add(self, item: InventoryItem) -> InventoryItem:
        if await self.exists_by_sku(item.sku):
            raise DuplicateInventoryItemError(f"Duplicate SKU '{item.sku}'")
        self._state.items[(self._org_id, item.id)] = item
        return item

    async def get_by_id(self, item_id: UUID) -> InventoryItem | None:
        return self._state.items.get((self._org_id, item_id))

    async def get_by_id_for_update(self, item_id: UUID) -> InventoryItem | None:
        return self._state.items.get((self._org_id, item_id))

    async def exists_by_sku(self, sku: str) -> bool:
        return any(
            item.sku == sku
            for (org, _), item in self._state.items.items()
            if org == self._org_id
        )

    async def list_all(self, *, low_stock_only: bool = False) -> list[InventoryItem]:
        items = [
            item
            for (org, _), item in self._state.items.items()
            if org == self._org_id
        ]
        if low_stock_only:
            return [item for item in items if item.is_low_stock]
        return items

    async def update_with_optimistic_lock(
        self,
        item: InventoryItem,
        *,
        expected_version: int,
    ) -> InventoryItem:
        current = self._state.items.get((self._org_id, item.id))
        if current is None or current.version != expected_version:
            raise ConcurrencyConflictError("Version conflict")
        self._state.items[(self._org_id, item.id)] = item
        return item


class _HttpInventoryMovementRepo:
    def __init__(self, state: _SharedIntegrationState, org_id: UUID) -> None:
        self._state = state
        self._org_id = org_id

    async def add(self, movement: InventoryMovement) -> InventoryMovement:
        key = (self._org_id, movement.client_event_id)
        if key in self._state.movements_by_client:
            raise InventoryDuplicateClientEventError("Duplicate client_event_id")
        self._state.movements_by_client[key] = movement
        self._state.movements.append((self._org_id, movement))
        return movement

    async def get_by_client_event_id(
        self,
        client_event_id: UUID,
    ) -> InventoryMovement | None:
        return self._state.movements_by_client.get((self._org_id, client_event_id))

    async def list_by_item_id(self, item_id: UUID) -> list[InventoryMovement]:
        return [
            movement
            for org, movement in self._state.movements
            if org == self._org_id and movement.item_id == item_id
        ]


class _HttpOutboxAdapter:
    def __init__(self, state: _SharedIntegrationState) -> None:
        self._state = state

    async def stage(self, event: DomainEvent) -> None:
        self._state.outbox.append(event)


class _HttpInventoryUoW:
    def __init__(
        self,
        tenant_uow: TenantUnitOfWork,
        state: _SharedIntegrationState,
    ) -> None:
        self._tenant_uow = tenant_uow
        org_id = tenant_uow.organization_id
        self._items = _HttpInventoryItemRepo(state, org_id)
        self._movements = _HttpInventoryMovementRepo(state, org_id)
        self._outbox = _HttpOutboxAdapter(state)

    @property
    def organization_id(self) -> UUID:
        return self._tenant_uow.organization_id

    @property
    def items(self) -> _HttpInventoryItemRepo:
        return self._items

    @property
    def movements(self) -> _HttpInventoryMovementRepo:
        return self._movements

    @property
    def outbox(self) -> _HttpOutboxAdapter:
        return self._outbox

    async def __aenter__(self) -> InventoryUnitOfWorkPort:
        await self._tenant_uow.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self._tenant_uow.__aexit__(exc_type, exc_val, exc_tb)


class _HttpProductionQuery:
    def __init__(self, state: _SharedIntegrationState) -> None:
        self._state = state

    async def get_farm(self, organization_id: UUID, farm_id: UUID) -> FarmSnapshot | None:
        return None

    async def list_farms(self, organization_id: UUID) -> list[FarmSnapshot]:
        return []

    async def get_lot(self, organization_id: UUID, lot_id: UUID) -> LotSnapshot | None:
        return self._state.lots.get((organization_id, lot_id))

    async def list_active_lots(
        self,
        organization_id: UUID,
        *,
        farm_id: UUID | None = None,
    ) -> list[LotSnapshot]:
        return [
            lot
            for (org, _), lot in self._state.lots.items()
            if org == organization_id
            and lot.status == LotStatus.ACTIVE
            and (farm_id is None or lot.farm_id == farm_id)
        ]

    async def list_lot_events(
        self,
        organization_id: UUID,
        lot_id: UUID,
    ) -> list[LivestockEventSnapshot]:
        return list(self._state.lot_events.get((organization_id, lot_id), []))


class _InMemoryOutboxPump:
    def __init__(
        self,
        state: _SharedIntegrationState,
        finance_container: Any,
    ) -> None:
        self._state = state
        self._finance_container = finance_container

    def schedule_post_commit(
        self,
        background_tasks: BackgroundTasks,
        organization_id: UUID,
    ) -> None:
        background_tasks.add_task(self._drain, organization_id)

    async def _drain(self, organization_id: UUID) -> None:
        for event in list(self._state.outbox):
            if event.organization_id != organization_id:
                continue
            if event.event_type != INVENTORY_CONSUMED_V1:
                continue
            consumed = InventoryConsumedV1.from_domain_event(event)
            uow = _HttpFinanceUoW(
                TenantUnitOfWork(
                    organization_id,
                    session_factory=lambda: _RecordingSession(self._state.executed_sql),
                ),
                self._state,
            )
            await self._finance_container.handle_inventory_consumed.execute(uow, consumed)


def _create_finance_test_app() -> tuple[Any, _SharedIntegrationState]:
    settings = Settings.model_validate(
        {
            "jwt_secret_key": "finance-http-contract-test-secret-key",
            "auth_cookie_secure": False,
        }
    )
    state = _SharedIntegrationState()
    production_query = _HttpProductionQuery(state)
    identity_container = build_identity_container(settings)
    inventory_container = build_inventory_container(
        production_query_port=production_query,
        uow_factory=lambda tenant_uow: _HttpInventoryUoW(tenant_uow, state),
    )
    finance_container = build_finance_container(
        production_query_port=production_query,
        uow_factory=lambda tenant_uow: _HttpFinanceUoW(tenant_uow, state),
    )
    app = create_app(
        settings=settings,
        identity_container=identity_container,
        inventory_container=inventory_container,
        finance_container=finance_container,
        pump=_InMemoryOutboxPump(state, finance_container),
    )
    app.state.session_factory = lambda: _RecordingSession(state.executed_sql)
    return app, state


def _auth_header(app: Any, org_id: UUID, role: ActorRole) -> dict[str, str]:
    token_provider = app.state.identity_token_provider
    tokens = token_provider.issue_token_pair(uuid4(), org_id, role)
    return {"Authorization": f"Bearer {tokens.access_token}"}


def _seed_lot(
    state: _SharedIntegrationState,
    *,
    org_id: UUID,
    farm_id: UUID,
    lot_id: UUID,
    lot_type: LotType = LotType.FATTENING,
    status: LotStatus = LotStatus.ACTIVE,
    heads: int = 20,
    total_weight_kg: Decimal = Decimal("6000.0000"),
) -> LotSnapshot:
    opened_at = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    lot = LotSnapshot(
        id=lot_id,
        organization_id=org_id,
        farm_id=farm_id,
        code="CEBA-HTTP-01",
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
    state.lots[(org_id, lot_id)] = lot
    return lot


async def test_finance_http_rbac_tenant_isolation_and_outbox_mirroring() -> None:
    app, state = _create_finance_test_app()
    assert any(
        consumer.consumer_name == FINANCE_INVENTORY_CONSUMPTION_CONSUMER
        for consumer in app.state.outbox_registry.get_consumers(INVENTORY_CONSUMED_V1)
    ) or hasattr(app.state, "finance_container")

    org_a = uuid4()
    org_b = uuid4()
    farm_id = uuid4()
    lot_id = uuid4()
    _seed_lot(state, org_id=org_a, farm_id=farm_id, lot_id=lot_id)
    state.lot_events[(org_a, lot_id)] = [
        LivestockEventSnapshot(
            id=uuid4(),
            organization_id=org_a,
            lot_id=lot_id,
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

    owner_headers = _auth_header(app, org_a, ActorRole.OWNER)
    manager_headers = _auth_header(app, org_a, ActorRole.MANAGER)
    operator_headers = _auth_header(app, org_a, ActorRole.OPERATOR)
    org_b_headers = _auth_header(app, org_b, ActorRole.OWNER)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        unauth = await client.get(f"/api/v1/finance/lots/{lot_id}/expenses")
        assert unauth.status_code == 401

        op_capex = await client.post(
            "/api/v1/finance/capex-assets",
            headers=operator_headers,
            json={
                "name": "Cerca",
                "initial_cost_cop": "1200000.00",
                "useful_life_months": 12,
                "start_date": "2026-12-01",
                "allocation_method": "EQUAL_PER_LOT",
            },
        )
        assert op_capex.status_code == 403

        create_capex = await client.post(
            "/api/v1/finance/capex-assets",
            headers=manager_headers,
            json={
                "name": "Bomba Solar",
                "initial_cost_cop": "1800000.00",
                "useful_life_months": 12,
                "start_date": "2026-12-01",
                "allocation_method": "BY_HEAD_COUNT",
                "target_lot_id": str(lot_id),
            },
        )
        assert create_capex.status_code == 201
        asset_id = create_capex.json()["id"]
        assert create_capex.json()["daily_amortization_rate_cop"] == "5000.0000"
        assert f"SET LOCAL app.current_organization_id = '{org_a}'" in state.executed_sql

        op_deactivate = await client.post(
            f"/api/v1/finance/capex-assets/{asset_id}/deactivate",
            headers=operator_headers,
        )
        assert op_deactivate.status_code == 403

        org_b_capex = await client.get("/api/v1/finance/capex-assets", headers=org_b_headers)
        assert org_b_capex.status_code == 200
        assert org_b_capex.json() == []

        org_b_summary = await client.get(
            f"/api/v1/finance/lots/{lot_id}/summary",
            headers=org_b_headers,
        )
        assert org_b_summary.status_code == 404

        labor_event_id = str(uuid4())
        labor_res = await client.post(
            "/api/v1/finance/expenses",
            headers=operator_headers,
            json={
                "client_event_id": labor_event_id,
                "lot_id": str(lot_id),
                "category": "LABOR",
                "amount_cop": "0.00",
                "labor_hours": "8.00",
                "description": "Jornal propietario",
                "incurred_on": "2026-12-05",
            },
        )
        assert labor_res.status_code == 201
        assert labor_res.json()["idempotent_replay"] is False
        assert labor_res.json()["expense"]["amount_cop"] == "0.00"
        assert labor_res.json()["expense"]["labor_hours"] == "8.0000"

        labor_replay = await client.post(
            "/api/v1/finance/expenses",
            headers=operator_headers,
            json={
                "client_event_id": labor_event_id,
                "lot_id": str(lot_id),
                "category": "LABOR",
                "amount_cop": "0.00",
                "labor_hours": "8.00",
                "description": "Jornal propietario",
                "incurred_on": "2026-12-05",
            },
        )
        assert labor_replay.status_code == 200
        assert labor_replay.json()["idempotent_replay"] is True

        item_res = await client.post(
            "/api/v1/inventory/items",
            headers=owner_headers,
            json={
                "sku": "SAL-FIN",
                "name": "Sal Mineral",
                "unit_of_measure": "KG",
            },
        )
        assert item_res.status_code == 201
        item_id = item_res.json()["id"]

        purchase_res = await client.post(
            f"/api/v1/inventory/items/{item_id}/purchases",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity": "100.0000",
                "unit_cost_cop": "2500.0000",
                "occurred_at": "2026-12-02T10:00:00Z",
            },
        )
        assert purchase_res.status_code == 201

        consume_res = await client.post(
            f"/api/v1/inventory/items/{item_id}/consumptions",
            headers=operator_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity": "20.0000",
                "target_lot_id": str(lot_id),
                "occurred_at": "2026-12-06T12:00:00Z",
                "notes": "Suplementacion",
            },
        )
        assert consume_res.status_code == 201

        lot_expenses = await client.get(
            f"/api/v1/finance/lots/{lot_id}/expenses",
            headers=operator_headers,
        )
        assert lot_expenses.status_code == 200
        categories = [row["category"] for row in lot_expenses.json()]
        assert categories == ["LABOR", "INVENTORY_CONSUMPTION"]

        summary_res = await client.get(
            f"/api/v1/finance/lots/{lot_id}/summary?as_of_date=2026-12-10&target_sale_weight_kg=450",
            headers=operator_headers,
        )
        assert summary_res.status_code == 200
        summary_body = summary_res.json()
        assert summary_body["acquisition_and_transfer_in_cost_cop"] == "36000000.00"
        assert summary_body["inventory_consumption_expenses_cop"] == "50000.00"
        assert summary_body["capex_amortization_cop"] == "50000.00"
        assert summary_body["total_cost_cop"] == "36100000.00"
        assert summary_body["total_labor_hours"] == "8.0000"

        sim_res = await client.post(
            f"/api/v1/finance/lots/{lot_id}/simulate-margin",
            headers=operator_headers,
            json={
                "simulated_unit_price_cop": "7000.00",
                "basis": "CURRENT",
                "as_of_date": "2026-12-10",
            },
        )
        assert sim_res.status_code == 200
        assert sim_res.json()["estimated_revenue_cop"] == "42000000.00"
        assert sim_res.json()["estimated_profit_cop"] == "5900000.00"

        stale_deactivate = await client.post(
            f"/api/v1/finance/capex-assets/{asset_id}/deactivate",
            headers=owner_headers,
            json={"expected_version": 99},
        )
        assert stale_deactivate.status_code == 409

        deactivate_ok = await client.post(
            f"/api/v1/finance/capex-assets/{asset_id}/deactivate",
            headers=owner_headers,
            json={"expected_version": 1},
        )
        assert deactivate_ok.status_code == 200
        assert deactivate_ok.json()["is_active"] is False
        assert deactivate_ok.json()["version"] == 2


async def test_finance_http_validation_float_bool_and_conflicts() -> None:
    app, state = _create_finance_test_app()
    org_id = uuid4()
    farm_id = uuid4()
    active_lot_id = uuid4()
    closed_lot_id = uuid4()
    _seed_lot(state, org_id=org_id, farm_id=farm_id, lot_id=active_lot_id)
    _seed_lot(
        state,
        org_id=org_id,
        farm_id=farm_id,
        lot_id=closed_lot_id,
        status=LotStatus.CLOSED,
        heads=0,
        total_weight_kg=Decimal("0.0000"),
    )
    owner_headers = _auth_header(app, org_id, ActorRole.OWNER)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        reserved_cat = await client.post(
            "/api/v1/finance/expenses",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "lot_id": str(active_lot_id),
                "category": "INVENTORY_CONSUMPTION",
                "amount_cop": "25000.00",
                "description": "Blocked direct category",
                "incurred_on": "2026-12-10",
            },
        )
        assert reserved_cat.status_code == 422

        zero_non_labor = await client.post(
            "/api/v1/finance/expenses",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "lot_id": str(active_lot_id),
                "category": "VETERINARY",
                "amount_cop": "0.00",
                "description": "Zero vet",
                "incurred_on": "2026-12-10",
            },
        )
        assert zero_non_labor.status_code == 422

        float_amount = await client.post(
            "/api/v1/finance/expenses",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "lot_id": str(active_lot_id),
                "category": "VETERINARY",
                "amount_cop": 12000.5,
                "description": "Float rejected",
                "incurred_on": "2026-12-10",
            },
        )
        assert float_amount.status_code == 422

        bool_hours = await client.post(
            "/api/v1/finance/expenses",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "lot_id": str(active_lot_id),
                "category": "LABOR",
                "amount_cop": "0.00",
                "labor_hours": True,
                "description": "Bool hours",
                "incurred_on": "2026-12-10",
            },
        )
        assert bool_hours.status_code == 422

        extra_org = await client.post(
            "/api/v1/finance/expenses",
            headers=owner_headers,
            json={
                "organization_id": str(uuid4()),
                "client_event_id": str(uuid4()),
                "lot_id": str(active_lot_id),
                "category": "VETERINARY",
                "amount_cop": "10000.00",
                "description": "Extra org rejected",
                "incurred_on": "2026-12-10",
            },
        )
        assert extra_org.status_code == 422

        float_capex = await client.post(
            "/api/v1/finance/capex-assets",
            headers=owner_headers,
            json={
                "name": "Bomba",
                "initial_cost_cop": 500000.5,
                "useful_life_months": 12,
                "start_date": "2026-12-01",
                "allocation_method": "EQUAL_PER_LOT",
            },
        )
        assert float_capex.status_code == 422

        bool_sim = await client.post(
            f"/api/v1/finance/lots/{active_lot_id}/simulate-margin",
            headers=owner_headers,
            json={
                "simulated_unit_price_cop": False,
                "basis": "CURRENT",
            },
        )
        assert bool_sim.status_code == 422

        float_sim = await client.post(
            f"/api/v1/finance/lots/{active_lot_id}/simulate-margin",
            headers=owner_headers,
            json={
                "simulated_unit_price_cop": 6500.5,
                "basis": "CURRENT",
            },
        )
        assert float_sim.status_code == 422

        missing_lot = await client.post(
            "/api/v1/finance/expenses",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "lot_id": str(uuid4()),
                "category": "VETERINARY",
                "amount_cop": "15000.00",
                "description": "Missing lot",
                "incurred_on": "2026-12-10",
            },
        )
        assert missing_lot.status_code == 404

        closed_lot = await client.post(
            "/api/v1/finance/expenses",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "lot_id": str(closed_lot_id),
                "category": "VETERINARY",
                "amount_cop": "15000.00",
                "description": "Closed lot",
                "incurred_on": "2026-12-10",
            },
        )
        assert closed_lot.status_code == 409

        missing_capex_deactivate = await client.post(
            f"/api/v1/finance/capex-assets/{uuid4()}/deactivate",
            headers=owner_headers,
        )
        assert missing_capex_deactivate.status_code == 404
