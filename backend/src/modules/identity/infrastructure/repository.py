from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.identity.domain.entities import (
    ActorRecord,
    Organization,
    OrganizationMember,
    User,
)
from src.modules.identity.domain.exceptions import (
    DuplicateEmailError,
    DuplicateTaxIdError,
)
from src.modules.identity.domain.value_objects import EmailAddress
from src.modules.identity.infrastructure.models import (
    OrganizationMemberModel,
    OrganizationModel,
    UserModel,
)
from src.shared.database import get_session_factory


def _extract_constraint_name(exc: IntegrityError) -> str:
    orig = exc.orig
    for candidate in (orig, getattr(orig, "__cause__", None)):
        name = getattr(candidate, "constraint_name", None)
        if isinstance(name, str) and name:
            return name
    return str(orig) if orig is not None else str(exc)


def _map_actor_record(
    user_row: UserModel,
    member_row: OrganizationMemberModel,
    org_row: OrganizationModel,
) -> ActorRecord:
    return ActorRecord(
        user=User(
            id=user_row.id,
            email=EmailAddress(user_row.email),
            full_name=user_row.full_name,
            password_hash=user_row.password_hash,
            is_active=user_row.is_active,
            created_at=user_row.created_at,
        ),
        organization=Organization(
            id=org_row.id,
            legal_name=org_row.legal_name,
            tax_id_nit=org_row.tax_id_nit,
            is_active=org_row.is_active,
            created_at=org_row.created_at,
        ),
        membership=OrganizationMember(
            id=member_row.id,
            organization_id=member_row.organization_id,
            user_id=member_row.user_id,
            role=member_row.member_role,
            created_at=member_row.created_at,
        ),
    )


class SqlAlchemyIdentityRepository:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._session_factory = session_factory

    def _resolve_session_factory(self) -> async_sessionmaker[AsyncSession]:
        return self._session_factory or get_session_factory()

    async def create_organization_with_owner(
        self,
        organization: Organization,
        user: User,
        membership: OrganizationMember,
    ) -> ActorRecord:
        factory = self._resolve_session_factory()
        async with factory() as session:
            try:
                async with session.begin():
                    existing_user = await session.scalar(
                        select(UserModel.id).where(UserModel.email == user.email.value)
                    )
                    if existing_user is not None:
                        raise DuplicateEmailError("An account with this email already exists")

                    existing_org = await session.scalar(
                        select(OrganizationModel.id).where(
                            OrganizationModel.tax_id_nit == organization.tax_id_nit
                        )
                    )
                    if existing_org is not None:
                        raise DuplicateTaxIdError(
                            "An organization with this tax ID already exists"
                        )

                    org_model = OrganizationModel(
                        id=organization.id,
                        legal_name=organization.legal_name,
                        tax_id_nit=organization.tax_id_nit,
                        is_active=organization.is_active,
                        created_at=organization.created_at,
                    )
                    user_model = UserModel(
                        id=user.id,
                        email=user.email.value,
                        full_name=user.full_name,
                        password_hash=user.password_hash,
                        is_active=user.is_active,
                        created_at=user.created_at,
                    )
                    member_model = OrganizationMemberModel(
                        id=membership.id,
                        organization_id=membership.organization_id,
                        user_id=membership.user_id,
                        member_role=membership.role,
                        created_at=membership.created_at,
                    )
                    session.add(org_model)
                    session.add(user_model)
                    session.add(member_model)
                    await session.flush()
            except IntegrityError as exc:
                constraint = _extract_constraint_name(exc)
                if "uq_users_email" in constraint or "users_email" in constraint:
                    raise DuplicateEmailError("An account with this email already exists") from exc
                if (
                    "uq_organizations_tax_id_nit" in constraint
                    or "organizations_tax_id_nit" in constraint
                ):
                    raise DuplicateTaxIdError(
                        "An organization with this tax ID already exists"
                    ) from exc
                raise

        return ActorRecord(user=user, organization=organization, membership=membership)

    async def get_actor_by_email(self, email: EmailAddress) -> ActorRecord | None:
        factory = self._resolve_session_factory()
        async with factory() as session:
            stmt = (
                select(UserModel, OrganizationMemberModel, OrganizationModel)
                .join(
                    OrganizationMemberModel,
                    OrganizationMemberModel.user_id == UserModel.id,
                )
                .join(
                    OrganizationModel,
                    OrganizationModel.id == OrganizationMemberModel.organization_id,
                )
                .where(UserModel.email == email.value)
                .order_by(OrganizationMemberModel.created_at.asc())
                .limit(1)
            )
            row = (await session.execute(stmt)).first()
            if row is None:
                return None
            return _map_actor_record(row[0], row[1], row[2])

    async def get_actor_by_user_and_org(
        self,
        user_id: UUID,
        organization_id: UUID,
    ) -> ActorRecord | None:
        factory = self._resolve_session_factory()
        async with factory() as session:
            stmt = (
                select(UserModel, OrganizationMemberModel, OrganizationModel)
                .join(
                    OrganizationMemberModel,
                    OrganizationMemberModel.user_id == UserModel.id,
                )
                .join(
                    OrganizationModel,
                    OrganizationModel.id == OrganizationMemberModel.organization_id,
                )
                .where(
                    UserModel.id == user_id,
                    OrganizationMemberModel.organization_id == organization_id,
                )
                .limit(1)
            )
            row = (await session.execute(stmt)).first()
            if row is None:
                return None
            return _map_actor_record(row[0], row[1], row[2])
