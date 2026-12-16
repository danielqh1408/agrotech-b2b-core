from datetime import UTC, datetime
from decimal import Decimal
from types import TracebackType
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import BackgroundTasks

from src.main import create_app
from src.modules.identity.contracts import ActorRole
from src.modules.identity.infrastructure.container import build_identity_container
from src.modules.inventory.domain import (
    ConcurrencyConflictError,
    DuplicateClientEventError,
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
from src.modules.production.domain.enums import LotStatus, LotType, MarketLockStatus
from src.shared.config import Settings
from src.shared.database import TenantUnitOfWork
from src.shared.kernel.events import DomainEvent
from src.shared.kernel.value_objects import WeightKg


class _SharedInventoryState:
    def __init__(self) -> None:
        self.items: dict[tuple[UUID, UUID], InventoryItem] = {}
        self.movements_by_client: dict[tuple[UUID, UUID], InventoryMovement] = {}
        self.movements: list[tuple[UUID, InventoryMovement]] = []
        self.lots: dict[tuple[UUID, UUID], LotSnapshot] = {}
        self.outbox: list[DomainEvent] = []
        self.executed_sql: list[str] = []
        self.pump_calls: list[UUID] = []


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


class _HttpItemRepo:
    def __init__(self, state: _SharedInventoryState, org_id: UUID) -> None:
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


class _HttpMovementRepo:
    def __init__(self, state: _SharedInventoryState, org_id: UUID) -> None:
        self._state = state
        self._org_id = org_id

    async def add(self, movement: InventoryMovement) -> InventoryMovement:
        key = (self._org_id, movement.client_event_id)
        if key in self._state.movements_by_client:
            raise DuplicateClientEventError("Duplicate client_event_id")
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
    def __init__(self, state: _SharedInventoryState) -> None:
        self._state = state

    async def stage(self, event: DomainEvent) -> None:
        self._state.outbox.append(event)


class _HttpInventoryUoW:
    def __init__(
        self,
        tenant_uow: TenantUnitOfWork,
        state: _SharedInventoryState,
    ) -> None:
        self._tenant_uow = tenant_uow
        org_id = tenant_uow.organization_id
        self._items = _HttpItemRepo(state, org_id)
        self._movements = _HttpMovementRepo(state, org_id)
        self._outbox = _HttpOutboxAdapter(state)

    @property
    def organization_id(self) -> UUID:
        return self._tenant_uow.organization_id

    @property
    def items(self) -> _HttpItemRepo:
        return self._items

    @property
    def movements(self) -> _HttpMovementRepo:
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
    def __init__(self, state: _SharedInventoryState) -> None:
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
        return []

    async def list_lot_events(
        self,
        organization_id: UUID,
        lot_id: UUID,
    ) -> list[LivestockEventSnapshot]:
        return []


class _RecordingOutboxPump:
    def __init__(self, state: _SharedInventoryState) -> None:
        self._state = state

    def schedule_post_commit(
        self,
        background_tasks: BackgroundTasks,
        organization_id: UUID,
    ) -> None:
        background_tasks.add_task(self._record, organization_id)

    async def _record(self, organization_id: UUID) -> None:
        self._state.pump_calls.append(organization_id)


def _create_inventory_test_app() -> tuple[Any, _SharedInventoryState]:
    settings = Settings.model_validate(
        {
            "jwt_secret_key": "inventory-http-contract-test-secret-key",
            "auth_cookie_secure": False,
        }
    )
    state = _SharedInventoryState()
    identity_container = build_identity_container(settings)
    inventory_container = build_inventory_container(
        production_query_port=_HttpProductionQuery(state),
        uow_factory=lambda tenant_uow: _HttpInventoryUoW(tenant_uow, state),
    )
    app = create_app(
        settings=settings,
        identity_container=identity_container,
        inventory_container=inventory_container,
        pump=_RecordingOutboxPump(state),
    )
    app.state.session_factory = lambda: _RecordingSession(state.executed_sql)
    return app, state


def _auth_header(app: Any, org_id: UUID, role: ActorRole) -> dict[str, str]:
    token_provider = app.state.identity_token_provider
    tokens = token_provider.issue_token_pair(uuid4(), org_id, role)
    return {"Authorization": f"Bearer {tokens.access_token}"}


def _seed_lot(
    state: _SharedInventoryState,
    *,
    org_id: UUID,
    lot_id: UUID,
    status: LotStatus = LotStatus.ACTIVE,
) -> LotSnapshot:
    now = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
    lot = LotSnapshot(
        id=lot_id,
        organization_id=org_id,
        farm_id=uuid4(),
        code="CEBA-01",
        lot_type=LotType.FATTENING,
        status=status,
        current_head_count=25,
        available_quantity=25,
        committed_quantity=0,
        market_lock_status=MarketLockStatus.UNLOCKED,
        current_total_weight_kg=WeightKg(Decimal("7500.0000")),
        last_avg_weight_kg=WeightKg(Decimal("300.0000")),
        version=1,
        opened_at=now,
        closed_at=now if status == LotStatus.CLOSED else None,
    )
    state.lots[(org_id, lot_id)] = lot
    return lot


async def test_inventory_http_rbac_tenant_isolation_and_outbox() -> None:
    app, state = _create_inventory_test_app()
    org_a = uuid4()
    org_b = uuid4()
    owner_headers = _auth_header(app, org_a, ActorRole.OWNER)
    manager_headers = _auth_header(app, org_a, ActorRole.MANAGER)
    operator_headers = _auth_header(app, org_a, ActorRole.OPERATOR)
    org_b_headers = _auth_header(app, org_b, ActorRole.OWNER)

    active_lot_id = uuid4()
    _seed_lot(state, org_id=org_a, lot_id=active_lot_id, status=LotStatus.ACTIVE)
    now_iso = datetime(2026, 12, 15, 17, 0, tzinfo=UTC).isoformat()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        unauth = await client.get("/api/v1/inventory/items")
        assert unauth.status_code == 401

        op_create = await client.post(
            "/api/v1/inventory/items",
            headers=operator_headers,
            json={
                "sku": "SAL-OP",
                "name": "Sal Operador",
                "unit_of_measure": "KG",
            },
        )
        assert op_create.status_code == 403

        create_item = await client.post(
            "/api/v1/inventory/items",
            headers=owner_headers,
            json={
                "sku": "sal-8",
                "name": "Sal Mineralizada 8%",
                "unit_of_measure": "kg",
                "min_stock_alert": "10.0000",
            },
        )
        assert create_item.status_code == 201
        item_id = create_item.json()["id"]
        assert create_item.json()["sku"] == "SAL-8"
        assert create_item.json()["is_low_stock"] is True
        assert f"SET LOCAL app.current_organization_id = '{org_a}'" in state.executed_sql

        org_b_list = await client.get("/api/v1/inventory/items", headers=org_b_headers)
        assert org_b_list.status_code == 200
        assert org_b_list.json() == []

        org_b_detail = await client.get(
            f"/api/v1/inventory/items/{item_id}",
            headers=org_b_headers,
        )
        assert org_b_detail.status_code == 404

        op_purchase = await client.post(
            f"/api/v1/inventory/items/{item_id}/purchases",
            headers=operator_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity": "10.0000",
                "unit_cost_cop": "2500.0000",
                "occurred_at": now_iso,
            },
        )
        assert op_purchase.status_code == 403

        op_adjust = await client.post(
            f"/api/v1/inventory/items/{item_id}/adjustments",
            headers=operator_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity_delta": "2.0000",
                "occurred_at": now_iso,
            },
        )
        assert op_adjust.status_code == 403

        purchase_res = await client.post(
            f"/api/v1/inventory/items/{item_id}/purchases",
            headers=manager_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity": "20.0000",
                "unit_cost_cop": "2500.0000",
                "occurred_at": now_iso,
                "notes": "Compra inicial",
            },
        )
        assert purchase_res.status_code == 201
        assert purchase_res.json()["item"]["current_stock"] == "20.0000"
        assert purchase_res.json()["item"]["is_low_stock"] is False
        assert purchase_res.json()["movement"]["total_cost_cop"] == "50000.00"
        assert state.pump_calls == []
        assert state.outbox == []

        consume_event_id = str(uuid4())
        consume_res = await client.post(
            f"/api/v1/inventory/items/{item_id}/consumptions",
            headers=operator_headers,
            json={
                "client_event_id": consume_event_id,
                "quantity": "15.0000",
                "target_lot_id": str(active_lot_id),
                "occurred_at": now_iso,
                "notes": "Suplementacion potrero",
            },
        )
        assert consume_res.status_code == 201
        assert consume_res.json()["idempotent_replay"] is False
        assert consume_res.json()["item"]["current_stock"] == "5.0000"
        assert consume_res.json()["item"]["is_low_stock"] is True
        assert consume_res.json()["movement"]["total_cost_cop"] == "37500.00"
        assert state.pump_calls == [org_a]
        assert len(state.outbox) == 1

        replay_res = await client.post(
            f"/api/v1/inventory/items/{item_id}/consumptions",
            headers=operator_headers,
            json={
                "client_event_id": consume_event_id,
                "quantity": "15.0000",
                "target_lot_id": str(active_lot_id),
                "occurred_at": now_iso,
            },
        )
        assert replay_res.status_code == 200
        assert replay_res.json()["idempotent_replay"] is True
        assert state.pump_calls == [org_a]
        assert len(state.outbox) == 1

        low_stock_list = await client.get(
            "/api/v1/inventory/items?low_stock_only=true",
            headers=operator_headers,
        )
        assert low_stock_list.status_code == 200
        assert len(low_stock_list.json()) == 1

        movements_res = await client.get(
            f"/api/v1/inventory/items/{item_id}/movements",
            headers=operator_headers,
        )
        assert movements_res.status_code == 200
        assert len(movements_res.json()) == 2


