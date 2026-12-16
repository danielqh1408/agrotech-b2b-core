from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.modules.identity.domain.enums import ActorRole
from src.modules.identity.domain.exceptions import InvalidEmailError
from src.modules.identity.domain.value_objects import EmailAddress


def _strip_required(value: str, field_name: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_name} must not be empty")
    return stripped


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    legal_name: str = Field(min_length=1, max_length=200)
    tax_id_nit: str = Field(min_length=1, max_length=32)
    full_name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("legal_name")
    @classmethod
    def validate_legal_name(cls, value: str) -> str:
        return _strip_required(value, "legal_name")

    @field_validator("tax_id_nit")
    @classmethod
    def validate_tax_id_nit(cls, value: str) -> str:
        return _strip_required(value, "tax_id_nit")

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        return _strip_required(value, "full_name")

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        try:
            return EmailAddress(value).value
        except (InvalidEmailError, TypeError) as exc:
            raise ValueError(str(exc)) from exc


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return _strip_required(value, "email").lower()


class ActorResponse(BaseModel):
    user_id: UUID
    organization_id: UUID
    role: ActorRole
    email: str
    full_name: str
    organization_legal_name: str
    organization_tax_id_nit: str
    is_active: bool = True


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str
    expires_in_seconds: int
    actor: ActorResponse


class LogoutResponse(BaseModel):
    status: str
