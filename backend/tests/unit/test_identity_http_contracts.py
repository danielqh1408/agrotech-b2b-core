from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import httpx
import jwt
from fastapi import APIRouter, Depends

from src.main import create_app
from src.modules.identity.contracts import (
    ActorRole,
    TenantActor,
    get_tenant_uow,
    require_roles,
)
from src.modules.identity.domain.entities import (
    ActorRecord,
    Organization,
    OrganizationMember,
    User,
)
from src.modules.identity.domain.enums import TokenType
from src.modules.identity.domain.exceptions import (
    DuplicateEmailError,
    DuplicateTaxIdError,
)
from src.modules.identity.domain.value_objects import EmailAddress
from src.modules.identity.infrastructure.container import build_identity_container
from src.shared.config import Settings
from src.shared.database import TenantUnitOfWork


class FakeIdentityRepository:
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


class RecordingSession:
    def __init__(self, executed_sql: list[str]) -> None:
        self._executed_sql = executed_sql
        self.committed = False
        self.rolled_back = False
        self.closed = False

    async def begin(self) -> None:
        return None

    async def execute(self, statement: Any) -> None:
        self._executed_sql.append(str(statement))

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True

    async def close(self) -> None:
        self.closed = True


def _build_test_settings(
    *,
    cookie_secure: bool = False,
    cookie_samesite: Literal["lax", "strict", "none"] = "lax",
) -> Settings:
    return Settings.model_validate(
        {
            "jwt_secret_key": "http-contract-test-secret-key-32-chars",
            "auth_cookie_secure": cookie_secure,
            "auth_cookie_samesite": cookie_samesite,
        }
    )


def _create_test_app(
    *,
    cookie_secure: bool = False,
    cookie_samesite: Literal["lax", "strict", "none"] = "lax",
) -> tuple[Any, FakeIdentityRepository, Settings, list[str]]:
    settings = _build_test_settings(
        cookie_secure=cookie_secure,
        cookie_samesite=cookie_samesite,
    )
    repo = FakeIdentityRepository()
    container = build_identity_container(settings, repository=repo)
    app = create_app(settings=settings, identity_container=container)

    executed_sql: list[str] = []

    def fake_session_factory() -> RecordingSession:
        return RecordingSession(executed_sql)

    app.state.session_factory = fake_session_factory

    probe_router = APIRouter(prefix="/api/v1/probe")

    @probe_router.get("/owner-only")
    async def owner_only(
        actor: Annotated[TenantActor, Depends(require_roles(ActorRole.OWNER))],
    ) -> dict[str, str]:
        return {"role": actor.role.value}

    @probe_router.get("/uow-check")
    async def uow_check(
        uow: Annotated[TenantUnitOfWork, Depends(get_tenant_uow)],
    ) -> dict[str, str]:
        async with uow:
            return {"organization_id": str(uow.organization_id)}

    app.include_router(probe_router)
    return app, repo, settings, executed_sql


async def test_register_login_refresh_logout_and_me_flow() -> None:
    app, repo, settings, _ = _create_test_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        register_resp = await client.post(
            "/api/v1/auth/register",
            json={
                "legal_name": "Hacienda La Palma SAS",
                "tax_id_nit": "900888777-1",
                "full_name": "Camila Vargas",
                "email": "  Camila.Vargas@Palma.CO ",
                "password": "StrongPassword123",
            },
        )
        assert register_resp.status_code == 201
        body = register_resp.json()
        assert body["token_type"] == "bearer"
        assert body["actor"]["role"] == "OWNER"
        assert body["actor"]["email"] == "camila.vargas@palma.co"
        assert settings.auth_refresh_cookie_name in register_resp.cookies
        set_cookie_header = register_resp.headers["set-cookie"].lower()
        assert "httponly" in set_cookie_header
        assert "samesite=lax" in set_cookie_header
        assert "path=/api/v1/auth" in set_cookie_header

        duplicate_email_resp = await client.post(
            "/api/v1/auth/register",
            json={
                "legal_name": "Otra Finca",
                "tax_id_nit": "900888777-2",
                "full_name": "Otra Persona",
                "email": "CAMILA.VARGAS@palma.co",
                "password": "StrongPassword123",
            },
        )
        assert duplicate_email_resp.status_code == 409

        duplicate_tax_resp = await client.post(
            "/api/v1/auth/register",
            json={
                "legal_name": "Otra Finca",
                "tax_id_nit": "900888777-1",
                "full_name": "Otra Persona",
                "email": "nueva@palma.co",
                "password": "StrongPassword123",
            },
        )
        assert duplicate_tax_resp.status_code == 409

        me_resp = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {body['access_token']}"},
        )
        assert me_resp.status_code == 200
        assert me_resp.json()["organization_id"] == body["actor"]["organization_id"]

        login_resp = await client.post(
            "/api/v1/auth/login",
            json={
                "email": "CAMILA.VARGAS@palma.co",
                "password": "StrongPassword123",
            },
        )
        assert login_resp.status_code == 200
        login_body = login_resp.json()

        user_id = UUID(login_body["actor"]["user_id"])
        org_id = UUID(login_body["actor"]["organization_id"])
        current = repo.records_by_user_org[(user_id, org_id)]
        repo.records_by_user_org[(user_id, org_id)] = replace(
            current,
            membership=replace(current.membership, role=ActorRole.MANAGER),
        )

        refresh_resp = await client.post("/api/v1/auth/refresh")
        assert refresh_resp.status_code == 200
        assert refresh_resp.json()["actor"]["role"] == "MANAGER"
        assert settings.auth_refresh_cookie_name in refresh_resp.cookies

        logout_resp = await client.post("/api/v1/auth/logout")
        assert logout_resp.status_code == 200
        assert logout_resp.json() == {"status": "ok"}
        assert "max-age=0" in logout_resp.headers["set-cookie"].lower()

        refresh_after_logout = await client.post("/api/v1/auth/refresh")
        assert refresh_after_logout.status_code == 401


