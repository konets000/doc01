from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

import jwt
import psycopg

from autotrade.config import get_settings

DEV_PLATFORM_ROLES = {
    "platform:verify",
    "platform:manage_participants",
    "platform:catalog_admin",
    "platform:moderate",
}


def create_dev_actor(
    name: str,
    roles: list[str] | None = None,
    participant_kind: Literal["person", "organization"] = "person",
) -> tuple[str, str]:
    settings = get_settings()
    if settings.app_env == "production" or settings.auth_mode != "development":
        raise RuntimeError("Development actors can only be created in development auth mode.")

    requested_roles = set(roles or [])
    unsupported_roles = requested_roles - DEV_PLATFORM_ROLES
    if unsupported_roles:
        raise ValueError(f"Unsupported development platform roles: {', '.join(sorted(unsupported_roles))}")
    if requested_roles and participant_kind != "person":
        raise ValueError("Platform roles can only be granted to person development actors.")

    participant_id = uuid4()
    subject = str(participant_id)
    now = datetime.now(timezone.utc)

    with psycopg.connect(settings.database_url) as connection:
        with connection.transaction():
            connection.execute(
                """
                INSERT INTO core.entity (entity_id, entity_type_code)
                VALUES (%s, 'participant')
                """,
                (participant_id,),
            )
            connection.execute(
                """
                INSERT INTO participants.participant (entity_id, participant_kind, display_name)
                VALUES (%s, %s, %s)
                """,
                (participant_id, participant_kind, name),
            )
            connection.execute(
                """
                INSERT INTO participants.identity_binding (participant_id, issuer, subject)
                VALUES (%s, %s, %s)
                """,
                (participant_id, settings.jwt_issuer, subject),
            )
            for role_code in sorted(requested_roles):
                connection.execute(
                    """
                    INSERT INTO participants.role_grant
                        (participant_id, role_code, scope_type, scope_id,
                         valid_during, granted_by)
                    VALUES (%s, %s, 'platform', NULL, tstzrange(%s, NULL, '[)'), %s)
                    """,
                    (participant_id, role_code, now, participant_id),
                )

    token = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "sub": subject,
            "aud": settings.jwt_audience,
            "iat": now,
            "exp": now + timedelta(hours=12),
        },
        settings.dev_jwt_secret,
        algorithm="HS256",
    )
    return str(participant_id), token


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a local DOC01 development operator.")
    parser.add_argument("--name", default="Local operator")
    parser.add_argument("--role", action="append", default=[])
    parser.add_argument("--kind", choices=["person", "organization"], default="person")
    args = parser.parse_args()

    participant_id, token = create_dev_actor(args.name, args.role, args.kind)
    print(f"Participant: {participant_id}")
    print("Bearer token (store securely; it expires in 12 hours):")
    print(token)


if __name__ == "__main__":
    main()
