from src.modules.identity.application.dtos import AuthSessionResult
from src.modules.identity.contracts.dtos import TenantActor
from src.modules.identity.domain.enums import TokenType
from src.modules.identity.domain.exceptions import (
    InactiveAccountError,
    InvalidTokenError,
)
from src.modules.identity.domain.ports import (
    IdentityRepositoryPort,
    TokenProviderPort,
)


class RefreshSessionUseCase:
    def __init__(
        self,
        repository: IdentityRepositoryPort,
        token_provider: TokenProviderPort,
    ) -> None:
        self._repository = repository
        self._token_provider = token_provider

    async def execute(self, refresh_token: str) -> AuthSessionResult:
        if not isinstance(refresh_token, str) or not refresh_token.strip():
            raise InvalidTokenError("Missing refresh token")
        claims = self._token_provider.verify_token(
            refresh_token,
            expected_type=TokenType.REFRESH,
        )
        record = await self._repository.get_actor_by_user_and_org(
            user_id=claims.user_id,
            organization_id=claims.organization_id,
        )
        if record is None or not record.user.is_active or not record.organization.is_active:
            raise InactiveAccountError("User account or organization membership is inactive")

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