async def test_validation_and_uniform_login_failures() -> None:
    app, repo, _, _ = _create_test_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        weak_pw_resp = await client.post(
            "/api/v1/auth/register",
            json={
                "legal_name": "Finca Demo",
                "tax_id_nit": "900111000-1",
                "full_name": "Juan",
                "email": "juan@demo.co",
                "password": "short",
            },
        )
        assert weak_pw_resp.status_code == 422

        empty_org_resp = await client.post(
            "/api/v1/auth/register",
            json={
                "legal_name": "   ",
                "tax_id_nit": "900111000-1",
                "full_name": "Juan",
                "email": "juan@demo.co",
                "password": "ValidPassword123",
            },
        )
        assert empty_org_resp.status_code == 422

        empty_user_resp = await client.post(
            "/api/v1/auth/register",
            json={
                "legal_name": "Finca Demo",
                "tax_id_nit": "900111000-1",
                "full_name": "   ",
                "email": "juan@demo.co",
                "password": "ValidPassword123",
            },
        )
        assert empty_user_resp.status_code == 422

        reg_resp = await client.post(
            "/api/v1/auth/register",
            json={
                "legal_name": "Finca Demo",
                "tax_id_nit": "900111000-1",
                "full_name": "Juan",
                "email": "juan@demo.co",
                "password": "ValidPassword123",
            },
        )
        assert reg_resp.status_code == 201

        wrong_pw_resp = await client.post(
            "/api/v1/auth/login",
            json={"email": "juan@demo.co", "password": "WrongPassword"},
        )
        unknown_email_resp = await client.post(
            "/api/v1/auth/login",
            json={"email": "missing@demo.co", "password": "ValidPassword123"},
        )

        record = repo.records_by_email["juan@demo.co"]
        inactive = replace(record, user=replace(record.user, is_active=False))
        repo.records_by_email["juan@demo.co"] = inactive
        repo.records_by_user_org[(record.user.id, record.organization.id)] = inactive

        inactive_resp = await client.post(
            "/api/v1/auth/login",
            json={"email": "juan@demo.co", "password": "ValidPassword123"},
        )

        assert wrong_pw_resp.status_code == 401
        assert unknown_email_resp.status_code == 401
        assert inactive_resp.status_code == 401
        assert (
            wrong_pw_resp.json()["detail"]
            == unknown_email_resp.json()["detail"]
            == inactive_resp.json()["detail"]
        )


