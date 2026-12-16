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
from src.modules.production.application.dtos import ReserveLotOfferCommand
from src.modules.production.domain.entities import Farm, LivestockEvent, ProductionLot
from src.modules.production.domain.enums import LotStatus, LotType
from src.modules.production.domain.exceptions import DuplicateLotCodeError
from src.modules.production.domain.ports import ProductionUnitOfWorkPort
from src.modules.production.infrastructure.container import build_production_container
from src.shared.config import Settings
from src.shared.database import TenantUnitOfWork
from src.shared.kernel.errors import ConcurrencyConflictError
from src.shared.kernel.events import DomainEvent


class _SharedProductionState:
    def __init__(self) -> None:
        self.farms: dict[tuple[UUID, UUID], Farm] = {}
        self.lots: dict[tuple[UUID, UUID], ProductionLot] = {}
        self.events: dict[tuple[UUID, UUID], LivestockEvent] = {}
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


class _HttpFarmRepo:
    def __init__(self, state: _SharedProductionState, org_id: UUID) -> None:
        self._state = state
        self._org_id = org_id

    async def add(self, farm: Farm) -> Farm:
        self._state.farms[(self._org_id, farm.id)] = farm
        return farm

    async def get_by_id(self, farm_id: UUID) -> Farm | None:
        return self._state.farms.get((self._org_id, farm_id))

    async def list_all(self) -> list[Farm]:
        return [
            farm for (org, _), farm in self._state.farms.items() if org == self._org_id
        ]


class _HttpLotRepo:
    def __init__(self, state: _SharedProductionState, org_id: UUID) -> None:
        self._state = state
        self._org_id = org_id

    async def add(self, lot: ProductionLot) -> ProductionLot:
        if await self.exists_by_code(lot.code):
            raise DuplicateLotCodeError("Duplicate lot code")
        self._state.lots[(self._org_id, lot.id)] = lot
        return lot

    async def get_by_id(self, lot_id: UUID) -> ProductionLot | None:
        return self._state.lots.get((self._org_id, lot_id))

    async def get_by_id_for_update(self, lot_id: UUID) -> ProductionLot | None:
        return self._state.lots.get((self._org_id, lot_id))

    async def exists_by_code(self, code: str) -> bool:
        return any(
            lot.code == code
            for (org, _), lot in self._state.lots.items()
            if org == self._org_id
        )

    async def list_filtered(
        self,
        *,
        farm_id: UUID | None = None,
        lot_type: LotType | None = None,
        status: LotStatus | None = None,
    ) -> list[ProductionLot]:
        items: list[ProductionLot] = []
        for (org, _), lot in self._state.lots.items():
            if org != self._org_id:
                continue
            if farm_id is not None and lot.farm_id != farm_id:
                continue
            if lot_type is not None and lot.lot_type != lot_type:
                continue
            if status is not None and lot.status != status:
                continue
            items.append(lot)
        return items

    async def update_with_optimistic_lock(
        self,
        lot: ProductionLot,
        *,
        expected_version: int,
    ) -> ProductionLot:
        current = self._state.lots.get((self._org_id, lot.id))
        if current is None or current.version != expected_version:
            raise ConcurrencyConflictError("Version conflict")
        self._state.lots[(self._org_id, lot.id)] = lot
        return lot


class _HttpEventRepo:
    def __init__(self, state: _SharedProductionState, org_id: UUID) -> None:
        self._state = state
        self._org_id = org_id

    async def add(self, event: LivestockEvent) -> LivestockEvent:
        self._state.events[(self._org_id, event.client_event_id)] = event
        return event

    async def get_by_client_event_id(
        self,
        client_event_id: UUID,
    ) -> LivestockEvent | None:
        return self._state.events.get((self._org_id, client_event_id))

    async def list_by_lot_id(self, lot_id: UUID) -> list[LivestockEvent]:
        return [
            event
            for (org, _), event in self._state.events.items()
            if org == self._org_id and event.lot_id == lot_id
        ]


class _HttpOutboxAdapter:
    def __init__(self, state: _SharedProductionState) -> None:
        self._state = state

    async def stage(self, event: DomainEvent) -> None:
        self._state.outbox.append(event)


