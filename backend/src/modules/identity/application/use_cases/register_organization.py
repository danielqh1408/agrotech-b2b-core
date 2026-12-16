from datetime import UTC, datetime
from uuid import uuid4

from src.modules.identity.application.dtos import (
    AuthSessionResult,
    RegisterOrganizationCommand,
)
from src.modules.identity.contracts.dtos import TenantActor
from src.modules.identity.domain.entities import Organization, OrganizationMember, User
from src.modules.identity.domain.enums import ActorRole
from src.modules.identity.domain.exceptions import WeakPasswordError
from src.modules.identity.domain.ports import (
    IdentityRepositoryPort,
    PasswordHasherPort,
    TokenProviderPort,
)
from src.modules.identity.domain.value_objects import EmailAddress

_MIN_PASSWORD_LENGTH = 8


class RegisterOrganizationUseCase:
    def __init__(
        self,
        repository: IdentityRepositoryPort,
        password_hasher: PasswordHasherPort,
        token_provider: TokenProviderPort,
    ) -> None:
        self._repository = repository
        self._password_hasher = password_hasher
        self._token_provider = token_provider

    async def execute(self, command: RegisterOrganizationCommand) -> AuthSessionResult:
        if not isinstance(command.password, str) or len(command.password) < _MIN_PASSWORD_LENGTH:
            raise WeakPasswordError(
                f"Password must be at least {_MIN_PASSWORD_LENGTH} characters"
            )
        email = EmailAddress(command.email)
        now = datetime.now(UTC)
        organization = Organization(
            id=uuid4(),
            legal_name=command.legal_name,
            tax_id_nit=command.tax_id_nit,
            is_active=True,
            created_at=now,
        )
        password_hash = self._password_hasher.hash_password(command.password)
        user = User(
            id=uuid4(),
            email=email,
            full_name=command.full_name,
            password_hash=password_hash,
            is_active=True,
            created_at=now,
        )
        membership = OrganizationMember(
            id=uuid4(),
            organization_id=organization.id,
            user_id=user.id,
            role=ActorRole.OWNER,
            created_at=now,
        )
        record = await self._repository.create_organization_with_owner(
            organization=organization,
            user=user,
            membership=membership,
        )
        tokens = self._token_provider.issue_token_pair(
            user_id=record.user.id,
            organization_id=record.organization.id,
            role=record.membership.role,
        )
        return AuthSessionResult(
            actor=TenantActor(
                user_id=record.user.id,
                organization_id=record.organization.id,
                role=record.membership.role,
            ),
            email=record.user.email.value,
            full_name=record.user.full_name,
            organization_legal_name=record.organization.legal_name,
            organization_tax_id_nit=record.organization.tax_id_nit,
            tokens=tokens,
        )
