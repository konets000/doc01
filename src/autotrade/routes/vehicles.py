from datetime import datetime, timezone
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg import Connection
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation
from psycopg.types.json import Jsonb
from psycopg.types.range import Range

from autotrade.auth import Actor, get_current_actor
from autotrade.db import get_connection
from autotrade.events import record_event
from autotrade.identity_resolution import normalize_identifier
from autotrade.policies.passport import resolve_vehicle_passport_access
from autotrade.schemas import ClaimCreate, IdentifierCreate, ResourceAccessRevoke, VehicleIntake

router = APIRouter(tags=["vehicles"])


def _vehicle_exists(connection: Connection, vehicle_id: UUID) -> UUID:
    row = connection.execute(
        """
        SELECT identity.resolve_canonical_vehicle_id(entity_id) AS canonical_vehicle_id
          FROM identity.vehicle_unit
         WHERE entity_id = %s
        """,
        (vehicle_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Physical vehicle not found.")
    return row["canonical_vehicle_id"]


@router.post("/vehicles", status_code=status.HTTP_201_CREATED)
def create_vehicle(
    body: VehicleIntake,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    vehicle_id = uuid4()
    now = datetime.now(timezone.utc)
    raw_payload: dict[str, Any] = dict(body.raw_payload)
    if body.specification_id:
        raw_payload["reported_specification_id"] = str(body.specification_id)

    try:
        with connection.transaction():
            connection.execute(
                "INSERT INTO core.entity (entity_id, entity_type_code) VALUES (%s, 'vehicle_unit')",
                (vehicle_id,),
            )
            connection.execute(
                """
                INSERT INTO identity.vehicle_unit (entity_id, identity_status, created_by)
                VALUES (%s, 'provisional', %s)
                """,
                (vehicle_id, actor.participant_id),
            )
            connection.execute(
                """
                INSERT INTO identity.vehicle_access_grant
                    (vehicle_id, participant_id, access_level, access_status,
                     valid_during, granted_by)
                VALUES (%s, %s, 'contributor', 'active', tstzrange(%s, NULL, '[)'), %s)
                """,
                (vehicle_id, actor.participant_id, now, actor.participant_id),
            )
            input_record = connection.execute(
                """
                INSERT INTO identity.input_record (submitted_by, input_channel, raw_payload)
                VALUES (%s, %s, %s)
                RETURNING input_record_id
                """,
                (actor.participant_id, body.input_channel, Jsonb(raw_payload)),
            ).fetchone()
            resolution_case = connection.execute(
                """
                INSERT INTO identity.resolution_case (input_record_id)
                VALUES (%s)
                RETURNING resolution_case_id
                """,
                (input_record["input_record_id"],),
            ).fetchone()

            connection.execute(
                """
                UPDATE identity.resolution_case
                   SET case_status = 'resolved_new', closed_at = %s
                 WHERE resolution_case_id = %s
                """,
                (now, resolution_case["resolution_case_id"]),
            )
            connection.execute(
                """
                INSERT INTO identity.decision
                    (resolution_case_id, outcome, selected_vehicle_id, decided_by,
                     rationale, decision_source, decision_metadata)
                VALUES (%s, 'created_new', %s, %s, %s, 'system', %s)
                """,
                (
                    resolution_case["resolution_case_id"],
                    vehicle_id,
                    actor.participant_id,
                    "The direct vehicle creation endpoint explicitly requested a new provisional identity; no duplicate match was performed.",
                    Jsonb({"resolution_method": "direct_create", "matching_version": 1}),
                ),
            )

            if body.specification_id:
                connection.execute(
                    """
                    INSERT INTO identity.vehicle_configuration_record
                        (vehicle_id, specification_id, assessment_status,
                         valid_during, recorded_during, created_by)
                    VALUES (%s, %s, 'reported', %s, %s, %s)
                    """,
                    (
                        vehicle_id,
                        body.specification_id,
                        Range(now, None, "[)"),
                        Range(now, None, "[)"),
                        actor.participant_id,
                    ),
                )

            record_event(
                connection,
                event_type="identity.vehicle_unit.intaken",
                aggregate_type="vehicle_unit",
                aggregate_id=vehicle_id,
                actor_id=actor.participant_id,
                payload={
                    "input_record_id": str(input_record["input_record_id"]),
                    "resolution_case_id": str(resolution_case["resolution_case_id"]),
                },
            )
    except ForeignKeyViolation as exc:
        raise HTTPException(status_code=404, detail="The supplied catalog specification does not exist.") from exc

    return {
        "vehicle_id": str(vehicle_id),
        "identity_status": "provisional",
        "input_record_id": str(input_record["input_record_id"]),
        "resolution_case_id": str(resolution_case["resolution_case_id"]),
    }


@router.post("/vehicles/{vehicle_id}/identifiers", status_code=status.HTTP_201_CREATED)
def assign_identifier(
    vehicle_id: UUID,
    body: IdentifierCreate,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    vehicle_id = _vehicle_exists(connection, vehicle_id)
    resolve_vehicle_passport_access(connection, actor, vehicle_id=vehicle_id)
    try:
        normalized_identifier = normalize_identifier(
            body.identifier_type,
            body.issuing_authority,
            body.jurisdiction_id,
            body.value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    original = normalized_identifier.original_value
    normalized = normalized_identifier.normalized_value
    issuing_authority = normalized_identifier.issuing_authority
    now = datetime.now(timezone.utc)

    lock_key = "|".join(
        (
            normalized_identifier.identifier_type,
            normalized_identifier.issuing_authority,
            str(normalized_identifier.jurisdiction_id or ""),
            normalized_identifier.normalized_value,
        )
    )
    try:
        with connection.transaction():
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (lock_key,),
            )
            existing = connection.execute(
                """
                SELECT identifier_id
                  FROM identity.vehicle_identifier
                 WHERE identifier_type = %s
                   AND lower(btrim(issuing_authority)) = %s
                   AND jurisdiction_id IS NOT DISTINCT FROM %s
                   AND normalized_value = %s
                 ORDER BY created_at, identifier_id
                 LIMIT 1
                """,
                (
                    body.identifier_type,
                    issuing_authority,
                    body.jurisdiction_id,
                    normalized,
                ),
            ).fetchone()
            if existing is not None:
                identifier_id = existing["identifier_id"]
            else:
                inserted = connection.execute(
                    """
                    INSERT INTO identity.vehicle_identifier
                        (identifier_type, issuing_authority, jurisdiction_id,
                         original_value, normalized_value)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (identifier_type, issuing_authority, jurisdiction_id, normalized_value)
                    DO NOTHING
                    RETURNING identifier_id
                    """,
                    (
                        body.identifier_type,
                        issuing_authority,
                        body.jurisdiction_id,
                        original,
                        normalized,
                    ),
                ).fetchone()
                if inserted is not None:
                    identifier_id = inserted["identifier_id"]
                else:
                    raced = connection.execute(
                        """
                        SELECT identifier_id
                          FROM identity.vehicle_identifier
                         WHERE identifier_type = %s
                           AND lower(btrim(issuing_authority)) = %s
                           AND jurisdiction_id IS NOT DISTINCT FROM %s
                           AND normalized_value = %s
                         ORDER BY created_at, identifier_id
                         LIMIT 1
                        """,
                        (
                            body.identifier_type,
                            issuing_authority,
                            body.jurisdiction_id,
                            normalized,
                        ),
                    ).fetchone()
                    if raced is None:
                        raise RuntimeError("Identifier insert did not return or find a canonical identifier.")
                    identifier_id = raced["identifier_id"]

            assignment = connection.execute(
                """
                INSERT INTO identity.vehicle_identifier_assignment
                    (identifier_id, vehicle_id, verification_status, valid_during,
                     recorded_during, assigned_by)
                VALUES (%s, %s, 'unverified', %s, %s, %s)
                RETURNING assignment_id
                """,
                (
                    identifier_id,
                    vehicle_id,
                    Range(body.valid_from, body.valid_until, "[)"),
                    Range(now, None, "[)"),
                    actor.participant_id,
                ),
            ).fetchone()

            record_event(
                connection,
                event_type="identity.vehicle_identifier.assigned",
                aggregate_type="vehicle_unit",
                aggregate_id=vehicle_id,
                actor_id=actor.participant_id,
                payload={
                    "assignment_id": str(assignment["assignment_id"]),
                    "identifier_type": body.identifier_type,
                    "verification_status": "unverified",
                },
            )
    except ForeignKeyViolation as exc:
        raise HTTPException(status_code=404, detail="The jurisdiction does not exist.") from exc
    except UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="This identifier assignment already exists.") from exc

    return {
        "assignment_id": str(assignment["assignment_id"]),
        "identifier_id": str(identifier_id),
        "verification_status": "unverified",
    }


@router.post("/vehicles/{vehicle_id}/claims", status_code=status.HTTP_201_CREATED)
def create_vehicle_claim(
    vehicle_id: UUID,
    body: ClaimCreate,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    vehicle_id = _vehicle_exists(connection, vehicle_id)
    resolve_vehicle_passport_access(connection, actor, vehicle_id=vehicle_id)
    now = datetime.now(timezone.utc)

    with connection.transaction():
        participant = connection.execute(
            "SELECT display_name FROM participants.participant WHERE entity_id = %s",
            (actor.participant_id,),
        ).fetchone()
        source = connection.execute(
            """
            INSERT INTO evidence.source (source_type, display_name, source_entity_id)
            VALUES ('participant_statement', %s, %s)
            RETURNING source_id
            """,
            (body.source_display_name, actor.participant_id),
        ).fetchone()

        try:
            assertion = connection.execute(
                """
                INSERT INTO evidence.assertion
                    (subject_entity_id, predicate_code, value_json, unit_code, source_id,
                     epistemic_status, valid_during, recorded_during, created_by)
                VALUES (%s, %s, %s, %s, %s, 'claimed', %s, %s, %s)
                RETURNING assertion_id
                """,
                (
                    vehicle_id,
                    body.predicate_code,
                    Jsonb(body.value),
                    body.unit_code,
                    source["source_id"],
                    Range(body.valid_from, body.valid_until, "[)"),
                    Range(now, None, "[)"),
                    actor.participant_id,
                ),
            ).fetchone()
        except ForeignKeyViolation as exc:
            raise HTTPException(status_code=404, detail="The requested predicate or unit does not exist.") from exc
        except CheckViolation as exc:
            raise HTTPException(status_code=422, detail="The claim value or unit violates its predicate contract.") from exc

        record_event(
            connection,
            event_type="evidence.assertion.submitted",
            aggregate_type="vehicle_unit",
            aggregate_id=vehicle_id,
            actor_id=actor.participant_id,
            payload={
                "assertion_id": str(assertion["assertion_id"]),
                "predicate_code": body.predicate_code,
                "source_name": body.source_display_name,
            },
        )

    return {
        "assertion_id": str(assertion["assertion_id"]),
        "predicate_code": body.predicate_code,
        "value": body.value,
        "epistemic_status": "claimed",
        "submitted_by": participant["display_name"],
    }


@router.get("/vehicles/{vehicle_id}/passport")
def get_vehicle_passport(
    vehicle_id: UUID,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    vehicle_id = _vehicle_exists(connection, vehicle_id)
    vehicle = connection.execute(
        """
        SELECT entity_id AS vehicle_id, identity_status, created_at
          FROM identity.vehicle_unit
         WHERE entity_id = %s
        """,
        (vehicle_id,),
    ).fetchone()

    access = resolve_vehicle_passport_access(
        connection,
        actor,
        vehicle_id=vehicle_id,
    )

    # Only current identifier assignments are presented. Values remain masked
    # even for trusted operators; registry plates are omitted from non-platform views.
    identifiers = connection.execute(
        """
        SELECT assignment.assignment_id,
               identifier.identifier_type,
               identifier.issuing_authority,
               identifier.jurisdiction_id,
               CASE WHEN length(identifier.original_value) > 4
                    THEN repeat('•', length(identifier.original_value) - 4) || right(identifier.original_value, 4)
                    ELSE '••••' END AS masked_value,
               assignment.verification_status,
               assignment.valid_during::text AS valid_during,
               assignment.recorded_during::text AS recorded_during
          FROM identity.vehicle_identifier_assignment assignment
          JOIN identity.vehicle_identifier identifier USING (identifier_id)
         WHERE assignment.vehicle_id = ANY(identity.vehicle_alias_ids(%s))
           AND assignment.valid_during @> clock_timestamp()
           AND assignment.recorded_during @> clock_timestamp()
           AND (%s OR assignment.assigned_by = %s)
           AND (%s OR identifier.identifier_type <> 'registration_plate')
         ORDER BY assignment.created_at DESC
        """,
        (
            vehicle_id,
            access.can_view_all_assertions,
            actor.participant_id,
            access.level == "platform",
        ),
    ).fetchall()

    safe_assertion_predicates = [
        "vehicle.mileage",
        "vehicle.exterior_color",
        "vehicle.accident_history",
        "vehicle.owner_count",
    ]
    assertions = connection.execute(
        """
        SELECT assertion.assertion_id,
               assertion.predicate_code,
               CASE
                   WHEN %s OR assertion.predicate_code = ANY(%s::TEXT[])
                   THEN assertion.value_json
                   ELSE NULL
               END AS value_json,
               assertion.unit_code,
               assertion.epistemic_status,
               assertion.valid_during::text AS valid_during,
               assertion.recorded_during::text AS recorded_during,
               assertion.created_at,
               CASE WHEN %s THEN source.display_name ELSE NULL END AS source_name,
               source.source_type
          FROM evidence.assertion assertion
          JOIN evidence.source source USING (source_id)
         WHERE assertion.subject_entity_id = ANY(identity.vehicle_alias_ids(%s))
           AND assertion.recorded_during @> clock_timestamp()
           AND (%s OR assertion.valid_during @> clock_timestamp())
           AND (%s OR assertion.created_by = %s)
         ORDER BY assertion.created_at DESC
        """,
        (
            access.level == "platform",
            safe_assertion_predicates,
            access.can_view_source_names,
            vehicle_id,
            access.level == "platform",
            access.can_view_all_assertions,
            actor.participant_id,
        ),
    ).fetchall()

    configurations = connection.execute(
        """
        SELECT record.configuration_record_id,
               record.assessment_status,
               record.valid_during::text AS valid_during,
               specification.entity_id AS specification_id,
               specification.display_name,
               specification.model_year,
               jurisdiction.country_code,
               jurisdiction.name AS market
          FROM identity.vehicle_configuration_record record
          JOIN catalog.vehicle_specification specification
            ON specification.entity_id = record.specification_id
          JOIN core.jurisdiction jurisdiction
            ON jurisdiction.jurisdiction_id = specification.jurisdiction_id
         WHERE record.vehicle_id = ANY(identity.vehicle_alias_ids(%s))
           AND record.valid_during @> clock_timestamp()
           AND record.recorded_during @> clock_timestamp()
           AND (%s OR record.created_by = %s)
         ORDER BY record.created_at DESC
        """,
        (vehicle_id, access.can_view_all_assertions, actor.participant_id),
    ).fetchall()

    ownership = []
    if access.can_view_ownership:
        ownership = connection.execute(
            """
            SELECT interest.ownership_interest_id,
                   interest.interest_type,
                   interest.share_percentage,
                   interest.epistemic_status,
                   participant.display_name AS participant_name,
                   interest.valid_during::text AS valid_during
              FROM ownership.ownership_interest interest
              JOIN participants.participant participant
                ON participant.entity_id = interest.participant_id
             WHERE interest.vehicle_id = ANY(identity.vehicle_alias_ids(%s))
               AND interest.valid_during @> clock_timestamp()
               AND interest.recorded_during @> clock_timestamp()
               AND (%s OR interest.participant_id = %s)
             ORDER BY interest.created_at DESC
            """,
            (
                vehicle_id,
                access.can_view_all_ownership,
                access.participant_scope_id,
            ),
        ).fetchall()

    record_event(
        connection,
        event_type="vehicle.passport.accessed",
        aggregate_type="vehicle_unit",
        aggregate_id=vehicle_id,
        actor_id=UUID(actor.participant_id),
        payload={
            "access_level": access.level,
            "ownership_details_returned": access.can_view_ownership,
            "full_history_returned": access.level == "platform",
        },
    )

    return {
        "vehicle": {
            "vehicle_id": str(vehicle["vehicle_id"]),
            "identity_status": vehicle["identity_status"],
            "created_at": vehicle["created_at"],
        },
        "access": {
            "level": access.level,
            "ownership_details": access.can_view_ownership,
            "identifiers_masked": True,
        },
        "identifiers": identifiers,
        "assertions": assertions,
        "configuration_assessments": configurations,
        "ownership_interests": ownership,
        "interpretation": {
            "identity_status": "Identity confidence is separate from evidence confidence.",
            "claims": "Each assertion is a source-attributed claim, not automatically an established fact.",
            "sensitive_values": "Only allowlisted non-sensitive predicate values are returned outside platform review.",
            "configuration": "A catalog association is not proof that the physical vehicle matches it.",
            "access": "Access is evaluated from current, time-bounded relationships; historical rows do not grant current permission.",
        },
    }



@router.post("/vehicles/{vehicle_id}/access-grants/{access_grant_id}/revoke")
def revoke_vehicle_access_grant(
    vehicle_id: UUID,
    access_grant_id: UUID,
    body: ResourceAccessRevoke,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    now = datetime.now(timezone.utc)

    with connection.transaction():
        grant = connection.execute(
            """
            SELECT access_grant_id, participant_id, access_status
              FROM identity.vehicle_access_grant
             WHERE access_grant_id = %s
               AND vehicle_id = %s
             FOR UPDATE
            """,
            (access_grant_id, vehicle_id),
        ).fetchone()
        if grant is None:
            raise HTTPException(status_code=404, detail="Vehicle access grant not found.")
        if grant["access_status"] != "active":
            raise HTTPException(status_code=409, detail="Only active access grants can be revoked.")

        is_grantee = str(grant["participant_id"]) == actor.participant_id
        is_platform_manager = "platform:manage_participants" in actor.roles
        if not (is_grantee or is_platform_manager):
            raise HTTPException(
                status_code=403,
                detail="Only the access-grant holder or a platform participant manager can revoke this grant.",
            )

        connection.execute(
            """
            UPDATE identity.vehicle_access_grant
               SET access_status = 'revoked',
                   revoked_at = %s,
                   revoked_by = %s,
                   revocation_reason = %s
             WHERE access_grant_id = %s
            """,
            (now, actor.participant_id, body.reason, access_grant_id),
        )

    return {
        "access_grant_id": str(access_grant_id),
        "vehicle_id": str(vehicle_id),
        "access_status": "revoked",
        "revoked_at": now.isoformat(),
    }