class _HttpProductionUoW:
    def __init__(
        self,
        tenant_uow: TenantUnitOfWork,
        state: _SharedProductionState,
    ) -> None:
        self._tenant_uow = tenant_uow
        self._state = state
        org_id = tenant_uow.organization_id
        self._farms = _HttpFarmRepo(state, org_id)
        self._lots = _HttpLotRepo(state, org_id)
        self._events = _HttpEventRepo(state, org_id)
        self._outbox = _HttpOutboxAdapter(state)

    @property
    def organization_id(self) -> UUID:
        return self._tenant_uow.organization_id

    @property
    def farms(self) -> _HttpFarmRepo:
        return self._farms

    @property
    def lots(self) -> _HttpLotRepo:
        return self._lots

    @property
    def events(self) -> _HttpEventRepo:
        return self._events

    @property
    def outbox(self) -> _HttpOutboxAdapter:
        return self._outbox

    async def __aenter__(self) -> ProductionUnitOfWorkPort:
        await self._tenant_uow.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self._tenant_uow.__aexit__(exc_type, exc_val, exc_tb)


class _RecordingOutboxPump:
    def __init__(self, state: _SharedProductionState) -> None:
        self._state = state

    def schedule_post_commit(
        self,
        background_tasks: BackgroundTasks,
        organization_id: UUID,
    ) -> None:
        background_tasks.add_task(self._record, organization_id)

    async def _record(self, organization_id: UUID) -> None:
        self._state.pump_calls.append(organization_id)


def _create_production_test_app() -> tuple[Any, _SharedProductionState]:
    settings = Settings.model_validate(
        {
            "jwt_secret_key": "production-http-contract-test-secret-key",
            "auth_cookie_secure": False,
        }
    )
    state = _SharedProductionState()
    identity_container = build_identity_container(settings)
    production_container = build_production_container(
        uow_factory=lambda tenant_uow: _HttpProductionUoW(tenant_uow, state),
    )
    app = create_app(
        settings=settings,
        identity_container=identity_container,
        production_container=production_container,
        pump=_RecordingOutboxPump(state),
    )
    app.state.session_factory = lambda: _RecordingSession(state.executed_sql)
    return app, state


def _auth_header(app: Any, org_id: UUID, role: ActorRole) -> dict[str, str]:
    token_provider = app.state.identity_token_provider
    tokens = token_provider.issue_token_pair(uuid4(), org_id, role)
    return {"Authorization": f"Bearer {tokens.access_token}"}


async def test_production_http_rbac_and_tenant_isolation() -> None:
    app, state = _create_production_test_app()
    org_a = uuid4()
    org_b = uuid4()
    owner_headers = _auth_header(app, org_a, ActorRole.OWNER)
    manager_headers = _auth_header(app, org_a, ActorRole.MANAGER)
    operator_headers = _auth_header(app, org_a, ActorRole.OPERATOR)
    org_b_headers = _auth_header(app, org_b, ActorRole.OWNER)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        unauth = await client.get("/api/v1/farms")
        assert unauth.status_code == 401

        op_create_farm = await client.post(
            "/api/v1/farms",
            headers=operator_headers,
            json={
                "name": "Finca Operador",
                "sector_type": "LIVESTOCK_BOVINE",
                "dane_municipality_code": "05001",
                "total_area_hectares": "50.0",
            },
        )
        assert op_create_farm.status_code == 403

        create_farm = await client.post(
            "/api/v1/farms",
            headers=owner_headers,
            json={
                "name": "Hacienda La Vega",
                "sector_type": "LIVESTOCK_BOVINE",
                "dane_municipality_code": "05001",
                "total_area_hectares": "240.5",
            },
        )
        assert create_farm.status_code == 201
        farm_id = create_farm.json()["id"]
        assert create_farm.json()["organization_id"] == str(org_a)
        assert f"SET LOCAL app.current_organization_id = '{org_a}'" in state.executed_sql

        op_list_farms = await client.get(
            f"/api/v1/farms?organization_id={org_b}",
            headers={**operator_headers, "X-Organization-Id": str(org_b)},
        )
        assert op_list_farms.status_code == 200
        assert len(op_list_farms.json()) == 1

        org_b_farms = await client.get("/api/v1/farms", headers=org_b_headers)
        assert org_b_farms.status_code == 200
        assert org_b_farms.json() == []

        op_create_lot = await client.post(
            "/api/v1/lots",
            headers=operator_headers,
            json={"farm_id": farm_id, "code": "LOT-OP", "lot_type": "FATTENING"},
        )
        assert op_create_lot.status_code == 403

        create_lot = await client.post(
            "/api/v1/lots",
            headers=manager_headers,
            json={
                "farm_id": farm_id,
                "code": "CEBA-01",
                "lot_type": "FATTENING",
                "initial_head_count": 10,
                "initial_avg_weight_kg": "310.0",
            },
        )
        assert create_lot.status_code == 201
        lot_id = create_lot.json()["id"]

        org_b_lot_detail = await client.get(f"/api/v1/lots/{lot_id}", headers=org_b_headers)
        assert org_b_lot_detail.status_code == 404

        op_event = await client.post(
            f"/api/v1/lots/{lot_id}/events",
            headers=operator_headers,
            json={
                "client_event_id": str(uuid4()),
                "event_type": "WEIGHING",
                "head_count": 0,
                "weight_kg": "355.25",
                "occurred_at": datetime.now(UTC).isoformat(),
            },
        )
        assert op_event.status_code == 201
        assert op_event.json()["lot"]["last_avg_weight_kg"] == "355.2500"
        assert state.pump_calls == [org_a]

        op_close = await client.post(f"/api/v1/lots/{lot_id}/close", headers=operator_headers)
        assert op_close.status_code == 403


