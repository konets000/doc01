from __future__ import annotations

import hashlib
import re
from pathlib import Path

import psycopg

from autotrade.config import get_settings

MIGRATION_PATTERN = re.compile(r"^\d{4}_[a-z0-9_]+\.sql$")
MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "database" / "migrations"


def apply_migrations(
    database_url: str | None = None,
    *,
    target_version: str | None = None,
) -> list[str]:
    """Apply migrations through target_version, or all migrations when omitted.

    target_version is an exact migration filename. It exists primarily to let
    upgrade tests construct a known prior schema without duplicating runner logic.
    """
    conninfo = database_url or get_settings().database_url
    migration_files = sorted(
        path for path in MIGRATIONS_DIR.iterdir() if MIGRATION_PATTERN.fullmatch(path.name)
    )
    if target_version is not None:
        target_index = next(
            (index for index, path in enumerate(migration_files) if path.name == target_version),
            None,
        )
        if target_index is None:
            raise ValueError(f"Unknown migration target: {target_version}")
        migration_files = migration_files[: target_index + 1]
    applied_now: list[str] = []

    with psycopg.connect(conninfo, autocommit=True) as connection:
        connection.execute("SELECT pg_advisory_lock(1262691121, 1)")
        try:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS public.schema_migrations (
                    version TEXT PRIMARY KEY,
                    checksum CHAR(64) NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
                )
                """
            )

            for migration in migration_files:
                sql = migration.read_text(encoding="utf-8")
                checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
                existing = connection.execute(
                    "SELECT checksum FROM public.schema_migrations WHERE version = %s",
                    (migration.name,),
                ).fetchone()

                if existing:
                    if existing[0].strip() != checksum:
                        raise RuntimeError(
                            f"Applied migration {migration.name} was modified. "
                            "Create a new migration instead."
                        )
                    continue

                with connection.transaction():
                    connection.execute(sql)
                    connection.execute(
                        """
                        INSERT INTO public.schema_migrations (version, checksum)
                        VALUES (%s, %s)
                        """,
                        (migration.name, checksum),
                    )
                applied_now.append(migration.name)
        finally:
            connection.execute("SELECT pg_advisory_unlock(1262691121, 1)")

    return applied_now


def main() -> None:
    applied = apply_migrations()
    if applied:
        print("Applied migrations:")
        for name in applied:
            print(f"  {name}")
    else:
        print("Database schema is up to date.")


if __name__ == "__main__":
    main()
