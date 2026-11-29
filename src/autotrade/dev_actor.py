from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import psycopg

from autotrade.config import get_settings


def create_dev_actor(name: str, roles: list[str]) -> tuple[str, str]:
    settings = get_settings()
    if settings.app_env == "production" or settings.auth_mode != "development":
        raise RuntimeError("Development actors can only be created in development auth mode.")

    participant_id = uuid4()
    subject = str(participant_id)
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
                VALUES (%s, 'organization', %s)
                """,
                (participant_id, name),
            )
            connection.execute(
                """
                INSERT INTO participants.identity_binding (participant_id, issuer, subject)
                VALUES (%s, %s, %s)
                """,
                (participant_id, settings.jwt_issuer, subject),
            )

    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "sub": subject,
            "aud": settings.jwt_audience,
            "iat": now,
            "exp": now + timedelta(hours=12),
            "roles": roles,
        },
        settings.dev_jwt_secret,
        algorithm="HS256",
    )
    return str(participant_id), token


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a local DOC01 development operator.")
    parser.add_argument("--name", default="Local operator")
    parser.add_argument("--role", action="append", default=[])
    args = parser.parse_args()

    participant_id, token = create_dev_actor(args.name, args.role)
    print(f"Participant: {participant_id}")
    print("Bearer token (store securely; it expires in 12 hours):")
    print(token)


if __name__ == "__main__":
    main()
