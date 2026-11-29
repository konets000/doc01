from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg import Connection
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.types.range import Range

from autotrade.auth import Actor, require_role
from autotrade.db import get_connection
from autotrade.events import record_event
from autotrade.schemas import (
    BrandCreate,
    GenerationCreate,
    ManufacturerCreate,
    SpecificationCreate,
    VehicleConceptCreate,
)

router = APIRouter(prefix="/catalog", tags=["catalog"])


@router.post("/manufacturers", status_code=status.HTTP_201_CREATED)
def create_manufacturer(
    body: ManufacturerCreate,
    actor: Annotated[Actor, Depends(require_role("platform:catalog_admin"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    entity_id = uuid4()
    try:
        with connection.transaction():
            connection.execute(
                "INSERT INTO core.entity (entity_id, entity_type_code) VALUES (%s, 'manufacturer')",
                (entity_id,),
            )
            connection.execute(
                """
                INSERT INTO catalog.manufacturer (entity_id, legal_name, country_of_origin, website_url)
                VALUES (%s, %s, %s, %s)
                """,
                (
                    entity_id,
                    body.legal_name.strip(),
                    body.country_of_origin,
                    str(body.website_url) if body.website_url else None,
                ),
            )
            record_event(
                connection,
                event_type="catalog.manufacturer.created",
                aggregate_type="manufacturer",
                aggregate_id=entity_id,
                actor_id=actor.participant_id,
                payload={"legal_name": body.legal_name.strip()},
            )
    except UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="A manufacturer with this name already exists.") from exc
    return {"manufacturer_id": str(entity_id), "legal_name": body.legal_name.strip()}


@router.get("/manufacturers")
def list_manufacturers(
    connection: Annotated[Connection, Depends(get_connection)],
    limit: int = 50,
) -> list[dict]:
    limit = max(1, min(limit, 100))
    return connection.execute(
        """
        SELECT entity_id AS manufacturer_id, legal_name, country_of_origin, website_url
          FROM catalog.manufacturer
         ORDER BY lower(legal_name)
         LIMIT %s
        """,
        (limit,),
    ).fetchall()


@router.post("/brands", status_code=status.HTTP_201_CREATED)
def create_brand(
    body: BrandCreate,
    actor: Annotated[Actor, Depends(require_role("platform:catalog_admin"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    entity_id = uuid4()
    try:
        with connection.transaction():
            connection.execute(
                "INSERT INTO core.entity (entity_id, entity_type_code) VALUES (%s, 'brand')",
                (entity_id,),
            )
            connection.execute(
                "INSERT INTO catalog.brand (entity_id, brand_name) VALUES (%s, %s)",
                (entity_id, body.brand_name.strip()),
            )
            if body.manufacturer_id:
                connection.execute(
                    """
                    INSERT INTO catalog.brand_manufacturer_relationship
                        (brand_id, manufacturer_id, relationship_type, valid_during)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        entity_id,
                        body.manufacturer_id,
                        body.relationship_type,
                        Range(datetime.now(timezone.utc), None, "[)"),
                    ),
                )
            record_event(
                connection,
                event_type="catalog.brand.created",
                aggregate_type="brand",
                aggregate_id=entity_id,
                actor_id=actor.participant_id,
                payload={"brand_name": body.brand_name.strip()},
            )
    except UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="A brand with this name already exists.") from exc
    except ForeignKeyViolation as exc:
        raise HTTPException(status_code=404, detail="The manufacturer does not exist.") from exc
    return {"brand_id": str(entity_id), "brand_name": body.brand_name.strip()}


@router.post("/vehicle-concepts", status_code=status.HTTP_201_CREATED)
def create_vehicle_concept(
    body: VehicleConceptCreate,
    actor: Annotated[Actor, Depends(require_role("platform:catalog_admin"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    entity_id = uuid4()
    try:
        with connection.transaction():
            connection.execute(
                "INSERT INTO core.entity (entity_id, entity_type_code) VALUES (%s, 'vehicle_concept')",
                (entity_id,),
            )
            connection.execute(
                """
                INSERT INTO catalog.vehicle_concept
                    (entity_id, brand_id, concept_name, vehicle_category)
                VALUES (%s, %s, %s, %s)
                """,
                (entity_id, body.brand_id, body.concept_name.strip(), body.vehicle_category.strip()),
            )
            record_event(
                connection,
                event_type="catalog.vehicle_concept.created",
                aggregate_type="vehicle_concept",
                aggregate_id=entity_id,
                actor_id=actor.participant_id,
                payload={"name": body.concept_name.strip(), "brand_id": str(body.brand_id)},
            )
    except UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="This vehicle concept already exists for the brand.") from exc
    except ForeignKeyViolation as exc:
        raise HTTPException(status_code=404, detail="The brand does not exist.") from exc
    return {"vehicle_concept_id": str(entity_id), "concept_name": body.concept_name.strip()}


@router.get("/vehicle-concepts")
def list_vehicle_concepts(
    connection: Annotated[Connection, Depends(get_connection)],
    q: str | None = None,
    limit: int = 50,
) -> list[dict]:
    limit = max(1, min(limit, 100))
    return connection.execute(
        """
        SELECT vc.entity_id AS vehicle_concept_id, vc.concept_name, vc.vehicle_category,
               b.entity_id AS brand_id, b.brand_name
          FROM catalog.vehicle_concept vc
          JOIN catalog.brand b ON b.entity_id = vc.brand_id
         WHERE (%s IS NULL OR vc.concept_name ILIKE '%%' || %s || '%%')
         ORDER BY lower(b.brand_name), lower(vc.concept_name)
         LIMIT %s
        """,
        (q, q, limit),
    ).fetchall()


@router.post("/vehicle-concepts/{concept_id}/generations", status_code=status.HTTP_201_CREATED)
def create_generation(
    concept_id: UUID,
    body: GenerationCreate,
    actor: Annotated[Actor, Depends(require_role("platform:catalog_admin"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    entity_id = uuid4()
    try:
        with connection.transaction():
            connection.execute(
                "INSERT INTO core.entity (entity_id, entity_type_code) VALUES (%s, 'vehicle_generation')",
                (entity_id,),
            )
            connection.execute(
                """
                INSERT INTO catalog.vehicle_generation
                    (entity_id, vehicle_concept_id, generation_code, generation_name,
                     first_model_year, last_model_year)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    entity_id,
                    concept_id,
                    body.generation_code.strip(),
                    body.generation_name,
                    body.first_model_year,
                    body.last_model_year,
                ),
            )
            record_event(
                connection,
                event_type="catalog.vehicle_generation.created",
                aggregate_type="vehicle_generation",
                aggregate_id=entity_id,
                actor_id=actor.participant_id,
                payload={"concept_id": str(concept_id), "generation_code": body.generation_code},
            )
    except UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="This generation already exists.") from exc
    except ForeignKeyViolation as exc:
        raise HTTPException(status_code=404, detail="The vehicle concept does not exist.") from exc
    return {"generation_id": str(entity_id), "generation_code": body.generation_code}


@router.post("/generations/{generation_id}/specifications", status_code=status.HTTP_201_CREATED)
def create_specification(
    generation_id: UUID,
    body: SpecificationCreate,
    actor: Annotated[Actor, Depends(require_role("platform:catalog_admin"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    entity_id = uuid4()
    try:
        with connection.transaction():
            connection.execute(
                "INSERT INTO core.entity (entity_id, entity_type_code) VALUES (%s, 'vehicle_specification')",
                (entity_id,),
            )
            connection.execute(
                """
                INSERT INTO catalog.vehicle_specification
                    (entity_id, generation_id, jurisdiction_id, model_year, variant_code, display_name)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    entity_id,
                    generation_id,
                    body.jurisdiction_id,
                    body.model_year,
                    body.variant_code.strip(),
                    body.display_name.strip(),
                ),
            )
            record_event(
                connection,
                event_type="catalog.vehicle_specification.created",
                aggregate_type="vehicle_specification",
                aggregate_id=entity_id,
                actor_id=actor.participant_id,
                payload={"generation_id": str(generation_id), "model_year": body.model_year},
            )
    except UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="This specification already exists.") from exc
    except ForeignKeyViolation as exc:
        raise HTTPException(status_code=404, detail="The generation or jurisdiction does not exist.") from exc
    return {"specification_id": str(entity_id), "display_name": body.display_name.strip()}
