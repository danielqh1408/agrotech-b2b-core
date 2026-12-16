from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from src.modules.finance.presentation import router as finance_router
from src.modules.identity.infrastructure.container import (
    IdentityContainer,
    build_identity_container,
)
from src.modules.identity.presentation import router as identity_router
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
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await outbox_pump.drain_on_startup()
    yield
    await dispose_engine()


def create_app(
    settings: Settings | None = None,
    identity_container: IdentityContainer | None = None,
    production_container: ProductionContainer | None = None,
    inventory_container: InventoryContainer | None = None,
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
    resolved_outbox_pump = pump or outbox_pump

    application = FastAPI(title=resolved_settings.app_name, lifespan=lifespan)
    application.state.settings = resolved_settings
    application.state.identity_container = resolved_identity_container
    application.state.identity_token_provider = resolved_identity_container.token_provider
    application.state.production_container = resolved_production_container
    application.state.production_query_port = resolved_production_container.query_port
    application.state.inventory_container = resolved_inventory_container
    application.state.inventory_query_port = resolved_inventory_container.query_port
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
