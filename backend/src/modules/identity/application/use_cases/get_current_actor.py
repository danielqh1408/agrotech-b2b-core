from src.modules.identity.application.dtos import CurrentActorProfile
from src.modules.identity.contracts.dtos import TenantActor
from src.modules.identity.domain.exceptions import InactiveAccountError
from src.modules.identity.domain.ports import IdentityRepositoryPort


class GetCurrentActorUseCase:
    def __init__(self, repository: IdentityRepositoryPort) -> None:
        self._repository = repository

    async def execute(self, actor: TenantActor) -> CurrentActorProfile:
        record = await self._repository.get_actor_by_user_and_org(
            user_id=actor.user_id,
            organization_id=actor.organization_id,
        )
        if record is None or not record.user.is_active or not record.organization.is_active:
            raise InactiveAccountError("User account or organization membership is inactive")

        return CurrentActorProfile(
            user_id=record.user.id,
            organization_id=record.organization.id,
            role=record.membership.role,
            email=record.user.email.value,
            full_name=record.user.full_name,
            organization_legal_name=record.organization.legal_name,
            organization_tax_id_nit=record.organization.tax_id_nit,
            is_active=record.user.is_active,
        )