async def test_production_http_validation_float_bool_and_conflicts() -> None:
    app, state = _create_production_test_app()
    org_id = uuid4()
    owner_headers = _auth_header(app, org_id, ActorRole.OWNER)
    now_iso = datetime.now(UTC).isoformat()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        float_area = await client.post(
            "/api/v1/farms",
            headers=owner_headers,
            json={
                "name": "Finca Float",
                "sector_type": "LIVESTOCK_BOVINE",
                "dane_municipality_code": "05001",
                "total_area_hectares": 420.5,
            },
        )
        assert float_area.status_code == 422

        bool_area = await client.post(
            "/api/v1/farms",
            headers=owner_headers,
            json={
                "name": "Finca Bool",
                "sector_type": "LIVESTOCK_BOVINE",
                "dane_municipality_code": "05001",
                "total_area_hectares": True,
            },
        )
        assert bool_area.status_code == 422

        farm_resp = await client.post(
            "/api/v1/farms",
            headers=owner_headers,
            json={
                "name": "Hacienda Central",
                "sector_type": "LIVESTOCK_BOVINE",
                "dane_municipality_code": "68001",
                "total_area_hectares": "500.0000",
            },
        )
        assert farm_resp.status_code == 201
        farm_id = farm_resp.json()["id"]

        breeding_resp = await client.post(
            "/api/v1/lots",
            headers=owner_headers,
            json={
                "farm_id": farm_id,
                "code": "CRIA-A",
                "lot_type": "BREEDING",
                "initial_head_count": 10,
                "initial_avg_weight_kg": "200",
            },
        )
        assert breeding_resp.status_code == 201
        breeding_id = breeding_resp.json()["id"]

        fattening_resp = await client.post(
            "/api/v1/lots",
            headers=owner_headers,
            json={
                "farm_id": farm_id,
                "code": "CEBA-A",
                "lot_type": "FATTENING",
                "initial_head_count": 8,
                "initial_avg_weight_kg": "350",
            },
        )
        assert fattening_resp.status_code == 201
        fattening_id = fattening_resp.json()["id"]

        dup_code = await client.post(
            "/api/v1/lots",
            headers=owner_headers,
            json={
                "farm_id": farm_id,
                "code": "CEBA-A",
                "lot_type": "FATTENING",
            },
        )
        assert dup_code.status_code == 409

        float_weight = await client.post(
            f"/api/v1/lots/{fattening_id}/events",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "event_type": "WEIGHING",
                "head_count": 0,
                "weight_kg": 420.5,
                "occurred_at": now_iso,
            },
        )
        assert float_weight.status_code == 422

        bool_head_count = await client.post(
            f"/api/v1/lots/{fattening_id}/events",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "event_type": "PURCHASE",
                "head_count": True,
                "weight_kg": "300",
                "occurred_at": now_iso,
            },
        )
        assert bool_head_count.status_code == 422

        for disallowed in ("BIRTH", "WEANING", "CULL_SALE"):
            disallowed_resp = await client.post(
                f"/api/v1/lots/{fattening_id}/events",
                headers=owner_headers,
                json={
                    "client_event_id": str(uuid4()),
                    "event_type": disallowed,
                    "head_count": 1,
                    "occurred_at": now_iso,
                },
            )
            assert disallowed_resp.status_code == 422

        reserve_uc = app.state.production_container.reserve_offer
        await reserve_uc.execute(
            _HttpProductionUoW(
                TenantUnitOfWork(org_id, session_factory=app.state.session_factory),
                state,
            ),
            ReserveLotOfferCommand(lot_id=UUID(fattening_id), head_count=5),
        )

        exceeds_available = await client.post(
            f"/api/v1/lots/{fattening_id}/events",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "event_type": "SALE",
                "head_count": 4,
                "weight_kg": "400",
                "unit_cost_cop": "2800000",
                "occurred_at": now_iso,
            },
        )
        assert exceeds_available.status_code == 409

        zero_transfer = await client.post(
            "/api/v1/lots/transfers",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "source_lot_id": breeding_id,
                "destination_lot_id": fattening_id,
                "head_count": 3,
                "unit_value_cop": "0",
                "occurred_at": now_iso,
            },
        )
        assert zero_transfer.status_code == 422

        transfer_key = str(uuid4())
        transfer_resp = await client.post(
            "/api/v1/lots/transfers",
            headers=owner_headers,
            json={
                "client_event_id": transfer_key,
                "source_lot_id": breeding_id,
                "destination_lot_id": fattening_id,
                "head_count": 3,
                "unit_value_cop": "1350000",
                "avg_weight_kg": "185.5",
                "occurred_at": now_iso,
            },
        )
        assert transfer_resp.status_code == 201
        assert transfer_resp.json()["idempotent_replay"] is False
        assert transfer_resp.json()["source_lot"]["current_head_count"] == 7
        assert transfer_resp.json()["destination_lot"]["current_head_count"] == 11
        assert len(state.pump_calls) == 1

        replay_transfer = await client.post(
            "/api/v1/lots/transfers",
            headers=owner_headers,
            json={
                "client_event_id": transfer_key,
                "source_lot_id": breeding_id,
                "destination_lot_id": fattening_id,
                "head_count": 3,
                "unit_value_cop": "1350000",
                "avg_weight_kg": "185.5",
                "occurred_at": now_iso,
            },
        )
        assert replay_transfer.status_code == 200
        assert replay_transfer.json()["idempotent_replay"] is True
        assert len(state.pump_calls) == 1

        non_empty_close = await client.post(
            f"/api/v1/lots/{breeding_id}/close",
            headers=owner_headers,
        )
        assert non_empty_close.status_code == 409

        empty_lot_resp = await client.post(
            "/api/v1/lots",
            headers=owner_headers,
            json={
                "farm_id": farm_id,
                "code": "VACIO-01",
                "lot_type": "FATTENING",
            },
        )
        assert empty_lot_resp.status_code == 201
        empty_id = empty_lot_resp.json()["id"]

        closed_resp = await client.post(
            f"/api/v1/lots/{empty_id}/close",
            headers=owner_headers,
        )
        assert closed_resp.status_code == 200
        assert closed_resp.json()["status"] == "CLOSED"

        closed_event_resp = await client.post(
            f"/api/v1/lots/{empty_id}/events",
            headers=owner_headers,
            json={
                "client_event_id": str(uuid4()),
                "event_type": "PURCHASE",
                "head_count": 5,
                "weight_kg": "250",
                "occurred_at": now_iso,
            },
        )
        assert closed_event_resp.status_code == 409

        events_list = await client.get(
            f"/api/v1/lots/{breeding_id}/events",
            headers=owner_headers,
        )
        assert events_list.status_code == 200
        assert len(events_list.json()) == 1
        assert Decimal(events_list.json()[0]["unit_cost_cop"]) == Decimal("1350000.0000")

        filtered_lots = await client.get(
            f"/api/v1/lots?farm_id={farm_id}&lot_type=BREEDING&status=ACTIVE",
            headers=owner_headers,
        )
        assert filtered_lots.status_code == 200
        assert [item["id"] for item in filtered_lots.json()] == [breeding_id]
