from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from psycopg import Connection
from psycopg.errors import ExclusionViolation

from autotrade.auth import Actor, get_current_actor, require_role
from autotrade.db import get_connection
from autotrade.events import record_event
from autotrade.identity_resolution import (
    create_vehicle_resolution_case,
    normalize_identifier,
    decide_vehicle_resolution_case,
    get_canonical_vehicle_identity,
    merge_vehicle_identities,
)
from autotrade.schemas import (
    IdentifierVerification,
    IdentityResolutionDecisionCreate,
    VehicleIdentityMergeCreate,
    VehicleResolutionIntake,
)

router = APIRouter(tags=["vehicle-identity-resolution"])


@router.post("/vehicle-intakes", status_code=status.HTTP_201_CREATED)
def submit_vehicle_intake(
    body: VehicleResolutionIntake,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    return create_vehicle_resolution_case(connection, actor, body)


@router.get("/vehicle-resolution-cases")
def list_vehicle_resolution_cases(
    actor: Annotated[Actor, Depends(require_role("platform:verify"))],
    connection: Annotated[Connection, Depends(get_connection)],
    case_status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    allowed_statuses = {
        "open",
        "review_required",
        "resolved_match",
        "resolved_new",
        "conflict",
        "closed",
    }
    if case_status is not None and case_status not in allowed_statuses:
        raise HTTPException(status_code=422, detail="Unsupported resolution case status.")

    rows = connection.execute(
        """
        SELECT resolution_case.resolution_case_id,
               resolution_case.case_status,
               resolution_case.created_at,
               input_record.input_record_id,
               input_record.input_channel,
               input_record.submitted_by,
               participant.display_name AS submitter_name,
               (SELECT count(*)
                  FROM identity.candidate candidate
                 WHERE candidate.resolution_case_id = resolution_case.resolution_case_id
               ) AS candidate_count,
               (SELECT count(*)
                  FROM identity.input_identifier identifier
                 WHERE identifier.input_record_id = input_record.input_record_id
               ) AS identifier_count
          FROM identity.resolution_case
          JOIN identity.input_record USING (input_record_id)
          LEFT JOIN participants.participant participant
            ON participant.entity_id = input_record.submitted_by
         WHERE (%s IS NULL OR resolution_case.case_status = %s)
         ORDER BY
               CASE resolution_case.case_status
                   WHEN 'conflict' THEN 0
                   WHEN 'review_required' THEN 1
                   WHEN 'open' THEN 2
                   ELSE 3
               END,
               resolution_case.created_at
         LIMIT %s OFFSET %s
        """,
        (case_status, case_status, limit, offset),
    ).fetchall()
    return [dict(row) for row in rows]


@router.get("/vehicle-resolution-cases/{resolution_case_id}")
def get_vehicle_resolution_case(
    resolution_case_id: UUID,
    actor: Annotated[Actor, Depends(require_role("platform:verify"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    case = connection.execute(
        """
        SELECT resolution_case.resolution_case_id,
               resolution_case.case_status,
               resolution_case.created_at,
               resolution_case.closed_at,
               input_record.input_record_id,
               input_record.submitted_by,
               input_record.input_channel,
               input_record.raw_payload,
               participant.display_name AS submitter_name
          FROM identity.resolution_case
          JOIN identity.input_record USING (input_record_id)
          LEFT JOIN participants.participant participant
            ON participant.entity_id = input_record.submitted_by
         WHERE resolution_case.resolution_case_id = %s
        """,
        (resolution_case_id,),
    ).fetchone()
    if case is None:
        raise HTTPException(status_code=404, detail="Vehicle resolution case not found.")

    identifiers = connection.execute(
        """
        SELECT input_identifier_id, identifier_type, issuing_authority,
               jurisdiction_id, original_value, normalized_value,
               normalization_version, created_at
          FROM identity.input_identifier
         WHERE input_record_id = %s
         ORDER BY identifier_type, issuing_authority, normalized_value
        """,
        (case["input_record_id"],),
    ).fetchall()

    candidates = connection.execute(
        """
        SELECT candidate.candidate_id, candidate.vehicle_id,
               vehicle.identity_status, candidate.candidate_state,
               candidate.score, candidate.match_reasons,
               vehicle.created_at
          FROM identity.candidate candidate
          JOIN identity.vehicle_unit vehicle
            ON vehicle.entity_id = candidate.vehicle_id
         WHERE candidate.resolution_case_id = %s
         ORDER BY candidate.score DESC NULLS LAST, candidate.vehicle_id
        """,
        (resolution_case_id,),
    ).fetchall()

    decisions = connection.execute(
        """
        SELECT decision_id, outcome, selected_vehicle_id, decided_by,
               rationale, decision_source, decision_metadata, decided_at
          FROM identity.decision
         WHERE resolution_case_id = %s
         ORDER BY decided_at
        """,
        (resolution_case_id,),
    ).fetchall()

    return {
        "case": dict(case),
        "identifiers": [dict(row) for row in identifiers],
        "candidates": [dict(row) for row in candidates],
        "decisions": [dict(row) for row in decisions],
    }


@router.post("/vehicle-resolution-cases/{resolution_case_id}/decision")
def decide_vehicle_resolution(
    resolution_case_id: UUID,
    body: IdentityResolutionDecisionCreate,
    actor: Annotated[Actor, Depends(require_role("platform:verify"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    return decide_vehicle_resolution_case(
        connection,
        actor,
        resolution_case_id,
        body.outcome,
        body.selected_vehicle_id,
        body.rationale,
    )


@router.post("/vehicle-resolution-cases/{resolution_case_id}/merge")
def merge_vehicle_identities_route(
    resolution_case_id: UUID,
    body: VehicleIdentityMergeCreate,
    actor: Annotated[Actor, Depends(require_role("platform:verify"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    return merge_vehicle_identities(
        connection,
        actor,
        resolution_case_id,
        body.redirected_vehicle_id,
        body.canonical_vehicle_id,
        body.rationale,
    )




@router.post("/vehicle-identifiers/{assignment_id}/verify")
def verify_vehicle_identifier(
    assignment_id: UUID,
    body: IdentifierVerification,
    actor: Annotated[Actor, Depends(require_role("platform:verify"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    now = datetime.now(timezone.utc)
    expected_predicates = {
        "vin": "vehicle.vin",
        "chassis_number": "vehicle.chassis_number",
        "registration_plate": "vehicle.registration_number",
        "engine_number": "vehicle.engine_number",
    }

    with connection.transaction():
        assignment = connection.execute(
            """
            SELECT assignment.assignment_id, assignment.vehicle_id,
                   assignment.verification_status, identifier.identifier_type,
                   identifier.issuing_authority, identifier.jurisdiction_id,
                   identifier.original_value, identifier.normalized_value
              FROM identity.vehicle_identifier_assignment assignment
              JOIN identity.vehicle_identifier identifier USING (identifier_id)
             WHERE assignment.assignment_id = %s
             FOR UPDATE OF assignment
            """,
            (assignment_id,),
        ).fetchone()
        if assignment is None:
            raise HTTPException(status_code=404, detail="Vehicle identifier assignment not found.")

        lock_key = "|".join(
            (
                assignment["identifier_type"],
                assignment["issuing_authority"],
                str(assignment["jurisdiction_id"] or ""),
                assignment["normalized_value"],
            )
        )
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (lock_key,),
        )

        if assignment["verification_status"] not in {"unverified", "disputed"}:
            raise HTTPException(
                status_code=409,
                detail="Only unverified or disputed identifier assignments can be verified.",
            )

        expected_predicate = expected_predicates.get(assignment["identifier_type"])
        if expected_predicate is None:
            raise HTTPException(
                status_code=422,
                detail="This identifier type does not support evidence-backed verification yet.",
            )

        assertion = connection.execute(
            """
            SELECT assertion_id, subject_entity_id, predicate_code,
                   value_json, epistemic_status
              FROM evidence.assertion
             WHERE assertion_id = %s
            """,
            (body.evidence_assertion_id,),
        ).fetchone()
        if assertion is None:
            raise HTTPException(status_code=404, detail="Evidence assertion not found.")
        if assertion["epistemic_status"] != "verified":
            raise HTTPException(
                status_code=409,
                detail="The supporting assertion must be verified before verifying the identifier.",
            )
        if assertion["predicate_code"] != expected_predicate:
            raise HTTPException(
                status_code=422,
                detail=f"This identifier requires a verified {expected_predicate} assertion.",
            )

        vehicle_ids = connection.execute(
            """
            SELECT identity.resolve_canonical_vehicle_id(%s) AS assignment_vehicle,
                   identity.resolve_canonical_vehicle_id(%s) AS assertion_vehicle
            """,
            (assignment["vehicle_id"], assertion["subject_entity_id"]),
        ).fetchone()
        if vehicle_ids["assignment_vehicle"] != vehicle_ids["assertion_vehicle"]:
            raise HTTPException(
                status_code=422,
                detail="The evidence assertion belongs to a different physical vehicle identity.",
            )

        if not isinstance(assertion["value_json"], str):
            raise HTTPException(status_code=422, detail="The evidence assertion must contain a string identifier.")
        try:
            asserted_identifier = normalize_identifier(
                assignment["identifier_type"],
                assignment["issuing_authority"],
                assignment["jurisdiction_id"],
                assertion["value_json"],
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="The assertion value is not a valid identifier.") from exc

        if asserted_identifier.normalized_value != assignment["normalized_value"]:
            raise HTTPException(
                status_code=422,
                detail="The verified assertion value does not match the identifier assignment.",
            )

        connection.execute(
            "SELECT set_config('doc01.actor_id', %s, true)",
            (actor.participant_id,),
        )
        connection.execute(
            "SELECT set_config('doc01.status_reason', %s, true)",
            (body.notes,),
        )
        try:
            connection.execute(
                """
                UPDATE identity.vehicle_identifier_assignment
                   SET verification_status = 'verified',
                       verified_by = %s,
                       verified_at = %s,
                       evidence_assertion_id = %s
                 WHERE assignment_id = %s
                """,
                (actor.participant_id, now, body.evidence_assertion_id, assignment_id),
            )
        except ExclusionViolation as exc:
            raise HTTPException(
                status_code=409,
                detail="This exact identifier is already verified against another active vehicle assignment.",
            ) from exc

        record_event(
            connection,
            event_type="identity.vehicle_identifier.verified",
            aggregate_type="vehicle_unit",
            aggregate_id=vehicle_ids["assignment_vehicle"],
            actor_id=UUID(actor.participant_id),
            payload={
                "assignment_id": str(assignment_id),
                "evidence_assertion_id": str(body.evidence_assertion_id),
                "identifier_type": assignment["identifier_type"],
                "verified_at": now.isoformat(),
            },
        )

    return {
        "assignment_id": str(assignment_id),
        "vehicle_id": str(vehicle_ids["assignment_vehicle"]),
        "verification_status": "verified",
        "evidence_assertion_id": str(body.evidence_assertion_id),
        "verified_by": actor.participant_id,
        "verified_at": now.isoformat(),
    }


@router.get("/vehicle-identities/{vehicle_id}/canonical")
def get_canonical_identity(
    vehicle_id: UUID,
    actor: Annotated[Actor, Depends(require_role("platform:verify"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    return get_canonical_vehicle_identity(connection, vehicle_id)
