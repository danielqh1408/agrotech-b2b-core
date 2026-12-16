from typing import Annotated

from fastapi import Depends, Request

from src.modules.identity.application.use_cases import (
    AuthenticateUserUseCase,
    GetCurrentActorUseCase,
    RefreshSessionUseCase,
    RegisterOrganizationUseCase,
)
from src.modules.identity.infrastructure.container import IdentityContainer
from src.shared.config import Settings


def get_app_settings(request: Request) -> Settings:
    settings = getattr(request.app.state, "settings", None)
    if not isinstance(settings, Settings):
        raise RuntimeError("settings is not configured on app.state")
    return settings


def get_identity_container(request: Request) -> IdentityContainer:
    container = getattr(request.app.state, "identity_container", None)
    if not isinstance(container, IdentityContainer):
        raise RuntimeError("identity_container is not configured on app.state")
    return container


def get_register_organization_use_case(
    container: Annotated[IdentityContainer, Depends(get_identity_container)],
) -> RegisterOrganizationUseCase:
    return container.register_organization


def get_authenticate_user_use_case(
    container: Annotated[IdentityContainer, Depends(get_identity_container)],
) -> AuthenticateUserUseCase:
    return container.authenticate_user


def get_refresh_session_use_case(
    container: Annotated[IdentityContainer, Depends(get_identity_container)],
) -> RefreshSessionUseCase:
    return container.refresh_session


def get_current_actor_use_case(
    container: Annotated[IdentityContainer, Depends(get_identity_container)],
) -> GetCurrentActorUseCase:
    return container.get_current_actor
