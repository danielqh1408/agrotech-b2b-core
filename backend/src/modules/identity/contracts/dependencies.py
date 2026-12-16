from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.identity.contracts.dtos import TenantActor
from src.modules.identity.domain.enums import ActorRole, TokenType
from src.modules.identity.domain.exceptions import InvalidTokenError
from src.modules.identity.domain.ports import TokenProviderPort
from src.shared.database import TenantUnitOfWork

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_token_provider(request: Request) -> TokenProviderPort:
    provider = getattr(request.app.state, "identity_token_provider", None)
    if not isinstance(provider, TokenProviderPort):
        raise RuntimeError("identity_token_provider is not configured on app.state")
    return provider


def get_current_actor(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    token_provider: Annotated[TokenProviderPort, Depends(get_token_provider)],
) -> TenantActor:
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not credentials.credentials.strip()
    ):
        raise _unauthorized("Missing or invalid authorization credentials")
    try:
        claims = token_provider.verify_token(
            credentials.credentials,
            expected_type=TokenType.ACCESS,
        )
    except InvalidTokenError as exc:
        raise _unauthorized(str(exc)) from exc
    return TenantActor(
        user_id=claims.user_id,
        organization_id=claims.organization_id,
        role=claims.role,
    )


def require_roles(*allowed_roles: ActorRole) -> Callable[..., TenantActor]:
    if not allowed_roles:
        raise ValueError("require_roles requires at least one ActorRole")
    allowed_set = frozenset(allowed_roles)

    def _role_guard(
        actor: Annotated[TenantActor, Depends(get_current_actor)],
    ) -> TenantActor:
        if actor.role not in allowed_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this action",
            )
        return actor

    return _role_guard


def get_tenant_uow(
    actor: Annotated[TenantActor, Depends(get_current_actor)],
    request: Request,
) -> TenantUnitOfWork:
    session_factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state,
        "session_factory",
        None,
    )
    return TenantUnitOfWork(
        organization_id=actor.organization_id,
        session_factory=session_factory,
    )
