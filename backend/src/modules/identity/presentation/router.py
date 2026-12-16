from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from src.modules.identity.application.dtos import (
    AuthenticateUserCommand,
    AuthSessionResult,
    RegisterOrganizationCommand,
)
from src.modules.identity.application.use_cases import (
    AuthenticateUserUseCase,
    GetCurrentActorUseCase,
    RefreshSessionUseCase,
    RegisterOrganizationUseCase,
)
from src.modules.identity.contracts import TenantActor, get_current_actor
from src.modules.identity.domain.exceptions import (
    DuplicateEmailError,
    DuplicateTaxIdError,
    InactiveAccountError,
    InvalidCredentialsError,
    InvalidEmailError,
    InvalidIdentityFieldError,
    InvalidTokenError,
    WeakPasswordError,
)
from src.modules.identity.presentation.cookies import (
    clear_refresh_cookie,
    set_refresh_cookie,
)
from src.modules.identity.presentation.dependencies import (
    get_app_settings,
    get_authenticate_user_use_case,
    get_current_actor_use_case,
    get_refresh_session_use_case,
    get_register_organization_use_case,
)
from src.modules.identity.presentation.schemas import (
    ActorResponse,
    AuthTokenResponse,
    LoginRequest,
    LogoutResponse,
    RegisterRequest,
)
from src.shared.config import Settings

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _to_auth_token_response(result: AuthSessionResult) -> AuthTokenResponse:
    return AuthTokenResponse(
        access_token=result.tokens.access_token,
        token_type=result.tokens.token_type,
        expires_in_seconds=result.tokens.expires_in_seconds,
        actor=ActorResponse(
            user_id=result.actor.user_id,
            organization_id=result.actor.organization_id,
            role=result.actor.role,
            email=result.email,
            full_name=result.full_name,
            organization_legal_name=result.organization_legal_name,
            organization_tax_id_nit=result.organization_tax_id_nit,
            is_active=True,
        ),
    )


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post(
    "/register",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_organization(
    payload: RegisterRequest,
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    use_case: Annotated[
        RegisterOrganizationUseCase,
        Depends(get_register_organization_use_case),
    ],
) -> AuthTokenResponse:
    command = RegisterOrganizationCommand(
        legal_name=payload.legal_name,
        tax_id_nit=payload.tax_id_nit,
        full_name=payload.full_name,
        email=payload.email,
        password=payload.password,
    )
    try:
        result = await use_case.execute(command)
    except (DuplicateEmailError, DuplicateTaxIdError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except (WeakPasswordError, InvalidEmailError, InvalidIdentityFieldError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    set_refresh_cookie(response, result.tokens.refresh_token, settings)
    return _to_auth_token_response(result)


@router.post(
    "/login",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_200_OK,
)
async def login(
    payload: LoginRequest,
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    use_case: Annotated[
        AuthenticateUserUseCase,
        Depends(get_authenticate_user_use_case),
    ],
) -> AuthTokenResponse:
    command = AuthenticateUserCommand(
        email=payload.email,
        password=payload.password,
    )
    try:
        result = await use_case.execute(command)
    except InvalidCredentialsError as exc:
        raise _unauthorized(str(exc)) from exc

    set_refresh_cookie(response, result.tokens.refresh_token, settings)
    return _to_auth_token_response(result)


@router.post(
    "/refresh",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_200_OK,
)
async def refresh_session(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    use_case: Annotated[
        RefreshSessionUseCase,
        Depends(get_refresh_session_use_case),
    ],
) -> AuthTokenResponse:
    refresh_token = request.cookies.get(settings.auth_refresh_cookie_name)
    if not refresh_token:
        raise _unauthorized("Missing refresh token")
    try:
        result = await use_case.execute(refresh_token)
    except (InvalidTokenError, InactiveAccountError) as exc:
        raise _unauthorized(str(exc)) from exc

    set_refresh_cookie(response, result.tokens.refresh_token, settings)
    return _to_auth_token_response(result)


@router.post(
    "/logout",
    response_model=LogoutResponse,
    status_code=status.HTTP_200_OK,
)
async def logout(
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> LogoutResponse:
    clear_refresh_cookie(response, settings)
    return LogoutResponse(status="ok")


@router.get(
    "/me",
    response_model=ActorResponse,
    status_code=status.HTTP_200_OK,
)
async def get_me(
    actor: Annotated[TenantActor, Depends(get_current_actor)],
    use_case: Annotated[
        GetCurrentActorUseCase,
        Depends(get_current_actor_use_case),
    ],
) -> ActorResponse:
    try:
        profile = await use_case.execute(actor)
    except InactiveAccountError as exc:
        raise _unauthorized(str(exc)) from exc

    return ActorResponse(
        user_id=profile.user_id,
        organization_id=profile.organization_id,
        role=profile.role,
        email=profile.email,
        full_name=profile.full_name,
        organization_legal_name=profile.organization_legal_name,
        organization_tax_id_nit=profile.organization_tax_id_nit,
        is_active=profile.is_active,
    )
