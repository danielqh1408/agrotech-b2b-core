from src.modules.identity.application.dtos import (
    AuthenticateUserCommand,
    AuthSessionResult,
)
from src.modules.identity.contracts.dtos import TenantActor
from src.modules.identity.domain.exceptions import (
    InvalidCredentialsError,
    InvalidEmailError,
)
from src.modules.identity.domain.ports import (
    IdentityRepositoryPort,
    PasswordHasherPort,
    TokenProviderPort,
)
from src.modules.identity.domain.value_objects import EmailAddress


class AuthenticateUserUseCase:
    def __init__(
        self,
        repository: IdentityRepositoryPort,
        password_hasher: PasswordHasherPort,
        token_provider: TokenProviderPort,
    ) -> None:
        self._repository = repository
        self._password_hasher = password_hasher
        self._token_provider = token_provider

    async def execute(self, command: AuthenticateUserCommand) -> AuthSessionResult:
        try:
            email = EmailAddress(command.email)
        except (InvalidEmailError, TypeError) as exc:
            raise InvalidCredentialsError("Invalid email or password") from exc

        record = await self._repository.get_actor_by_email(email)
        if record is None:
            raise InvalidCredentialsError("Invalid email or password")

        if not self._password_hasher.verify_password(
            command.password,
            record.user.password_hash,
        ):
            raise InvalidCredentialsError("Invalid email or password")

        if not record.user.is_active or not record.organization.is_active:
            raise InvalidCredentialsError("Invalid email or password")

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