async def test_inventory_http_validation_float_bool_and_conflicts() -> None:
    app, state = _create_inventory_test_app()
    org_id = uuid4()
    owner_headers = _auth_header(app, org_id, ActorRole.OWNER)
    active_lot_id = uuid4()
    closed_lot_id = uuid4()
    _seed_lot(state, org_id=org_id, lot_id=active_lot_id, status=LotStatus.ACTIVE)
    _seed_lot(state, org_id=org_id, lot_id=closed_lot_id, status=LotStatus.CLOSED)
    now_iso = datetime(2026, 12, 15, 18, 0, tzinfo=UTC).isoformat()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        bad_float = await client.post(
            "/api/v1/inventory/items",
            headers=owner_headers,
            json={
                "sku": "IVER-01",
                "name": "Ivermectina",
                "unit_of_measure": "ML",
                "min_stock_alert": 12.5,
            },
        )
        assert bad_float.status_code == 422

        bad_extra_org = await client.post(
            "/api/v1/inventory/items",
            headers=owner_headers,
            json={
                "organization_id": str(uuid4()),
                "sku": "IVER-01",
                "name": "Ivermectina",
                "unit_of_measure": "ML",
            },
        )
        assert bad_extra_org.status_code == 422

        created = await client.post(
            "/api/v1/inventory/items",
            headers=owner_headers,
            json={
                "sku": "IVER-01",
                "name": "Ivermectina",
                "unit_of_measure": "ML",
                "min_stock_alert": "5.0000",
            },
        )
        assert created.status_code == 201
        item_id = created.json()["id"]

        dup_sku = await client.post(
            "/api/v1/inventory/items",
            headers=owner_headers,
            json={
                "sku": "iver-01",
                "name": "Ivermectina Duplicada",
                "unit_of_measure": "ML",
            },
        )
        assert dup_sku.status_code == 409

        bad_bool_purchase = await client.post(
            f"/api/v1/inventory/items/{item_id}/purchases",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity": True,
                "unit_cost_cop": "1000",
                "occurred_at": now_iso,
            },
        )
        assert bad_bool_purchase.status_code == 422

        zero_qty_purchase = await client.post(
            f"/api/v1/inventory/items/{item_id}/purchases",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity": "0",
                "unit_cost_cop": "1000",
                "occurred_at": now_iso,
            },
        )
        assert zero_qty_purchase.status_code == 422

        zero_delta_adj = await client.post(
            f"/api/v1/inventory/items/{item_id}/adjustments",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity_delta": "0.0000",
                "occurred_at": now_iso,
            },
        )
        assert zero_delta_adj.status_code == 422

        purchase_ok = await client.post(
            f"/api/v1/inventory/items/{item_id}/purchases",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity": "10.0000",
                "unit_cost_cop": "500.0000",
                "occurred_at": now_iso,
            },
        )
        assert purchase_ok.status_code == 201

        stale_version = await client.post(
            f"/api/v1/inventory/items/{item_id}/adjustments",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity_delta": "-1.0000",
                "occurred_at": now_iso,
                "expected_version": 1,
            },
        )
        assert stale_version.status_code == 409

        insufficient = await client.post(
            f"/api/v1/inventory/items/{item_id}/consumptions",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity": "11.0000",
                "target_lot_id": str(active_lot_id),
                "occurred_at": now_iso,
            },
        )
        assert insufficient.status_code == 409

        closed_lot = await client.post(
            f"/api/v1/inventory/items/{item_id}/consumptions",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity": "2.0000",
                "target_lot_id": str(closed_lot_id),
                "occurred_at": now_iso,
            },
        )
        assert closed_lot.status_code == 409

        missing_lot = await client.post(
            f"/api/v1/inventory/items/{item_id}/consumptions",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "quantity": "2.0000",
                "target_lot_id": str(uuid4()),
                "occurred_at": now_iso,
            },
        )
        assert missing_lot.status_code == 404
