from dataclasses import replace
from uuid import UUID

import pytest

from src.modules.identity.application.dtos import (
    AuthenticateUserCommand,
    RegisterOrganizationCommand,
)
from src.modules.identity.application.use_cases import (
    AuthenticateUserUseCase,
    GetCurrentActorUseCase,
    RefreshSessionUseCase,
    RegisterOrganizationUseCase,
)
from src.modules.identity.contracts.dtos import TenantActor
from src.modules.identity.domain.entities import (
    ActorRecord,
    Organization,
    OrganizationMember,
    User,
)
from src.modules.identity.domain.enums import ActorRole, TokenType
from src.modules.identity.domain.exceptions import (
    DuplicateEmailError,
    DuplicateTaxIdError,
    InactiveAccountError,
    InvalidCredentialsError,
    InvalidTokenError,
    WeakPasswordError,
)
from src.modules.identity.domain.value_objects import EmailAddress
from src.modules.identity.infrastructure.password_hasher import Argon2PasswordHasher
from src.modules.identity.infrastructure.token_provider import JwtTokenProvider


class InMemoryIdentityRepository:
    def __init__(self) -> None:
        self.records_by_email: dict[str, ActorRecord] = {}
        self.records_by_user_org: dict[tuple[UUID, UUID], ActorRecord] = {}

    async def create_organization_with_owner(
        self,
        organization: Organization,
        user: User,
        membership: OrganizationMember,
    ) -> ActorRecord:
        if user.email.value in self.records_by_email:
            raise DuplicateEmailError("An account with this email already exists")
        for existing in self.records_by_email.values():
            if existing.organization.tax_id_nit == organization.tax_id_nit:
                raise DuplicateTaxIdError("An organization with this tax ID already exists")
        record = ActorRecord(user=user, organization=organization, membership=membership)
        self.records_by_email[user.email.value] = record
        self.records_by_user_org[(user.id, organization.id)] = record
        return record

    async def get_actor_by_email(self, email: EmailAddress) -> ActorRecord | None:
        return self.records_by_email.get(email.value)

    async def get_actor_by_user_and_org(
        self,
        user_id: UUID,
        organization_id: UUID,
    ) -> ActorRecord | None:
        return self.records_by_user_org.get((user_id, organization_id))


def _build_use_cases() -> tuple[
    InMemoryIdentityRepository,
    Argon2PasswordHasher,
    JwtTokenProvider,
    RegisterOrganizationUseCase,
    AuthenticateUserUseCase,
    RefreshSessionUseCase,
    GetCurrentActorUseCase,
]:
    repo = InMemoryIdentityRepository()
    hasher = Argon2PasswordHasher()
    tokens = JwtTokenProvider(secret_key="unit-test-jwt-secret-key-minimum-32-chars")
    return (
        repo,
        hasher,
        tokens,
        RegisterOrganizationUseCase(repo, hasher, tokens),
        AuthenticateUserUseCase(repo, hasher, tokens),
        RefreshSessionUseCase(repo, tokens),
        GetCurrentActorUseCase(repo),
    )


async def test_register_and_login_with_normalized_email() -> None:
    repo, _, _, register_uc, login_uc, _, me_uc = _build_use_cases()

    registered = await register_uc.execute(
        RegisterOrganizationCommand(
            legal_name="Ganaderia Los Llanos SAS",
            tax_id_nit="900111222-3",
            full_name="Pedro Gomez",
            email="  Pedro.Gomez@Llanos.CO  ",
            password="StrongPassword123",
        )
    )
    assert registered.actor.role == ActorRole.OWNER
    assert registered.email == "pedro.gomez@llanos.co"
    assert len(repo.records_by_email) == 1

    logged_in = await login_uc.execute(
        AuthenticateUserCommand(
            email="PEDRO.GOMEZ@llanos.co",
            password="StrongPassword123",
        )
    )
    assert logged_in.actor == registered.actor

    profile = await me_uc.execute(logged_in.actor)
    assert profile.email == "pedro.gomez@llanos.co"
    assert profile.organization_legal_name == "Ganaderia Los Llanos SAS"


