from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from psycopg import Connection

from autotrade.auth import Actor, get_current_actor, require_role
from autotrade.db import get_connection
from autotrade.identity_resolution import (
    create_vehicle_resolution_case,
    decide_vehicle_resolution_case,
    get_canonical_vehicle_identity,
    merge_vehicle_identities,
)
from autotrade.schemas import (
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


@router.get("/vehicle-identities/{vehicle_id}/canonical")
def get_canonical_identity(
    vehicle_id: UUID,
    actor: Annotated[Actor, Depends(require_role("platform:verify"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    return get_canonical_vehicle_identity(connection, vehicle_id)
