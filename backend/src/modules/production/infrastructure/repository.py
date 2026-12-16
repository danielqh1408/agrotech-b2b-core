from types import TracebackType
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.production.domain.entities import Farm, LivestockEvent, ProductionLot
from src.modules.production.domain.enums import LotStatus, LotType
from src.modules.production.domain.exceptions import (
    DuplicateClientEventError,
    DuplicateLotCodeError,
    FarmNotFoundError,
)
from src.modules.production.domain.ports import (
    FarmRepositoryPort,
    LivestockEventRepositoryPort,
    ProductionLotRepositoryPort,
    ProductionOutboxPort,
    ProductionUnitOfWorkPort,
)
from src.modules.production.domain.value_objects import DaneMunicipalityCode
from src.modules.production.infrastructure.models import (
    FarmModel,
    LivestockEventModel,
    ProductionLotModel,
)
from src.shared.database import TenantUnitOfWork
from src.shared.kernel.errors import ConcurrencyConflictError
from src.shared.kernel.events import DomainEvent
from src.shared.kernel.value_objects import MoneyCOP, WeightKg
from src.shared.outbox import OutboxWriter


def _extract_constraint_name(exc: IntegrityError) -> str:
    orig = exc.orig
    for candidate in (orig, getattr(orig, "__cause__", None)):
        name = getattr(candidate, "constraint_name", None)
        if isinstance(name, str) and name:
            return name
    return str(orig) if orig is not None else str(exc)


def _map_farm_entity(row: FarmModel) -> Farm:
    return Farm(
        id=row.id,
        organization_id=row.organization_id,
        name=row.name,
        sector_type=row.sector_type,
        dane_municipality_code=DaneMunicipalityCode(row.dane_municipality_code),
        total_area_hectares=row.total_area_hectares,
        created_at=row.created_at,
    )


def _map_lot_entity(row: ProductionLotModel) -> ProductionLot:
    return ProductionLot(
        id=row.id,
        organization_id=row.organization_id,
        farm_id=row.farm_id,
        code=row.code,
        lot_type=row.lot_type,
        status=row.status,
        current_head_count=row.current_head_count,
        available_quantity=row.available_quantity,
        committed_quantity=row.committed_quantity,
        market_lock_status=row.market_lock_status,
        current_total_weight_kg=WeightKg(row.current_total_weight_kg),
        version=row.version,
        opened_at=row.opened_at,
        closed_at=row.closed_at,
    )


def _map_event_entity(row: LivestockEventModel) -> LivestockEvent:
    return LivestockEvent(
        id=row.id,
        organization_id=row.organization_id,
        lot_id=row.lot_id,
        client_event_id=row.client_event_id,
        event_type=row.event_type,
        head_delta=row.head_delta,
        weight_kg=WeightKg(row.weight_kg) if row.weight_kg is not None else None,
        unit_cost_cop=MoneyCOP(row.unit_cost_cop) if row.unit_cost_cop is not None else None,
        related_lot_id=row.related_lot_id,
        notes=row.notes,
        occurred_at=row.occurred_at,
        created_at=row.created_at,
    )


class SqlAlchemyFarmRepository:
    def __init__(self, session: AsyncSession, organization_id: UUID) -> None:
        self._session = session
        self._organization_id = organization_id

    async def add(self, farm: Farm) -> Farm:
        model = FarmModel(
            id=farm.id,
            organization_id=self._organization_id,
            name=farm.name,
            sector_type=farm.sector_type,
            dane_municipality_code=farm.dane_municipality_code.value,
            total_area_hectares=farm.total_area_hectares,
            created_at=farm.created_at,
        )
        self._session.add(model)
        await self._session.flush()
        return farm

    async def get_by_id(self, farm_id: UUID) -> Farm | None:
        stmt = select(FarmModel).where(
            FarmModel.id == farm_id,
            FarmModel.organization_id == self._organization_id,
        )
        row = await self._session.scalar(stmt)
        return _map_farm_entity(row) if row is not None else None

    async def list_all(self) -> list[Farm]:
        stmt = (
            select(FarmModel)
            .where(FarmModel.organization_id == self._organization_id)
            .order_by(FarmModel.created_at.asc(), FarmModel.id.asc())
        )
        rows = (await self._session.scalars(stmt)).all()
        return [_map_farm_entity(row) for row in rows]


