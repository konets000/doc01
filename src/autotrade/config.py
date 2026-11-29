from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_env: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql://doc01:doc01-local@localhost:5432/doc01"
    auth_mode: Literal["development", "oidc"] = "development"
    jwt_issuer: str = "doc01.local"
    jwt_audience: str = "doc01-api"
    dev_jwt_secret: str = "doc01-local-development-secret-change-before-production"
    jwt_jwks_url: str | None = None
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    @model_validator(mode="after")
    def validate_auth_configuration(self) -> "Settings":
        if self.app_env == "production" and self.auth_mode != "oidc":
            raise ValueError("Production requires AUTH_MODE=oidc.")
        if self.auth_mode == "development" and len(self.dev_jwt_secret) < 32:
            raise ValueError("DEV_JWT_SECRET must contain at least 32 characters.")
        if self.auth_mode == "oidc" and not self.jwt_jwks_url:
            raise ValueError("JWT_JWKS_URL is required when AUTH_MODE=oidc.")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
