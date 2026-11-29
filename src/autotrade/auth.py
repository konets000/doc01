from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from psycopg import Connection

from autotrade.config import get_settings
from autotrade.db import get_connection

bearer_scheme = HTTPBearer(auto_error=False)
_jwks_client: PyJWKClient | None = None


@dataclass(frozen=True)
class Actor:
    participant_id: str
    issuer: str
    subject: str
    roles: frozenset[str]


def _decode_token(token: str) -> dict:
    global _jwks_client
    settings = get_settings()

    if settings.auth_mode == "development":
        return jwt.decode(
            token,
            settings.dev_jwt_secret,
            algorithms=["HS256"],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "iss", "sub", "aud"]},
        )

    if _jwks_client is None:
        assert settings.jwt_jwks_url is not None
        _jwks_client = PyJWKClient(settings.jwt_jwks_url, cache_jwk_set=True)
    signing_key = _jwks_client.get_signing_key_from_jwt(token)
    return jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256", "ES256"],
        audience=settings.jwt_audience,
        issuer=settings.jwt_issuer,
        options={"require": ["exp", "iat", "iss", "sub", "aud"]},
    )


def get_current_actor(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> Actor:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer authentication is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = _decode_token(credentials.credentials)
    except (jwt.PyJWTError, ValueError, RuntimeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The access token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    issuer = claims.get("iss")
    subject = claims.get("sub")
    if not isinstance(issuer, str) or not isinstance(subject, str):
        raise HTTPException(status_code=401, detail="The access token has no usable identity.")

    binding = connection.execute(
        """
        SELECT participant_id
          FROM participants.identity_binding
         WHERE issuer = %s AND subject = %s
        """,
        (issuer, subject),
    ).fetchone()
    if binding is None:
        raise HTTPException(status_code=403, detail="This identity is not linked to a participant.")

    raw_roles = claims.get("roles", [])
    roles = frozenset(value for value in raw_roles if isinstance(value, str)) if isinstance(
        raw_roles, list
    ) else frozenset()

    return Actor(
        participant_id=str(binding["participant_id"]),
        issuer=issuer,
        subject=subject,
        roles=roles,
    )


def require_role(role: str) -> Callable:
    def dependency(actor: Annotated[Actor, Depends(get_current_actor)]) -> Actor:
        if role not in actor.roles:
            raise HTTPException(status_code=403, detail=f"Role required: {role}")
        return actor

    return dependency
