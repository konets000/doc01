from typing import Annotated

from fastapi import APIRouter, Depends
from psycopg import Connection

from autotrade.db import get_connection

router = APIRouter(prefix="/reference", tags=["reference"])


@router.get("/jurisdictions")
def list_jurisdictions(
    connection: Annotated[Connection, Depends(get_connection)],
) -> list[dict]:
    return connection.execute(
        """
        SELECT jurisdiction_id, country_code, subdivision_code, name, jurisdiction_type
          FROM core.jurisdiction
         ORDER BY country_code, subdivision_code NULLS FIRST
        """
    ).fetchall()


@router.get("/currencies")
def list_currencies(
    connection: Annotated[Connection, Depends(get_connection)],
) -> list[dict]:
    return connection.execute(
        """
        SELECT currency_code, display_name, minor_unit_exponent
          FROM core.currency
         WHERE active
         ORDER BY currency_code
        """
    ).fetchall()
