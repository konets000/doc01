from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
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
    evidence_storage_root: str = "./var/evidence"
    evidence_max_upload_bytes: int = Field(default=25 * 1024 * 1024, ge=1024, le=250 * 1024 * 1024)
    evidence_scan_mode: Literal["disabled", "clamav"] = "disabled"
    clamav_host: str = "127.0.0.1"
    clamav_port: int = Field(default=3310, ge=1, le=65535)
    clamav_timeout_seconds: float = Field(default=30.0, gt=0, le=300)

    @model_validator(mode="after")
    def validate_auth_configuration(self) -> "Settings":
        if self.app_env == "production" and self.auth_mode != "oidc":
            raise ValueError("Production requires AUTH_MODE=oidc.")
        if self.auth_mode == "development" and len(self.dev_jwt_secret) < 32:
            raise ValueError("DEV_JWT_SECRET must contain at least 32 characters.")
        if self.auth_mode == "oidc" and not self.jwt_jwks_url:
            raise ValueError("JWT_JWKS_URL is required when AUTH_MODE=oidc.")
        if self.app_env == "production" and self.evidence_scan_mode != "clamav":
            raise ValueError("Production requires EVIDENCE_SCAN_MODE=clamav.")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
