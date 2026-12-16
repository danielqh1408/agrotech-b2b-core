from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from src.modules.finance.presentation import router as finance_router
from src.modules.identity.presentation import router as identity_router
from src.modules.inventory.presentation import router as inventory_router
from src.modules.production.presentation import router as production_router
from src.shared.config import get_settings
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


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(title=settings.app_name, lifespan=lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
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
            service=settings.app_name,
            environment=settings.app_env,
        )

    return application


app = create_app()