async def test_token_type_confusion_jwt_errors_and_refresh_revocation() -> None:
    app, repo, settings, _ = _create_test_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        reg_resp = await client.post(
            "/api/v1/auth/register",
            json={
                "legal_name": "Hacienda Norte",
                "tax_id_nit": "900444555-6",
                "full_name": "Sofia Mendez",
                "email": "sofia@norte.co",
                "password": "ValidPassword123",
            },
        )
        assert reg_resp.status_code == 201
        access_token = reg_resp.json()["access_token"]
        refresh_cookie = reg_resp.cookies[settings.auth_refresh_cookie_name]

        refresh_in_bearer = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {refresh_cookie}"},
        )
        assert refresh_in_bearer.status_code == 401

        malformed_jwt = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer not-a-jwt"},
        )
        assert malformed_jwt.status_code == 401

        wrong_sig_token = jwt.encode(
            {
                "sub": str(uuid4()),
                "org_id": str(uuid4()),
                "role": ActorRole.OWNER.value,
                "token_type": TokenType.ACCESS.value,
                "iat": int(datetime.now(UTC).timestamp()),
                "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
                "jti": str(uuid4()),
            },
            "wrong-signing-key-with-at-least-32-characters",
            algorithm="HS256",
        )
        wrong_sig_resp = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {wrong_sig_token}"},
        )
        assert wrong_sig_resp.status_code == 401

        expired_token = jwt.encode(
            {
                "sub": str(uuid4()),
                "org_id": str(uuid4()),
                "role": ActorRole.OWNER.value,
                "token_type": TokenType.ACCESS.value,
                "iat": int((datetime.now(UTC) - timedelta(minutes=20)).timestamp()),
                "exp": int((datetime.now(UTC) - timedelta(minutes=1)).timestamp()),
                "jti": str(uuid4()),
            },
            settings.jwt_secret_key,
            algorithm="HS256",
        )
        expired_resp = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {expired_token}"},
        )
        assert expired_resp.status_code == 401

        client.cookies.set(settings.auth_refresh_cookie_name, access_token)
        access_at_refresh = await client.post("/api/v1/auth/refresh")
        assert access_at_refresh.status_code == 401

        client.cookies.set(settings.auth_refresh_cookie_name, refresh_cookie)
        record = repo.records_by_email["sofia@norte.co"]
        inactive = replace(record, user=replace(record.user, is_active=False))
        repo.records_by_user_org[(record.user.id, record.organization.id)] = inactive

        deactivated_refresh = await client.post("/api/v1/auth/refresh")
        assert deactivated_refresh.status_code == 401

        deactivated_me = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        assert deactivated_me.status_code == 401

        del repo.records_by_user_org[(record.user.id, record.organization.id)]
        removed_membership_refresh = await client.post("/api/v1/auth/refresh")
        assert removed_membership_refresh.status_code == 401


async def test_rbac_guard_and_tenant_uow_wiring() -> None:
    app, repo, _, executed_sql = _create_test_app()
    token_provider = app.state.identity_token_provider
    org_id = uuid4()
    spoofed_org_id = uuid4()

    owner_tokens = token_provider.issue_token_pair(uuid4(), org_id, ActorRole.OWNER)
    operator_tokens = token_provider.issue_token_pair(uuid4(), org_id, ActorRole.OPERATOR)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        unauth_resp = await client.get("/api/v1/probe/owner-only")
        assert unauth_resp.status_code == 401

        operator_resp = await client.get(
            "/api/v1/probe/owner-only",
            headers={"Authorization": f"Bearer {operator_tokens.access_token}"},
        )
        assert operator_resp.status_code == 403

        owner_resp = await client.get(
            "/api/v1/probe/owner-only",
            headers={"Authorization": f"Bearer {owner_tokens.access_token}"},
        )
        assert owner_resp.status_code == 200
        assert owner_resp.json() == {"role": "OWNER"}

        uow_resp = await client.get(
            f"/api/v1/probe/uow-check?organization_id={spoofed_org_id}",
            headers={
                "Authorization": f"Bearer {owner_tokens.access_token}",
                "X-Organization-Id": str(spoofed_org_id),
            },
        )
        assert uow_resp.status_code == 200
        assert uow_resp.json() == {"organization_id": str(org_id)}
        assert f"SET LOCAL app.current_organization_id = '{org_id}'" in executed_sql
        assert repo.records_by_email == {}


async def test_cross_site_cookie_attributes_over_https() -> None:
    app, _, settings, _ = _create_test_app(cookie_secure=True, cookie_samesite="none")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as client:
        reg_resp = await client.post(
            "/api/v1/auth/register",
            json={
                "legal_name": "Finca Caribe SAS",
                "tax_id_nit": "900999888-7",
                "full_name": "Mateo Silva",
                "email": "mateo@caribe.co",
                "password": "ValidPassword123",
            },
        )
        assert reg_resp.status_code == 201
        set_cookie_header = reg_resp.headers["set-cookie"].lower()
        assert "httponly" in set_cookie_header
        assert "secure" in set_cookie_header
        assert "samesite=none" in set_cookie_header
        assert settings.auth_refresh_cookie_name in reg_resp.cookies

        refresh_resp = await client.post("/api/v1/auth/refresh")
        assert refresh_resp.status_code == 200
