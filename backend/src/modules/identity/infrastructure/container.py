from dataclasses import dataclass

from src.modules.identity.application.ports import (
    IdentityRepositoryPort,
    PasswordHasherPort,
    TokenProviderPort,
)
from src.modules.identity.application.use_cases import (
    AuthenticateUserUseCase,
    GetCurrentActorUseCase,
    RefreshSessionUseCase,
    RegisterOrganizationUseCase,
)
from src.modules.identity.infrastructure.password_hasher import Argon2PasswordHasher
from src.modules.identity.infrastructure.repository import SqlAlchemyIdentityRepository
from src.modules.identity.infrastructure.token_provider import JwtTokenProvider
from src.shared.config import Settings


@dataclass(frozen=True, slots=True)
class IdentityContainer:
    repository: IdentityRepositoryPort
    password_hasher: PasswordHasherPort
    token_provider: TokenProviderPort
    register_organization: RegisterOrganizationUseCase
    authenticate_user: AuthenticateUserUseCase
    refresh_session: RefreshSessionUseCase
    get_current_actor: GetCurrentActorUseCase


def build_identity_container(
    settings: Settings,
    *,
    repository: IdentityRepositoryPort | None = None,
    password_hasher: PasswordHasherPort | None = None,
    token_provider: TokenProviderPort | None = None,
) -> IdentityContainer:
    resolved_repository = repository or SqlAlchemyIdentityRepository()
    resolved_hasher = password_hasher or Argon2PasswordHasher()
    resolved_token_provider = token_provider or JwtTokenProvider(
        secret_key=settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
        access_token_expire_minutes=settings.jwt_access_token_expire_minutes,
        refresh_token_expire_days=settings.jwt_refresh_token_expire_days,
    )
    return IdentityContainer(
        repository=resolved_repository,
        password_hasher=resolved_hasher,
        token_provider=resolved_token_provider,
        register_organization=RegisterOrganizationUseCase(
            repository=resolved_repository,
            password_hasher=resolved_hasher,
            token_provider=resolved_token_provider,
        ),
        authenticate_user=AuthenticateUserUseCase(
            repository=resolved_repository,
            password_hasher=resolved_hasher,
            token_provider=resolved_token_provider,
        ),
        refresh_session=RefreshSessionUseCase(
            repository=resolved_repository,
            token_provider=resolved_token_provider,
        ),
        get_current_actor=GetCurrentActorUseCase(
            repository=resolved_repository,
        ),
    )
