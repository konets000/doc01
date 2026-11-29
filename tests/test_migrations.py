from __future__ import annotations

from collections.abc import Iterator
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from autotrade.config import get_settings
from autotrade.migrate import apply_migrations

PREVIOUS_SCHEMA_VERSION = "0020_merge_mandate_exclusivity.sql"
CURRENT_SCHEMA_VERSION = "0023_catalog_provider_ingestion_ledger.sql"


@pytest.fixture
def migration_database_url() -> Iterator[str]:
    """Create an isolated database so migration tests never touch the API test DB."""
    base_settings = conninfo_to_dict(get_settings().database_url)
    database_name = f"doc01_migration_test_{uuid4().hex}"

    admin_settings = {**base_settings, "dbname": "postgres"}
    test_settings = {**base_settings, "dbname": database_name}
    admin_conninfo = make_conninfo(**admin_settings)
    test_conninfo = make_conninfo(**test_settings)

    with psycopg.connect(admin_conninfo, autocommit=True) as connection:
        connection.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
        )

    try:
        yield test_conninfo
    finally:
        with psycopg.connect(admin_conninfo, autocommit=True) as connection:
            connection.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(database_name)
                )
            )


def test_upgrade_from_previous_schema_is_idempotent_and_preserves_checksums(
    migration_database_url: str,
) -> None:
    applied_previous = apply_migrations(
        migration_database_url,
        target_version=PREVIOUS_SCHEMA_VERSION,
    )
    assert applied_previous[-1] == PREVIOUS_SCHEMA_VERSION
    assert len(applied_previous) == 20

    with psycopg.connect(migration_database_url) as connection:
        previous_count = connection.execute(
            "SELECT count(*) FROM public.schema_migrations"
        ).fetchone()[0]
    assert previous_count == 20

    upgraded = apply_migrations(migration_database_url)
    assert upgraded == [
        "0021_stabilize_canonical_identity_mandate_locks.sql",
        "0022_one_nonclosed_inventory_position_per_authorization.sql",
        CURRENT_SCHEMA_VERSION,
    ]
    assert apply_migrations(migration_database_url) == []

    with psycopg.connect(migration_database_url) as connection:
        versions = connection.execute(
            "SELECT version FROM public.schema_migrations ORDER BY version"
        ).fetchall()
        redirect_function = connection.execute(
            """
            SELECT pg_get_functiondef(
                'identity.enforce_mandate_exclusivity_on_vehicle_redirect()'::regprocedure
            )
            """
        ).fetchone()[0]
        activation_function = connection.execute(
            """
            SELECT pg_get_functiondef(
                'ownership.enforce_canonical_vehicle_mandate_exclusivity()'::regprocedure
            )
            """
        ).fetchone()[0]
        position_index = connection.execute(
            """
            SELECT indexdef
              FROM pg_indexes
             WHERE schemaname = 'inventory'
               AND indexname = 'inventory_one_nonclosed_position_per_authorization_idx'
            """
        ).fetchone()[0]
        provider_table = connection.execute(
            "SELECT to_regclass('catalog.data_provider')"
        ).fetchone()[0]
        import_record_table = connection.execute(
            "SELECT to_regclass('catalog.provider_import_record')"
        ).fetchone()[0]

    assert len(versions) == 23
    assert versions[-1][0] == CURRENT_SCHEMA_VERSION
    assert provider_table == "catalog.data_provider"
    assert import_record_table == "catalog.provider_import_record"
    assert "pg_advisory_xact_lock(0, 20070)" in redirect_function
    assert "pg_advisory_xact_lock_shared(0, 20070)" in activation_function
    assert "CREATE UNIQUE INDEX" in position_index
    assert all(state in position_index for state in ("open", "suspended", "disputed"))

    with psycopg.connect(migration_database_url) as connection:
        connection.execute(
            """
            UPDATE public.schema_migrations
               SET checksum = %s
             WHERE version = '0001_core_foundation.sql'
            """,
            ("0" * 64,),
        )

    with pytest.raises(RuntimeError, match="Applied migration 0001_core_foundation.sql was modified"):
        apply_migrations(migration_database_url)


def test_unknown_migration_target_is_rejected_before_connecting() -> None:
    with pytest.raises(ValueError, match="Unknown migration target: 9999_missing.sql"):
        apply_migrations(
            "postgresql://invalid:invalid@127.0.0.1:1/invalid",
            target_version="9999_missing.sql",
        )