class SqlAlchemyProductionLotRepository:
    def __init__(self, session: AsyncSession, organization_id: UUID) -> None:
        self._session = session
        self._organization_id = organization_id

    async def add(self, lot: ProductionLot) -> ProductionLot:
        model = ProductionLotModel(
            id=lot.id,
            organization_id=self._organization_id,
            farm_id=lot.farm_id,
            code=lot.code,
            lot_type=lot.lot_type,
            status=lot.status,
            current_head_count=lot.current_head_count,
            available_quantity=lot.available_quantity,
            committed_quantity=lot.committed_quantity,
            market_lock_status=lot.market_lock_status,
            current_total_weight_kg=lot.current_total_weight_kg.value,
            version=lot.version,
            opened_at=lot.opened_at,
            closed_at=lot.closed_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            constraint = _extract_constraint_name(exc)
            if "uq_production_lots_org_farm_code" in constraint or "code" in constraint:
                raise DuplicateLotCodeError(
                    f"Production lot code '{lot.code}' already exists in this organization"
                ) from exc
            if "fk_production_lots_farm_id" in constraint:
                raise FarmNotFoundError(f"Farm '{lot.farm_id}' was not found") from exc
            raise
        return lot

    async def get_by_id(self, lot_id: UUID) -> ProductionLot | None:
        stmt = select(ProductionLotModel).where(
            ProductionLotModel.id == lot_id,
            ProductionLotModel.organization_id == self._organization_id,
        )
        row = await self._session.scalar(stmt)
        return _map_lot_entity(row) if row is not None else None

    async def get_by_id_for_update(self, lot_id: UUID) -> ProductionLot | None:
        stmt = (
            select(ProductionLotModel)
            .where(
                ProductionLotModel.id == lot_id,
                ProductionLotModel.organization_id == self._organization_id,
            )
            .with_for_update()
        )
        row = await self._session.scalar(stmt)
        return _map_lot_entity(row) if row is not None else None

    async def exists_by_code(self, code: str) -> bool:
        stmt = (
            select(ProductionLotModel.id)
            .where(
                ProductionLotModel.organization_id == self._organization_id,
                ProductionLotModel.code == code,
            )
            .limit(1)
        )
        return (await self._session.scalar(stmt)) is not None

    async def list_filtered(
        self,
        *,
        farm_id: UUID | None = None,
        lot_type: LotType | None = None,
        status: LotStatus | None = None,
    ) -> list[ProductionLot]:
        stmt = select(ProductionLotModel).where(
            ProductionLotModel.organization_id == self._organization_id
        )
        if farm_id is not None:
            stmt = stmt.where(ProductionLotModel.farm_id == farm_id)
        if lot_type is not None:
            stmt = stmt.where(ProductionLotModel.lot_type == lot_type)
        if status is not None:
            stmt = stmt.where(ProductionLotModel.status == status)
        stmt = stmt.order_by(ProductionLotModel.opened_at.desc(), ProductionLotModel.code.asc())
        rows = (await self._session.scalars(stmt)).all()
        return [_map_lot_entity(row) for row in rows]

    async def update_with_optimistic_lock(
        self,
        lot: ProductionLot,
        *,
        expected_version: int,
    ) -> ProductionLot:
        stmt = (
            update(ProductionLotModel)
            .where(
                ProductionLotModel.id == lot.id,
                ProductionLotModel.organization_id == self._organization_id,
                ProductionLotModel.version == expected_version,
            )
            .values(
                status=lot.status,
                current_head_count=lot.current_head_count,
                available_quantity=lot.available_quantity,
                committed_quantity=lot.committed_quantity,
                market_lock_status=lot.market_lock_status,
                current_total_weight_kg=lot.current_total_weight_kg.value,
                version=lot.version,
                closed_at=lot.closed_at,
            )
            .returning(ProductionLotModel.id)
        )
        updated_id = await self._session.scalar(stmt)
        if updated_id is None:
            raise ConcurrencyConflictError(
                f"Optimistic lock failed for production lot '{lot.id}' "
                f"at version {expected_version}"
            )
        return lot


class SqlAlchemyLivestockEventRepository:
    def __init__(self, session: AsyncSession, organization_id: UUID) -> None:
        self._session = session
        self._organization_id = organization_id

    async def add(self, event: LivestockEvent) -> LivestockEvent:
        model = LivestockEventModel(
            id=event.id,
            organization_id=self._organization_id,
            lot_id=event.lot_id,
            client_event_id=event.client_event_id,
            event_type=event.event_type,
            head_delta=event.head_delta,
            weight_kg=event.weight_kg.value if event.weight_kg is not None else None,
            unit_cost_cop=(
                event.unit_cost_cop.amount if event.unit_cost_cop is not None else None
            ),
            related_lot_id=event.related_lot_id,
            notes=event.notes,
            occurred_at=event.occurred_at,
            created_at=event.created_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            constraint = _extract_constraint_name(exc)
            if (
                "uq_livestock_events_org_client_event" in constraint
                or "client_event_id" in constraint
            ):
                raise DuplicateClientEventError(
                    f"client_event_id '{event.client_event_id}' was already recorded"
                ) from exc
            raise
        return event

    async def get_by_client_event_id(
        self,
        client_event_id: UUID,
    ) -> LivestockEvent | None:
        stmt = select(LivestockEventModel).where(
            LivestockEventModel.organization_id == self._organization_id,
            LivestockEventModel.client_event_id == client_event_id,
        )
        row = await self._session.scalar(stmt)
        return _map_event_entity(row) if row is not None else None

    async def list_by_lot_id(self, lot_id: UUID) -> list[LivestockEvent]:
        stmt = (
            select(LivestockEventModel)
            .where(
                LivestockEventModel.organization_id == self._organization_id,
                LivestockEventModel.lot_id == lot_id,
            )
            .order_by(
                LivestockEventModel.occurred_at.asc(),
                LivestockEventModel.created_at.asc(),
                LivestockEventModel.id.asc(),
            )
        )
        rows = (await self._session.scalars(stmt)).all()
        return [_map_event_entity(row) for row in rows]


class SqlAlchemyProductionOutboxAdapter:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def stage(self, event: DomainEvent) -> None:
        await OutboxWriter.stage(self._session, event)


class SqlAlchemyProductionUnitOfWork:
    def __init__(self, tenant_uow: TenantUnitOfWork) -> None:
        self._tenant_uow = tenant_uow
        self._farms: FarmRepositoryPort | None = None
        self._lots: ProductionLotRepositoryPort | None = None
        self._events: LivestockEventRepositoryPort | None = None
        self._outbox: ProductionOutboxPort | None = None

    @property
    def organization_id(self) -> UUID:
        return self._tenant_uow.organization_id

    @property
    def farms(self) -> FarmRepositoryPort:
        if self._farms is None:
            raise RuntimeError("ProductionUnitOfWork is not active")
        return self._farms

    @property
    def lots(self) -> ProductionLotRepositoryPort:
        if self._lots is None:
            raise RuntimeError("ProductionUnitOfWork is not active")
        return self._lots

    @property
    def events(self) -> LivestockEventRepositoryPort:
        if self._events is None:
            raise RuntimeError("ProductionUnitOfWork is not active")
        return self._events

    @property
    def outbox(self) -> ProductionOutboxPort:
        if self._outbox is None:
            raise RuntimeError("ProductionUnitOfWork is not active")
        return self._outbox

    async def __aenter__(self) -> ProductionUnitOfWorkPort:
        session = await self._tenant_uow.__aenter__()
        org_id = self._tenant_uow.organization_id
        self._farms = SqlAlchemyFarmRepository(session, org_id)
        self._lots = SqlAlchemyProductionLotRepository(session, org_id)
        self._events = SqlAlchemyLivestockEventRepository(session, org_id)
        self._outbox = SqlAlchemyProductionOutboxAdapter(session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        try:
            await self._tenant_uow.__aexit__(exc_type, exc_val, exc_tb)
        finally:
            self._farms = None
            self._lots = None
            self._events = None
            self._outbox = None
