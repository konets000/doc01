from datetime import datetime, timezone
import hashlib
import json
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg import Connection
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation
from psycopg.types.json import Jsonb
from psycopg.types.range import Range

from autotrade.auth import Actor, require_role
from autotrade.db import get_connection
from autotrade.events import record_event
from autotrade.schemas import (
    BrandCreate,
    CatalogProviderCreate,
    GenerationCreate,
    ManufacturerCreate,
    ProviderMappingVersionCreate,
    ProviderUsagePolicyCreate,
    ProviderUsagePolicyDecision,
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


@router.get("/brands")
def list_brands(
    connection: Annotated[Connection, Depends(get_connection)],
    limit: int = 50,
) -> list[dict]:
    limit = max(1, min(limit, 100))
    return connection.execute(
        """
        SELECT brand.entity_id AS brand_id,
               brand.brand_name,
               relationship.manufacturer_id,
               manufacturer.legal_name AS manufacturer_name,
               relationship.relationship_type
          FROM catalog.brand brand
          LEFT JOIN LATERAL (
              SELECT brand_manufacturer_relationship.manufacturer_id,
                     brand_manufacturer_relationship.relationship_type
                FROM catalog.brand_manufacturer_relationship
               WHERE brand_manufacturer_relationship.brand_id = brand.entity_id
                 AND brand_manufacturer_relationship.valid_during @> clock_timestamp()
               ORDER BY lower(brand_manufacturer_relationship.relationship_type)
               LIMIT 1
          ) relationship ON TRUE
          LEFT JOIN catalog.manufacturer manufacturer
            ON manufacturer.entity_id = relationship.manufacturer_id
         ORDER BY lower(brand.brand_name)
         LIMIT %s
        """,
        (limit,),
    ).fetchall()


@router.get("/vehicle-concepts/{concept_id}/aliases")
def list_vehicle_concept_aliases(
    concept_id: UUID,
    connection: Annotated[Connection, Depends(get_connection)],
    jurisdiction_id: UUID | None = None,
    language_tag: str | None = None,
    limit: int = 100,
) -> list[dict]:
    limit = max(1, min(limit, 200))
    return connection.execute(
        """
        SELECT alias_id, alias, jurisdiction_id, language_tag, source_note
          FROM catalog.vehicle_concept_alias
         WHERE vehicle_concept_id = %s
           AND (%s::UUID IS NULL OR jurisdiction_id IS NULL OR jurisdiction_id = %s)
           AND (%s::TEXT IS NULL OR language_tag IS NULL OR lower(language_tag) = lower(%s))
         ORDER BY jurisdiction_id NULLS FIRST, lower(alias)
         LIMIT %s
        """,
        (concept_id, jurisdiction_id, jurisdiction_id, language_tag, language_tag, limit),
    ).fetchall()


@router.get("/vehicle-concepts/{concept_id}/generations")
def list_generations(
    concept_id: UUID,
    connection: Annotated[Connection, Depends(get_connection)],
    limit: int = 100,
) -> list[dict]:
    limit = max(1, min(limit, 200))
    return connection.execute(
        """
        SELECT entity_id AS generation_id,
               generation_code,
               generation_name,
               first_model_year,
               last_model_year
          FROM catalog.vehicle_generation
         WHERE vehicle_concept_id = %s
         ORDER BY first_model_year NULLS FIRST, generation_code
         LIMIT %s
        """,
        (concept_id, limit),
    ).fetchall()


@router.get("/generations/{generation_id}/specifications")
def list_specifications(
    generation_id: UUID,
    connection: Annotated[Connection, Depends(get_connection)],
    jurisdiction_id: UUID | None = None,
    model_year: int | None = None,
    limit: int = 100,
) -> list[dict]:
    limit = max(1, min(limit, 200))
    return connection.execute(
        """
        SELECT entity_id AS specification_id,
               jurisdiction_id,
               model_year,
               variant_code,
               display_name,
               production_during::text AS production_during
          FROM catalog.vehicle_specification
         WHERE generation_id = %s
           AND (%s::UUID IS NULL OR jurisdiction_id = %s)
           AND (%s::INTEGER IS NULL OR model_year = %s)
         ORDER BY model_year, variant_code
         LIMIT %s
        """,
        (generation_id, jurisdiction_id, jurisdiction_id, model_year, model_year, limit),
    ).fetchall()


@router.get("/specifications/{specification_id}/powertrains")
def list_specification_powertrains(
    specification_id: UUID,
    connection: Annotated[Connection, Depends(get_connection)],
    limit: int = 100,
) -> list[dict]:
    limit = max(1, min(limit, 200))
    return connection.execute(
        """
        SELECT configuration.entity_id AS powertrain_configuration_id,
               configuration.primary_energy_source,
               configuration.hybrid_type,
               configuration.drivetrain_type,
               configuration.maximum_power_kw,
               mapping.applicability_during::text AS applicability_during,
               engine_family.family_code AS engine_family_code,
               engine_family.display_name AS engine_family_name,
               engine_variant.variant_code AS engine_variant_code,
               engine_variant.displacement_cc,
               engine_variant.cylinder_count,
               transmission_family.family_code AS transmission_family_code,
               transmission_family.display_name AS transmission_family_name,
               transmission_variant.variant_code AS transmission_variant_code,
               transmission_variant.transmission_type,
               transmission_variant.forward_gear_count
          FROM catalog.specification_powertrain mapping
          JOIN catalog.powertrain_configuration configuration
            ON configuration.entity_id = mapping.powertrain_configuration_id
          LEFT JOIN catalog.engine_variant engine_variant
            ON engine_variant.engine_variant_id = configuration.engine_variant_id
          LEFT JOIN catalog.engine_family engine_family
            ON engine_family.entity_id = engine_variant.engine_family_id
          LEFT JOIN catalog.transmission_variant transmission_variant
            ON transmission_variant.transmission_variant_id = configuration.transmission_variant_id
          LEFT JOIN catalog.transmission_family transmission_family
            ON transmission_family.entity_id = transmission_variant.transmission_family_id
         WHERE mapping.specification_id = %s
           AND (
               mapping.applicability_during IS NULL
               OR mapping.applicability_during @> clock_timestamp()
           )
         ORDER BY configuration.primary_energy_source,
                  engine_family.family_code NULLS FIRST,
                  transmission_family.family_code NULLS FIRST
         LIMIT %s
        """,
        (specification_id, limit),
    ).fetchall()


@router.get("/attributes")
def list_catalog_attributes(
    connection: Annotated[Connection, Depends(get_connection)],
    limit: int = 200,
) -> list[dict]:
    limit = max(1, min(limit, 500))
    return connection.execute(
        """
        SELECT definition.attribute_code,
               definition.display_name,
               definition.value_type,
               definition.unit_dimension,
               definition.unit_required,
               definition.description,
               ARRAY(
                   SELECT allowed.unit_code
                     FROM catalog.attribute_allowed_unit allowed
                    WHERE allowed.attribute_code = definition.attribute_code
                    ORDER BY allowed.unit_code
               ) AS allowed_units
          FROM catalog.attribute_definition definition
         ORDER BY definition.attribute_code
         LIMIT %s
        """,
        (limit,),
    ).fetchall()


@router.get("/specifications/{specification_id}/attributes")
def list_specification_attributes(
    specification_id: UUID,
    connection: Annotated[Connection, Depends(get_connection)],
    limit: int = 200,
) -> list[dict]:
    limit = max(1, min(limit, 500))
    return connection.execute(
        """
        SELECT value.attribute_code,
               definition.display_name,
               definition.value_type,
               definition.unit_dimension,
               value.value_json,
               value.unit_code,
               value.source_note
          FROM catalog.specification_attribute_value value
          JOIN catalog.attribute_definition definition
            ON definition.attribute_code = value.attribute_code
         WHERE value.specification_id = %s
         ORDER BY value.attribute_code
         LIMIT %s
        """,
        (specification_id, limit),
    ).fetchall()


@router.post("/providers", status_code=status.HTTP_201_CREATED)
def register_catalog_provider(
    body: CatalogProviderCreate,
    actor: Annotated[Actor, Depends(require_role("platform:catalog_admin"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    provider_id = uuid4()
    source_id = uuid4()
    try:
        with connection.transaction():
            connection.execute(
                "INSERT INTO core.entity (entity_id, entity_type_code) VALUES (%s, 'source')",
                (provider_id,),
            )
            connection.execute(
                """
                INSERT INTO evidence.source
                    (source_id, source_type, display_name, source_entity_id, source_url)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    source_id,
                    body.source_type,
                    body.display_name.strip(),
                    provider_id,
                    str(body.source_url) if body.source_url else None,
                ),
            )
            connection.execute(
                """
                INSERT INTO catalog.provider
                    (provider_id, source_id, provider_code, created_by)
                VALUES (%s, %s, %s, %s)
                """,
                (provider_id, source_id, body.provider_code, actor.participant_id),
            )
            record_event(
                connection,
                event_type="catalog.provider.registered",
                aggregate_type="catalog_provider",
                aggregate_id=provider_id,
                actor_id=actor.participant_id,
                payload={
                    "provider_code": body.provider_code,
                    "source_type": body.source_type,
                },
            )
    except UniqueViolation as exc:
        raise HTTPException(
            status_code=409,
            detail="A catalog provider with this code is already registered.",
        ) from exc
    return {
        "provider_id": str(provider_id),
        "source_id": str(source_id),
        "provider_code": body.provider_code,
        "provider_status": "registered",
    }


@router.get("/providers")
def list_catalog_providers(
    actor: Annotated[Actor, Depends(require_role("platform:catalog_admin"))],
    connection: Annotated[Connection, Depends(get_connection)],
    limit: int = 50,
) -> list[dict]:
    del actor
    limit = max(1, min(limit, 100))
    return connection.execute(
        """
        SELECT provider.provider_id,
               provider.provider_code,
               provider.provider_status,
               source.display_name,
               source.source_type,
               source.source_url,
               provider.created_at
          FROM catalog.provider provider
          JOIN evidence.source source ON source.source_id = provider.source_id
         ORDER BY provider.provider_code
         LIMIT %s
        """,
        (limit,),
    ).fetchall()


@router.post(
    "/providers/{provider_id}/usage-policies",
    status_code=status.HTTP_201_CREATED,
)
def create_provider_usage_policy(
    provider_id: UUID,
    body: ProviderUsagePolicyCreate,
    actor: Annotated[Actor, Depends(require_role("platform:catalog_admin"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    policy_version_id = uuid4()
    try:
        with connection.transaction():
            provider = connection.execute(
                """
                SELECT provider_id
                  FROM catalog.provider
                 WHERE provider_id = %s
                 FOR UPDATE
                """,
                (provider_id,),
            ).fetchone()
            if provider is None:
                raise HTTPException(status_code=404, detail="Catalog provider not found.")

            version = connection.execute(
                """
                SELECT COALESCE(max(policy_version), 0) + 1 AS next_version
                  FROM catalog.provider_usage_policy_version
                 WHERE provider_id = %s
                """,
                (provider_id,),
            ).fetchone()["next_version"]

            connection.execute(
                """
                INSERT INTO catalog.provider_usage_policy_version
                    (policy_version_id, provider_id, policy_version,
                     license_name, license_url, terms_url, terms_sha256,
                     collection_allowed, storage_allowed, normalization_allowed,
                     display_allowed, redistribution_allowed, attribution_required,
                     attribution_text, retention_days, effective_during, created_by)
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    tstzrange(%s, %s, '[)'), %s
                )
                """,
                (
                    policy_version_id,
                    provider_id,
                    version,
                    body.license_name.strip(),
                    str(body.license_url) if body.license_url else None,
                    str(body.terms_url),
                    body.terms_sha256,
                    body.collection_allowed,
                    body.storage_allowed,
                    body.normalization_allowed,
                    body.display_allowed,
                    body.redistribution_allowed,
                    body.attribution_required,
                    body.attribution_text.strip() if body.attribution_text else None,
                    body.retention_days,
                    body.effective_from,
                    body.effective_until,
                    actor.participant_id,
                ),
            )
            connection.executemany(
                """
                INSERT INTO catalog.provider_usage_policy_jurisdiction
                    (policy_version_id, jurisdiction_id)
                VALUES (%s, %s)
                """,
                [(policy_version_id, jurisdiction_id) for jurisdiction_id in body.jurisdiction_ids],
            )
            record_event(
                connection,
                event_type="catalog.provider_usage_policy.created",
                aggregate_type="catalog_provider",
                aggregate_id=provider_id,
                actor_id=actor.participant_id,
                payload={
                    "policy_version_id": str(policy_version_id),
                    "policy_version": version,
                    "terms_sha256": body.terms_sha256,
                    "jurisdiction_count": len(body.jurisdiction_ids),
                },
            )
    except ForeignKeyViolation as exc:
        raise HTTPException(
            status_code=404,
            detail="The provider or one of the policy jurisdictions does not exist.",
        ) from exc
    return {
        "policy_version_id": str(policy_version_id),
        "provider_id": str(provider_id),
        "policy_version": version,
        "review_status": "pending",
    }


@router.post(
    "/provider-usage-policies/{policy_version_id}/decisions",
    status_code=status.HTTP_201_CREATED,
)
def decide_provider_usage_policy(
    policy_version_id: UUID,
    body: ProviderUsagePolicyDecision,
    actor: Annotated[Actor, Depends(require_role("platform:catalog_admin"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    decision_id = uuid4()
    try:
        with connection.transaction():
            policy = connection.execute(
                """
                SELECT provider_id
                  FROM catalog.provider_usage_policy_version
                 WHERE policy_version_id = %s
                """,
                (policy_version_id,),
            ).fetchone()
            if policy is None:
                raise HTTPException(status_code=404, detail="Provider usage policy not found.")

            connection.execute(
                """
                INSERT INTO catalog.provider_usage_policy_decision
                    (policy_decision_id, policy_version_id, decision_code,
                     decided_by, rationale)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    decision_id,
                    policy_version_id,
                    body.decision,
                    actor.participant_id,
                    body.rationale.strip(),
                ),
            )
            record_event(
                connection,
                event_type=f"catalog.provider_usage_policy.{body.decision}",
                aggregate_type="catalog_provider",
                aggregate_id=policy["provider_id"],
                actor_id=actor.participant_id,
                payload={
                    "policy_version_id": str(policy_version_id),
                    "policy_decision_id": str(decision_id),
                    "decision": body.decision,
                },
            )
    except CheckViolation as exc:
        raise HTTPException(
            status_code=409,
            detail=(
                "The usage-policy decision violates the review rules. "
                "A different catalog administrator must decide; only a pending policy "
                "may be approved/rejected, and only an approved policy may be revoked."
            ),
        ) from exc
    return {
        "policy_decision_id": str(decision_id),
        "policy_version_id": str(policy_version_id),
        "decision": body.decision,
    }


@router.post(
    "/providers/{provider_id}/mapping-versions",
    status_code=status.HTTP_201_CREATED,
)
def create_provider_mapping_version(
    provider_id: UUID,
    body: ProviderMappingVersionCreate,
    actor: Annotated[Actor, Depends(require_role("platform:catalog_admin"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    mapping_version_id = uuid4()
    canonical_mapping = json.dumps(
        body.mapping_definition,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    mapping_sha256 = hashlib.sha256(canonical_mapping).hexdigest()
    try:
        with connection.transaction():
            provider = connection.execute(
                "SELECT provider_id FROM catalog.provider WHERE provider_id = %s",
                (provider_id,),
            ).fetchone()
            if provider is None:
                raise HTTPException(status_code=404, detail="Catalog provider not found.")

            connection.execute(
                """
                INSERT INTO catalog.provider_mapping_version
                    (mapping_version_id, provider_id, adapter_name, adapter_version,
                     provider_schema_version, mapping_version, mapping_definition,
                     mapping_sha256, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    mapping_version_id,
                    provider_id,
                    body.adapter_name.strip(),
                    body.adapter_version.strip(),
                    body.provider_schema_version,
                    body.mapping_version.strip(),
                    Jsonb(body.mapping_definition),
                    mapping_sha256,
                    actor.participant_id,
                ),
            )
            record_event(
                connection,
                event_type="catalog.provider_mapping_version.created",
                aggregate_type="catalog_provider",
                aggregate_id=provider_id,
                actor_id=actor.participant_id,
                payload={
                    "mapping_version_id": str(mapping_version_id),
                    "adapter_name": body.adapter_name,
                    "adapter_version": body.adapter_version,
                    "mapping_version": body.mapping_version,
                    "mapping_sha256": mapping_sha256,
                },
            )
    except UniqueViolation as exc:
        raise HTTPException(
            status_code=409,
            detail="This adapter and mapping version is already registered for the provider.",
        ) from exc
    return {
        "mapping_version_id": str(mapping_version_id),
        "provider_id": str(provider_id),
        "mapping_version": body.mapping_version,
        "mapping_sha256": mapping_sha256,
    }


@router.get("/providers/{provider_id}/governance")
def get_provider_governance(
    provider_id: UUID,
    actor: Annotated[Actor, Depends(require_role("platform:catalog_admin"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    del actor
    provider = connection.execute(
        """
        SELECT provider.provider_id,
               provider.provider_code,
               provider.provider_status,
               source.display_name,
               source.source_type,
               source.source_url,
               provider.created_at
          FROM catalog.provider provider
          JOIN evidence.source source ON source.source_id = provider.source_id
         WHERE provider.provider_id = %s
        """,
        (provider_id,),
    ).fetchone()
    if provider is None:
        raise HTTPException(status_code=404, detail="Catalog provider not found.")

    policies = connection.execute(
        """
        SELECT policy.policy_version_id,
               policy.policy_version,
               policy.license_name,
               policy.license_url,
               policy.terms_url,
               policy.terms_sha256,
               policy.collection_allowed,
               policy.storage_allowed,
               policy.normalization_allowed,
               policy.display_allowed,
               policy.redistribution_allowed,
               policy.attribution_required,
               policy.attribution_text,
               policy.retention_days,
               policy.effective_during::text AS effective_during,
               decision.decision_code AS latest_decision,
               decision.decided_by AS latest_decided_by,
               decision.decided_at AS latest_decided_at,
               ARRAY(
                   SELECT scope.jurisdiction_id
                     FROM catalog.provider_usage_policy_jurisdiction scope
                    WHERE scope.policy_version_id = policy.policy_version_id
                    ORDER BY scope.jurisdiction_id
               ) AS jurisdiction_ids
          FROM catalog.provider_usage_policy_version policy
          LEFT JOIN LATERAL (
              SELECT decision_code, decided_by, decided_at
                FROM catalog.provider_usage_policy_decision
               WHERE policy_version_id = policy.policy_version_id
               ORDER BY decided_at DESC, policy_decision_id DESC
               LIMIT 1
          ) decision ON TRUE
         WHERE policy.provider_id = %s
         ORDER BY policy.policy_version DESC
        """,
        (provider_id,),
    ).fetchall()

    mappings = connection.execute(
        """
        SELECT mapping_version_id,
               adapter_name,
               adapter_version,
               provider_schema_version,
               mapping_version,
               mapping_definition,
               mapping_sha256,
               created_by,
               created_at
          FROM catalog.provider_mapping_version
         WHERE provider_id = %s
         ORDER BY adapter_name, created_at DESC
        """,
        (provider_id,),
    ).fetchall()
    return {
        "provider": provider,
        "usage_policy_versions": policies,
        "mapping_versions": mappings,
        "ingestion_enabled": False,
    }
