from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg import Connection
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation
from psycopg.types.range import Range

from autotrade.auth import Actor, get_current_actor, require_role
from autotrade.db import get_connection
from autotrade.events import record_event
from autotrade.schemas import (
    AssertionVerification,
    SellingAuthorizationActivate,
    SellingAuthorizationCreate,
    SellingAuthorizationResponse,
    SellingAuthorizationRevoke,
)

router = APIRouter(tags=["authority"])


def _set_audit_context(connection: Connection, actor_id: str, reason: str) -> None:
    connection.execute(
        "SELECT set_config('doc01.actor_id', %s, TRUE), set_config('doc01.status_reason', %s, TRUE)",
        (actor_id, reason),
    )


@router.post("/vehicles/{vehicle_id}/selling-authorizations", status_code=status.HTTP_201_CREATED)
def request_selling_authorization(
    vehicle_id: UUID,
    body: SellingAuthorizationCreate,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    try:
        with connection.transaction():
            vehicle = connection.execute(
                "SELECT 1 FROM identity.vehicle_unit WHERE entity_id = %s",
                (vehicle_id,),
            ).fetchone()
            if vehicle is None:
                raise HTTPException(status_code=404, detail="Physical vehicle not found.")

            authorization = connection.execute(
                """
                INSERT INTO ownership.selling_authorization
                    (vehicle_id, principal_party_id, authorized_party_id, permissions,
                     exclusive, authorization_status, valid_during, created_by)
                VALUES (%s, %s, %s, %s, %s, 'pending_review', %s, %s)
                RETURNING authorization_id, authorization_status, valid_during
                """,
                (
                    vehicle_id,
                    body.principal_party_id,
                    actor.participant_id,
                    body.permissions,
                    body.exclusive,
                    Range(body.valid_from, body.valid_until, "[)"),
                    actor.participant_id,
                ),
            ).fetchone()
            record_event(
                connection,
                event_type="ownership.selling_authorization.requested",
                aggregate_type="vehicle_unit",
                aggregate_id=vehicle_id,
                actor_id=actor.participant_id,
                payload={
                    "authorization_id": str(authorization["authorization_id"]),
                    "principal_party_id": str(body.principal_party_id),
                    "authorized_party_id": actor.participant_id,
                    "permissions": body.permissions,
                },
            )
    except ForeignKeyViolation as exc:
        raise HTTPException(status_code=404, detail="The principal participant does not exist.") from exc

    return {
        "authorization_id": str(authorization["authorization_id"]),
        "authorization_status": authorization["authorization_status"],
        "vehicle_id": str(vehicle_id),
        "authorized_party_id": actor.participant_id,
    }




@router.post("/selling-authorizations/{authorization_id}/respond")
def respond_to_selling_authorization(
    authorization_id: UUID,
    body: SellingAuthorizationResponse,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    now = datetime.now(timezone.utc)
    try:
        with connection.transaction():
            authorization = connection.execute(
                """
                SELECT authorization_id, vehicle_id, principal_party_id, authorized_party_id,
                       permissions, exclusive, valid_during, authorization_status
                  FROM ownership.selling_authorization
                 WHERE authorization_id = %s
                 FOR UPDATE
                """,
                (authorization_id,),
            ).fetchone()
            if authorization is None:
                raise HTTPException(status_code=404, detail="Selling authorization not found.")
            if str(authorization["principal_party_id"]) != actor.participant_id:
                raise HTTPException(
                    status_code=403,
                    detail="Only the named principal can respond to this selling authorization.",
                )
            if authorization["authorization_status"] != "pending_review":
                raise HTTPException(status_code=409, detail="This selling authorization is no longer pending review.")

            connection.execute(
                """
                INSERT INTO ownership.selling_authorization_consent
                    (authorization_id, principal_party_id, authorized_party_id, permissions,
                     exclusive, valid_during, decision, decision_note, responded_by, responded_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    authorization_id,
                    authorization["principal_party_id"],
                    authorization["authorized_party_id"],
                    authorization["permissions"],
                    authorization["exclusive"],
                    authorization["valid_during"],
                    body.decision,
                    body.note,
                    actor.participant_id,
                    now,
                ),
            )

            if body.decision == "rejected":
                _set_audit_context(connection, actor.participant_id, body.note)
                connection.execute(
                    """
                    UPDATE ownership.selling_authorization
                       SET authorization_status = 'rejected',
                           review_note = %s
                     WHERE authorization_id = %s
                    """,
                    (body.note, authorization_id),
                )

            record_event(
                connection,
                event_type=f"ownership.selling_authorization.principal_{body.decision}",
                aggregate_type="vehicle_unit",
                aggregate_id=authorization["vehicle_id"],
                actor_id=actor.participant_id,
                payload={
                    "authorization_id": str(authorization_id),
                    "principal_party_id": actor.participant_id,
                    "decision": body.decision,
                    "decision_note": body.note,
                },
            )
    except UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="A principal response has already been recorded.") from exc

    return {
        "authorization_id": str(authorization_id),
        "principal_consent": body.decision,
        "recorded_at": now.isoformat(),
    }


@router.post("/assertions/{assertion_id}/verify")
def verify_assertion(
    assertion_id: UUID,
    body: AssertionVerification,
    actor: Annotated[Actor, Depends(require_role("platform:verify"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    now = datetime.now(timezone.utc)
    with connection.transaction():
        assertion = connection.execute(
            """
            SELECT assertion_id, subject_entity_id, predicate_code, epistemic_status
              FROM evidence.assertion
             WHERE assertion_id = %s
             FOR UPDATE
            """,
            (assertion_id,),
        ).fetchone()
        if assertion is None:
            raise HTTPException(status_code=404, detail="Assertion not found.")

        supporting_evidence = connection.execute(
            """
            SELECT link.artifact_id, link.artifact_version_number, link.relationship_type
              FROM evidence.assertion_evidence link
              JOIN evidence.evidence_artifact artifact
                ON artifact.artifact_id = link.artifact_id
              JOIN evidence.artifact_review review
                ON review.artifact_id = link.artifact_id
               AND review.version_number = link.artifact_version_number
             WHERE link.assertion_id = %s
               AND link.relationship_type IN ('supports', 'derived_from')
               AND artifact.lifecycle_status = 'available'
               AND review.review_type = 'malware_scan'
               AND review.outcome = 'clean'
             ORDER BY link.created_at, link.artifact_id
            """,
            (assertion_id,),
        ).fetchall()
        if body.outcome == "confirmed" and not supporting_evidence:
            raise HTTPException(
                status_code=422,
                detail="A claim cannot be confirmed without attached evidence that passed malware scanning.",
            )

        procedure = connection.execute(
            """
            SELECT procedure_id
              FROM evidence.verification_procedure
             WHERE procedure_code = 'manual_evidence_review'
            """
        ).fetchone()
        if procedure is None:
            raise HTTPException(status_code=500, detail="Manual verification procedure is not configured.")

        verification = connection.execute(
            """
            INSERT INTO evidence.verification
                (assertion_id, procedure_id, procedure_version, outcome, verified_by, verified_at, notes)
            VALUES (%s, %s, 1, %s, %s, %s, %s)
            RETURNING verification_id
            """,
            (
                assertion_id,
                procedure["procedure_id"],
                body.outcome,
                actor.participant_id,
                now,
                body.notes,
            ),
        ).fetchone()

        for evidence_row in supporting_evidence:
            connection.execute(
                """
                INSERT INTO evidence.verification_evidence
                    (verification_id, assertion_id, artifact_id, artifact_version_number, relationship_type)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    verification["verification_id"],
                    assertion_id,
                    evidence_row["artifact_id"],
                    evidence_row["artifact_version_number"],
                    evidence_row["relationship_type"],
                ),
            )

        new_status = {
            "confirmed": "verified",
            "not_confirmed": "disputed",
            "inconclusive": assertion["epistemic_status"],
        }[body.outcome]
        if new_status != assertion["epistemic_status"]:
            _set_audit_context(connection, actor.participant_id, body.notes)
            connection.execute(
                "UPDATE evidence.assertion SET epistemic_status = %s WHERE assertion_id = %s",
                (new_status, assertion_id),
            )

        record_event(
            connection,
            event_type="evidence.assertion.reviewed",
            aggregate_type="vehicle_unit",
            aggregate_id=assertion["subject_entity_id"],
            actor_id=actor.participant_id,
            payload={
                "assertion_id": str(assertion_id),
                "verification_id": str(verification["verification_id"]),
                "outcome": body.outcome,
                "epistemic_status": new_status,
            },
        )

    return {
        "assertion_id": str(assertion_id),
        "verification_id": str(verification["verification_id"]),
        "outcome": body.outcome,
        "epistemic_status": new_status,
    }


@router.post("/selling-authorizations/{authorization_id}/activate")
def activate_selling_authorization(
    authorization_id: UUID,
    body: SellingAuthorizationActivate,
    actor: Annotated[Actor, Depends(require_role("platform:verify"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    now = datetime.now(timezone.utc)
    with connection.transaction():
        # Identity merges take the exclusive side of this gate before resolving
        # canonical IDs; keep the mapping stable for the full activation.
        connection.execute("SELECT pg_advisory_xact_lock_shared(0, 20070)")
        authorization = connection.execute(
            """
            SELECT authorization_id, vehicle_id, principal_party_id, authorized_party_id,
                   permissions, exclusive, valid_during, authorization_status
              FROM ownership.selling_authorization
             WHERE authorization_id = %s
             FOR UPDATE
            """,
            (authorization_id,),
        ).fetchone()
        if authorization is None:
            raise HTTPException(status_code=404, detail="Selling authorization not found.")
        if authorization["authorization_status"] != "pending_review":
            raise HTTPException(status_code=409, detail="Only pending authorizations can be activated.")
        if now not in authorization["valid_during"]:
            raise HTTPException(status_code=422, detail="The authorization is not currently valid.")

        principal_consent = connection.execute(
            """
            SELECT 1
              FROM ownership.selling_authorization_consent consent
             WHERE consent.authorization_id = %s
               AND consent.decision = 'accepted'
               AND consent.principal_party_id = %s
               AND consent.authorized_party_id = %s
               AND consent.permissions = %s
               AND consent.exclusive = %s
               AND consent.valid_during = %s
            """,
            (
                authorization_id,
                authorization["principal_party_id"],
                authorization["authorized_party_id"],
                authorization["permissions"],
                authorization["exclusive"],
                authorization["valid_during"],
            ),
        ).fetchone()
        if principal_consent is None:
            raise HTTPException(
                status_code=422,
                detail="The named principal must explicitly accept these exact mandate terms before activation.",
            )

        assertion = connection.execute(
            """
            SELECT assertion.value_json, assertion.epistemic_status
              FROM evidence.assertion assertion
             WHERE assertion.assertion_id = %s
               AND assertion.subject_entity_id = %s
               AND assertion.predicate_code = 'ownership.selling_authority'
            """,
            (body.evidence_assertion_id, authorization["vehicle_id"]),
        ).fetchone()
        if assertion is None or assertion["epistemic_status"] != "verified":
            raise HTTPException(
                status_code=422,
                detail="A verified selling-authority assertion about this vehicle is required.",
            )

        authority_claim = assertion["value_json"]
        if not isinstance(authority_claim, dict):
            raise HTTPException(status_code=422, detail="The authority assertion has an invalid value.")
        claimed_permissions = set(authority_claim.get("permissions", []))
        if (
            authority_claim.get("principal_party_id") != str(authorization["principal_party_id"])
            or authority_claim.get("authorized_party_id") != str(authorization["authorized_party_id"])
            or not set(authorization["permissions"]).issubset(claimed_permissions)
        ):
            raise HTTPException(
                status_code=422,
                detail="The verified assertion does not cover these parties and permissions.",
            )

        canonical_vehicle = connection.execute(
            """
            SELECT identity.resolve_canonical_vehicle_id(%s) AS canonical_vehicle_id
            """,
            (authorization["vehicle_id"],),
        ).fetchone()
        canonical_vehicle_id = canonical_vehicle["canonical_vehicle_id"]

        # The database trigger takes the same transaction-scoped lock. Acquiring
        # it here first gives the API a fresh, serialized conflict check and a
        # user-friendly 409; the trigger remains the final integrity boundary.
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s::TEXT, 0))",
            (str(canonical_vehicle_id),),
        )

        conflict = connection.execute(
            """
            SELECT other.authorization_id
              FROM ownership.selling_authorization other
             WHERE other.authorization_id <> %s
               AND other.authorization_status = 'active'
               AND other.valid_during && %s
               AND (other.exclusive OR %s)
               AND identity.resolve_canonical_vehicle_id(other.vehicle_id) = %s
             ORDER BY other.authorization_id
             LIMIT 1
            """,
            (
                authorization_id,
                authorization["valid_during"],
                authorization["exclusive"],
                canonical_vehicle_id,
            ),
        ).fetchone()
        if conflict:
            raise HTTPException(
                status_code=409,
                detail="An overlapping exclusive authorization already controls this vehicle.",
            )

        _set_audit_context(connection, actor.participant_id, body.review_note)
        try:
            connection.execute(
                """
                UPDATE ownership.selling_authorization
                   SET authorization_status = 'active',
                       evidence_assertion_id = %s,
                       reviewed_by = %s,
                       reviewed_at = %s,
                       review_note = %s
                 WHERE authorization_id = %s
                """,
                (
                    body.evidence_assertion_id,
                    actor.participant_id,
                    now,
                    body.review_note,
                    authorization_id,
                ),
            )
        except CheckViolation as exc:
            raise HTTPException(
                status_code=409,
                detail="An overlapping exclusive selling authorization already controls this vehicle.",
            ) from exc
        record_event(
            connection,
            event_type="ownership.selling_authorization.activated",
            aggregate_type="vehicle_unit",
            aggregate_id=authorization["vehicle_id"],
            actor_id=actor.participant_id,
            payload={
                "authorization_id": str(authorization_id),
                "evidence_assertion_id": str(body.evidence_assertion_id),
                "reviewed_by": actor.participant_id,
            },
        )

    return {
        "authorization_id": str(authorization_id),
        "authorization_status": "active",
        "reviewed_at": now.isoformat(),
    }


@router.post("/selling-authorizations/{authorization_id}/revoke")
def revoke_selling_authorization(
    authorization_id: UUID,
    body: SellingAuthorizationRevoke,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    now = datetime.now(timezone.utc)
    with connection.transaction():
        authorization = connection.execute(
            """
            SELECT authorization_id, vehicle_id, principal_party_id, authorized_party_id,
                   authorization_status
              FROM ownership.selling_authorization
             WHERE authorization_id = %s
             FOR UPDATE
            """,
            (authorization_id,),
        ).fetchone()
        if authorization is None:
            raise HTTPException(status_code=404, detail="Selling authorization not found.")

        permitted = {
            str(authorization["principal_party_id"]),
            str(authorization["authorized_party_id"]),
        }
        if actor.participant_id not in permitted and "platform:verify" not in actor.roles:
            raise HTTPException(
                status_code=403,
                detail="Only the principal, authorized party or a platform reviewer can revoke this mandate.",
            )
        if authorization["authorization_status"] != "active":
            raise HTTPException(
                status_code=409,
                detail="Only an active selling authorization can be revoked.",
            )

        _set_audit_context(connection, actor.participant_id, body.reason)
        connection.execute(
            """
            UPDATE ownership.selling_authorization
               SET authorization_status = 'revoked',
                   review_note = %s
             WHERE authorization_id = %s
            """,
            (body.reason, authorization_id),
        )
        record_event(
            connection,
            event_type="ownership.selling_authorization.revoked",
            aggregate_type="vehicle_unit",
            aggregate_id=authorization["vehicle_id"],
            actor_id=actor.participant_id,
            payload={
                "authorization_id": str(authorization_id),
                "principal_party_id": str(authorization["principal_party_id"]),
                "authorized_party_id": str(authorization["authorized_party_id"]),
                "reason": body.reason,
                "revoked_at": now.isoformat(),
            },
        )

    return {
        "authorization_id": str(authorization_id),
        "authorization_status": "revoked",
        "revoked_at": now.isoformat(),
    }
