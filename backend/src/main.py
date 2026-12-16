from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from src.modules.finance.infrastructure.container import (
    FinanceContainer,
    build_finance_container,
)
from src.modules.finance.infrastructure.outbox_handlers import (
    FINANCE_INVENTORY_CONSUMPTION_CONSUMER,
)
from src.modules.finance.presentation import router as finance_router
from src.modules.identity.infrastructure.container import (
    IdentityContainer,
    build_identity_container,
)
from src.modules.identity.presentation import router as identity_router
from src.modules.inventory.contracts import INVENTORY_CONSUMED_V1
from src.modules.inventory.infrastructure.container import (
    InventoryContainer,
    build_inventory_container,
)
from src.modules.inventory.presentation import router as inventory_router
from src.modules.production.infrastructure.container import (
    ProductionContainer,
    build_production_container,
)
from src.modules.production.presentation import router as production_router
from src.modules.production.presentation.dependencies import OutboxPumpPort
from src.shared.config import Settings, get_settings
from src.shared.database import dispose_engine
from src.shared.outbox import EventRegistry, InProcessOutboxPump

outbox_registry = EventRegistry()
outbox_pump = InProcessOutboxPump(registry=outbox_registry)


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    environment: str


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    active_pump = getattr(app.state, "outbox_pump", outbox_pump)
    if isinstance(active_pump, InProcessOutboxPump):
        await active_pump.drain_on_startup()
    yield
    await dispose_engine()


def _ensure_default_outbox_consumers(finance_container: FinanceContainer) -> None:
    registered = outbox_registry.get_consumers(INVENTORY_CONSUMED_V1)
    if not any(
        consumer.consumer_name == FINANCE_INVENTORY_CONSUMPTION_CONSUMER
        for consumer in registered
    ):
        outbox_registry.register(
            INVENTORY_CONSUMED_V1,
            FINANCE_INVENTORY_CONSUMPTION_CONSUMER,
            finance_container.inventory_consumed_handler,
        )


def create_app(
    settings: Settings | None = None,
    identity_container: IdentityContainer | None = None,
    production_container: ProductionContainer | None = None,
    inventory_container: InventoryContainer | None = None,
    finance_container: FinanceContainer | None = None,
    pump: OutboxPumpPort | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()
    resolved_identity_container = identity_container or build_identity_container(
        resolved_settings
    )
    resolved_production_container = production_container or build_production_container()
    resolved_inventory_container = inventory_container or build_inventory_container(
        production_query_port=resolved_production_container.query_port
    )
    resolved_finance_container = finance_container or build_finance_container(
        production_query_port=resolved_production_container.query_port
    )
    if pump is not None:
        resolved_outbox_pump: OutboxPumpPort = pump
    elif finance_container is not None:
        custom_registry = EventRegistry()
        custom_registry.register(
            INVENTORY_CONSUMED_V1,
            FINANCE_INVENTORY_CONSUMPTION_CONSUMER,
            resolved_finance_container.inventory_consumed_handler,
        )
        resolved_outbox_pump = InProcessOutboxPump(registry=custom_registry)
    else:
        _ensure_default_outbox_consumers(resolved_finance_container)
        resolved_outbox_pump = outbox_pump

    application = FastAPI(title=resolved_settings.app_name, lifespan=lifespan)
    application.state.settings = resolved_settings
    application.state.identity_container = resolved_identity_container
    application.state.identity_token_provider = resolved_identity_container.token_provider
    application.state.production_container = resolved_production_container
    application.state.production_query_port = resolved_production_container.query_port
    application.state.inventory_container = resolved_inventory_container
    application.state.inventory_query_port = resolved_inventory_container.query_port
    application.state.finance_container = resolved_finance_container
    application.state.finance_query_port = resolved_finance_container.query_port
    application.state.outbox_registry = outbox_registry
    application.state.outbox_pump = resolved_outbox_pump

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(identity_router)
    application.include_router(production_router)
    application.include_router(inventory_router)
    application.include_router(finance_router)

    @application.get("/health", response_model=HealthResponse, tags=["health"])
    async def health_check() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=resolved_settings.app_name,
            environment=resolved_settings.app_env,
        )

    return application


app = create_app()