async def test_register_rejects_weak_password_and_duplicates() -> None:
    _, _, _, register_uc, _, _, _ = _build_use_cases()

    with pytest.raises(WeakPasswordError):
        await register_uc.execute(
            RegisterOrganizationCommand(
                legal_name="Finca Uno",
                tax_id_nit="900000001-1",
                full_name="Maria Perez",
                email="maria@finca.co",
                password="short",
            )
        )

    await register_uc.execute(
        RegisterOrganizationCommand(
            legal_name="Finca Uno",
            tax_id_nit="900000001-1",
            full_name="Maria Perez",
            email="maria@finca.co",
            password="ValidPassword123",
        )
    )

    with pytest.raises(DuplicateEmailError):
        await register_uc.execute(
            RegisterOrganizationCommand(
                legal_name="Finca Dos",
                tax_id_nit="900000002-2",
                full_name="Otro Usuario",
                email="MARIA@finca.co",
                password="ValidPassword123",
            )
        )

    with pytest.raises(DuplicateTaxIdError):
        await register_uc.execute(
            RegisterOrganizationCommand(
                legal_name="Finca Dos",
                tax_id_nit="900000001-1",
                full_name="Otro Usuario",
                email="otro@finca.co",
                password="ValidPassword123",
            )
        )


async def test_authenticate_returns_uniform_error_on_bad_credentials_or_inactive_user() -> None:
    repo, _, _, register_uc, login_uc, _, _ = _build_use_cases()

    registered = await register_uc.execute(
        RegisterOrganizationCommand(
            legal_name="Finca Activa",
            tax_id_nit="900333444-5",
            full_name="Laura Torres",
            email="laura@finca.co",
            password="ValidPassword123",
        )
    )

    with pytest.raises(InvalidCredentialsError, match="Invalid email or password"):
        await login_uc.execute(
            AuthenticateUserCommand(email="unknown@finca.co", password="ValidPassword123")
        )

    with pytest.raises(InvalidCredentialsError, match="Invalid email or password"):
        await login_uc.execute(
            AuthenticateUserCommand(email="laura@finca.co", password="WrongPassword")
        )

    record = repo.records_by_email["laura@finca.co"]
    inactive_record = replace(record, user=replace(record.user, is_active=False))
    repo.records_by_email["laura@finca.co"] = inactive_record
    repo.records_by_user_org[(registered.actor.user_id, registered.actor.organization_id)] = (
        inactive_record
    )

    with pytest.raises(InvalidCredentialsError, match="Invalid email or password"):
        await login_uc.execute(
            AuthenticateUserCommand(email="laura@finca.co", password="ValidPassword123")
        )


async def test_refresh_session_revalidates_membership_role_and_active_status() -> None:
    repo, _, token_provider, register_uc, _, refresh_uc, me_uc = _build_use_cases()

    registered = await register_uc.execute(
        RegisterOrganizationCommand(
            legal_name="Hacienda Verde",
            tax_id_nit="900777888-9",
            full_name="Luis Rojas",
            email="luis@verde.co",
            password="ValidPassword123",
        )
    )

    with pytest.raises(InvalidTokenError):
        await refresh_uc.execute(registered.tokens.access_token)

    key = (registered.actor.user_id, registered.actor.organization_id)
    current = repo.records_by_user_org[key]
    demoted = replace(
        current,
        membership=replace(current.membership, role=ActorRole.OPERATOR),
    )
    repo.records_by_user_org[key] = demoted

    refreshed = await refresh_uc.execute(registered.tokens.refresh_token)
    assert refreshed.actor.role == ActorRole.OPERATOR
    claims = token_provider.verify_token(
        refreshed.tokens.access_token,
        expected_type=TokenType.ACCESS,
    )
    assert claims.role == ActorRole.OPERATOR

    repo.records_by_user_org[key] = replace(
        demoted,
        user=replace(demoted.user, is_active=False),
    )
    with pytest.raises(InactiveAccountError):
        await refresh_uc.execute(refreshed.tokens.refresh_token)
    with pytest.raises(InactiveAccountError):
        await me_uc.execute(
            TenantActor(
                user_id=registered.actor.user_id,
                organization_id=registered.actor.organization_id,
                role=ActorRole.OPERATOR,
            )
        )

    del repo.records_by_user_org[key]
    with pytest.raises(InactiveAccountError):
        await refresh_uc.execute(refreshed.tokens.refresh_token)
