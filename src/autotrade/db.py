from collections.abc import Generator

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from autotrade.config import get_settings

_pool: ConnectionPool | None = None


def open_pool() -> None:
    global _pool
    if _pool is not None:
        return
    settings = get_settings()
    _pool = ConnectionPool(
        conninfo=settings.database_url,
        min_size=1,
        max_size=12,
        kwargs={"row_factory": dict_row},
        open=False,
    )
    _pool.open(wait=True)


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def get_connection() -> Generator:
    if _pool is None:
        raise RuntimeError("Database pool has not been opened.")
    with _pool.connection() as connection:
        yield connection


def get_pool() -> ConnectionPool:
    if _pool is None:
        raise RuntimeError("Database pool has not been opened.")
    return _pool
