from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from psycopg import Connection

from autotrade.db import close_pool, get_connection, open_pool
from autotrade.routes import (
    authority,
    catalog,
    catalog_ingestion,
    evidence,
    identity,
    inventory,
    participants,
    reference,
    vehicles,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    open_pool()
    try:
        yield
    finally:
        close_pool()


app = FastAPI(
    title="DOC01 Automotive Exchange API",
    version="0.1.0",
    description=(
        "Canonical automotive identity, evidence, authority and inventory foundation. "
        "A claim is not a verified fact; inventory is not ownership."
    ),
    lifespan=lifespan,
)

app.include_router(reference.router, prefix="/api/v1")
app.include_router(participants.router, prefix="/api/v1")
app.include_router(catalog.router, prefix="/api/v1")
app.include_router(catalog_ingestion.router, prefix="/api/v1")
app.include_router(vehicles.router, prefix="/api/v1")
app.include_router(authority.router, prefix="/api/v1")
app.include_router(evidence.router, prefix="/api/v1")
app.include_router(inventory.router, prefix="/api/v1")
app.include_router(identity.router, prefix="/api/v1")


@app.get("/health/live", tags=["health"])
def live() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/health/ready", tags=["health"])
def ready(connection: Annotated[Connection, Depends(get_connection)]) -> dict[str, str | int]:
    try:
        row = connection.execute(
            "SELECT count(*) AS applied FROM public.schema_migrations"
        ).fetchone()
        connection.execute("SELECT 1")
        return {"status": "ready", "migrations_applied": row["applied"]}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database is not ready.") from exc
