import json
from functools import lru_cache
from typing import Annotated, Any, Literal, Self

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "agrotech-b2b-core"
    app_env: str = "development"
    pooled_db_url: str = (
        "postgresql+asyncpg://app_runtime:CHANGE_ME@localhost:5432/agrotech"
    )
    direct_db_url: str = (
        "postgresql+asyncpg://neondb_owner:CHANGE_ME@localhost:5432/agrotech"
    )
    cors_allowed_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    jwt_secret_key: str = "CHANGE_ME_LOCAL_DEV_JWT_SECRET_KEY_32_CHARS_MIN"
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 7
    auth_refresh_cookie_name: str = "agrotech_refresh_token"
    auth_cookie_secure: bool = False
    auth_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    auth_cookie_path: str = "/api/v1/auth"

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def parse_cors_allowed_origins(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, list):
            return [str(origin).strip() for origin in value if str(origin).strip()]
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                parsed = json.loads(raw)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ALLOWED_ORIGINS JSON value must be a list")
                return [str(origin).strip() for origin in parsed if str(origin).strip()]
            return [origin.strip() for origin in raw.split(",") if origin.strip()]
        raise ValueError("CORS_ALLOWED_ORIGINS must be a list or string")

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret_key(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters")
        return stripped

    @field_validator("jwt_access_token_expire_minutes", "jwt_refresh_token_expire_days")
    @classmethod
    def validate_positive_lifetime(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("JWT expiration settings must be positive integers")
        return value

    @field_validator("auth_refresh_cookie_name", "auth_cookie_path")
    @classmethod
    def validate_non_empty_cookie_setting(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Cookie configuration string cannot be empty")
        return stripped

    @field_validator("auth_cookie_samesite", mode="before")
    @classmethod
    def normalize_cookie_samesite(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @model_validator(mode="after")
    def validate_security_invariants(self) -> Self:
        if "*" in self.cors_allowed_origins:
            raise ValueError("CORS_ALLOWED_ORIGINS cannot contain wildcard '*'")
        if self.auth_cookie_samesite == "none" and not self.auth_cookie_secure:
            raise ValueError("AUTH_COOKIE_SECURE must be True when AUTH_COOKIE_SAMESITE is 'none'")
        if (
            self.app_env.strip().lower() == "production"
            and self.jwt_secret_key.startswith("CHANGE_ME")
        ):
            raise ValueError("JWT_SECRET_KEY must not use a placeholder value in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
