from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from unicodedata import normalize
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg import Connection
from psycopg.errors import CheckViolation
from psycopg.types.json import Jsonb
from psycopg.types.range import Range

from autotrade.auth import Actor
from autotrade.events import record_event
from autotrade.schemas import VehicleResolutionIntake


@dataclass(frozen=True)
class NormalizedIdentifier:
    identifier_type: str
    issuing_authority: str
    jurisdiction_id: UUID | None
    original_value: str
    normalized_value: str

    @property
    def lock_key(self) -> str:
        return "|".join(
            (
                self.identifier_type,
                self.issuing_authority,
                str(self.jurisdiction_id or ""),
                self.normalized_value,
            )
        )


_BASE_SCORES = {
    "vin": Decimal("0.99000"),
    "chassis_number": Decimal("0.97000"),
    "provider_id": Decimal("0.90000"),
    "registration_plate": Decimal("0.86000"),
    "engine_number": Decimal("0.72000"),
    "other": Decimal("0.55000"),
}


def normalize_identifier(
    identifier_type: str,
    issuing_authority: str,
    jurisdiction_id: UUID | None,
    original_value: str,
) -> NormalizedIdentifier:
    authority = normalize("NFKC", issuing_authority).strip().casefold()
    original = normalize("NFKC", original_value).strip()
    if not authority:
        raise ValueError("Issuing authority cannot be blank.")

    if identifier_type in {"vin", "chassis_number", "registration_plate", "engine_number"}:
        normalized_value = "".join(character for character in original.upper() if character.isalnum())
    else:
        normalized_value = "".join(original.upper().split())

    if not normalized_value:
        raise ValueError("Identifier value contains no usable characters.")

    if identifier_type == "vin":
        if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", normalized_value):
            raise ValueError(
                "A VIN must contain 17 ASCII letters or digits and cannot contain I, O or Q."
            )
    elif identifier_type == "registration_plate":
        if jurisdiction_id is None:
            raise ValueError("A registration plate must include its jurisdiction.")
        if not 2 <= len(normalized_value) <= 24:
            raise ValueError("A registration plate must contain between 2 and 24 alphanumeric characters.")
    elif identifier_type == "chassis_number":
        if not 3 <= len(normalized_value) <= 64:
            raise ValueError("A chassis number must contain between 3 and 64 alphanumeric characters.")
    elif identifier_type == "engine_number":
        if not 2 <= len(normalized_value) <= 64:
            raise ValueError("An engine number must contain between 2 and 64 alphanumeric characters.")
    elif not 2 <= len(normalized_value) <= 160:
        raise ValueError("An identifier must contain between 2 and 160 normalized characters.")

    return NormalizedIdentifier(
        identifier_type=identifier_type,
        issuing_authority=authority,
        jurisdiction_id=jurisdiction_id,
        original_value=original,
        normalized_value=normalized_value,
    )


def _acquire_identifier_locks(connection: Connection, identifiers: list[NormalizedIdentifier]) -> None:
    for lock_key in sorted({item.lock_key for item in identifiers}):
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (lock_key,),
        )


def _insert_input_identifiers(
    connection: Connection,
    input_record_id: UUID,
    identifiers: list[NormalizedIdentifier],
) -> list[dict[str, Any]]:
    stored: list[dict[str, Any]] = []
    for identifier in identifiers:
        row = connection.execute(
            """
            INSERT INTO identity.input_identifier
                (input_record_id, identifier_type, issuing_authority, jurisdiction_id,
                 original_value, normalized_value, normalization_version)
            VALUES (%s, %s, %s, %s, %s, %s, 1)
            RETURNING input_identifier_id
            """,
            (
                input_record_id,
                identifier.identifier_type,
                identifier.issuing_authority,
                identifier.jurisdiction_id,
                identifier.original_value,
                identifier.normalized_value,
            ),
        ).fetchone()
        stored.append(
            {
                "input_identifier_id": row["input_identifier_id"],
                "identifier_type": identifier.identifier_type,
                "issuing_authority": identifier.issuing_authority,
                "jurisdiction_id": identifier.jurisdiction_id,
                "original_value": identifier.original_value,
                "normalized_value": identifier.normalized_value,
            }
        )
    return stored


def _candidate_hits(
    connection: Connection,
    input_identifiers: list[dict[str, Any]],
    now: datetime,
) -> dict[UUID, list[dict[str, Any]]]:
    grouped: dict[UUID, list[dict[str, Any]]] = {}
    for input_identifier in input_identifiers:
        rows = connection.execute(
            """
            SELECT assignment.assignment_id,
                   identity.resolve_canonical_vehicle_id(assignment.vehicle_id) AS vehicle_id,
                   assignment.verification_status
              FROM identity.vehicle_identifier identifier
              JOIN identity.vehicle_identifier_assignment assignment
                USING (identifier_id)
             WHERE identifier.identifier_type = %s
               AND lower(btrim(identifier.issuing_authority)) = %s
               AND identifier.jurisdiction_id IS NOT DISTINCT FROM %s
               AND identifier.normalized_value = %s
               AND assignment.verification_status IN ('verified', 'unverified', 'disputed')
               AND assignment.valid_during @> %s
               AND assignment.recorded_during @> %s
             ORDER BY assignment.created_at DESC
            """,
            (
                input_identifier["identifier_type"],
                input_identifier["issuing_authority"],
                input_identifier["jurisdiction_id"],
                input_identifier["normalized_value"],
                now,
                now,
            ),
        ).fetchall()

        for row in rows:
            vehicle_id = row["vehicle_id"]
            score = _BASE_SCORES[input_identifier["identifier_type"]]
            if row["verification_status"] == "unverified":
                score *= Decimal("0.82")
            elif row["verification_status"] == "disputed":
                score *= Decimal("0.60")
            grouped.setdefault(vehicle_id, []).append(
                {
                    "input_identifier_id": str(input_identifier["input_identifier_id"]),
                    "assignment_id": str(row["assignment_id"]),
                    "identifier_type": input_identifier["identifier_type"],
                    "issuing_authority": input_identifier["issuing_authority"],
                    "jurisdiction_id": (
                        str(input_identifier["jurisdiction_id"])
                        if input_identifier["jurisdiction_id"] else None
                    ),
                    "verification_status": row["verification_status"],
                    "match_score": float(score),
                    "match_method": "exact_normalized_identifier",
                }
            )
    return grouped


def _candidate_score(reasons: list[dict[str, Any]]) -> Decimal:
    highest = max(Decimal(str(reason["match_score"])) for reason in reasons)
    corroboration = Decimal("0.02") * max(0, len({r["input_identifier_id"] for r in reasons}) - 1)
    return min(Decimal("0.99999"), highest + corroboration)


def _persist_candidates(
    connection: Connection,
    resolution_case_id: UUID,
    hits: dict[UUID, list[dict[str, Any]]],
    *,
    candidate_state: str = "proposed",
) -> None:
    for vehicle_id, reasons in sorted(hits.items(), key=lambda item: str(item[0])):
        connection.execute(
            """
            INSERT INTO identity.candidate
                (resolution_case_id, vehicle_id, candidate_state, score,
                 match_reasons, matching_version)
            VALUES (%s, %s, %s, %s, %s, 1)
            ON CONFLICT (resolution_case_id, vehicle_id)
            DO UPDATE SET
                candidate_state = EXCLUDED.candidate_state,
                score = EXCLUDED.score,
                match_reasons = EXCLUDED.match_reasons,
                matching_version = EXCLUDED.matching_version
            """,
            (
                resolution_case_id,
                vehicle_id,
                candidate_state,
                _candidate_score(reasons),
                Jsonb(reasons),
            ),
        )


def _verified_targets(hits: dict[UUID, list[dict[str, Any]]]) -> set[UUID]:
    return {
        vehicle_id
        for vehicle_id, reasons in hits.items()
        if any(reason["verification_status"] == "verified" for reason in reasons)
    }


def _strong_verified_targets(hits: dict[UUID, list[dict[str, Any]]]) -> set[UUID]:
    return {
        vehicle_id
        for vehicle_id, reasons in hits.items()
        if any(
            reason["verification_status"] == "verified"
            and reason["identifier_type"] in {"vin", "chassis_number"}
            for reason in reasons
        )
    }


def _get_or_create_identifier_id(
    connection: Connection,
    identifier: NormalizedIdentifier,
) -> UUID:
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
            identifier.identifier_type,
            identifier.issuing_authority,
            identifier.jurisdiction_id,
            identifier.normalized_value,
        ),
    ).fetchone()
    if existing is not None:
        return existing["identifier_id"]

    inserted = connection.execute(
        """
        INSERT INTO identity.vehicle_identifier
            (identifier_type, issuing_authority, jurisdiction_id, original_value, normalized_value)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (identifier_type, issuing_authority, jurisdiction_id, normalized_value)
        DO NOTHING
        RETURNING identifier_id
        """,
        (
            identifier.identifier_type,
            identifier.issuing_authority,
            identifier.jurisdiction_id,
            identifier.original_value,
            identifier.normalized_value,
        ),
    ).fetchone()
    if inserted is not None:
        return inserted["identifier_id"]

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
            identifier.identifier_type,
            identifier.issuing_authority,
            identifier.jurisdiction_id,
            identifier.normalized_value,
        ),
    ).fetchone()
    if existing is None:
        raise RuntimeError("Identifier upsert did not return or find a canonical identifier.")
    return existing["identifier_id"]


def _attach_unverified_identifiers(
    connection: Connection,
    vehicle_id: UUID,
    identifiers: list[NormalizedIdentifier],
    actor_id: UUID,
    now: datetime,
) -> None:
    for identifier in identifiers:
        verified_elsewhere = connection.execute(
            """
            SELECT 1
              FROM identity.vehicle_identifier identifier_record
              JOIN identity.vehicle_identifier_assignment assignment USING (identifier_id)
             WHERE identifier_record.identifier_type = %s
               AND lower(btrim(identifier_record.issuing_authority)) = %s
               AND identifier_record.jurisdiction_id IS NOT DISTINCT FROM %s
               AND identifier_record.normalized_value = %s
               AND identity.resolve_canonical_vehicle_id(assignment.vehicle_id)
                    <> identity.resolve_canonical_vehicle_id(%s)
               AND assignment.verification_status = 'verified'
               AND assignment.valid_during @> %s
               AND assignment.recorded_during @> %s
             LIMIT 1
            """,
            (
                identifier.identifier_type,
                identifier.issuing_authority,
                identifier.jurisdiction_id,
                identifier.normalized_value,
                vehicle_id,
                now,
                now,
            ),
        ).fetchone()
        if verified_elsewhere is not None:
            raise HTTPException(
                status_code=409,
                detail="A submitted identifier is already verified against a different vehicle.",
            )

        existing = connection.execute(
            """
            SELECT 1
              FROM identity.vehicle_identifier identifier_record
              JOIN identity.vehicle_identifier_assignment assignment USING (identifier_id)
             WHERE identifier_record.identifier_type = %s
               AND lower(btrim(identifier_record.issuing_authority)) = %s
               AND identifier_record.jurisdiction_id IS NOT DISTINCT FROM %s
               AND identifier_record.normalized_value = %s
               AND identity.resolve_canonical_vehicle_id(assignment.vehicle_id)
                    = identity.resolve_canonical_vehicle_id(%s)
               AND assignment.valid_during @> %s
               AND assignment.recorded_during @> %s
             LIMIT 1
            """,
            (
                identifier.identifier_type,
                identifier.issuing_authority,
                identifier.jurisdiction_id,
                identifier.normalized_value,
                vehicle_id,
                now,
                now,
            ),
        ).fetchone()
        if existing is not None:
            continue

        identifier_id = _get_or_create_identifier_id(connection, identifier)
        connection.execute(
            """
            INSERT INTO identity.vehicle_identifier_assignment
                (identifier_id, vehicle_id, verification_status,
                 valid_during, recorded_during, assigned_by)
            VALUES (%s, %s, 'unverified', %s, %s, %s)
            """,
            (
                identifier_id,
                vehicle_id,
                Range(now, None, "[)"),
                Range(now, None, "[)"),
                actor_id,
            ),
        )


def _create_provisional_vehicle(
    connection: Connection,
    *,
    actor_id: UUID,
    specification_id: UUID | None,
    identifiers: list[NormalizedIdentifier],
    now: datetime,
) -> UUID:
    vehicle_id = uuid4()
    connection.execute(
        "INSERT INTO core.entity (entity_id, entity_type_code) VALUES (%s, 'vehicle_unit')",
        (vehicle_id,),
    )
    connection.execute(
        """
        INSERT INTO identity.vehicle_unit (entity_id, identity_status, created_by)
        VALUES (%s, 'provisional', %s)
        """,
        (vehicle_id, actor_id),
    )
    connection.execute(
        """
        INSERT INTO identity.vehicle_access_grant
            (vehicle_id, participant_id, access_level, access_status,
             valid_during, granted_by)
        VALUES (%s, %s, 'contributor', 'active', %s, %s)
        """,
        (vehicle_id, actor_id, Range(now, None, "[)"), actor_id),
    )
    _attach_unverified_identifiers(connection, vehicle_id, identifiers, actor_id, now)

    if specification_id is not None:
        connection.execute(
            """
            INSERT INTO identity.vehicle_configuration_record
                (vehicle_id, specification_id, assessment_status,
                 valid_during, recorded_during, created_by)
            VALUES (%s, %s, 'reported', %s, %s, %s)
            """,
            (
                vehicle_id,
                specification_id,
                Range(now, None, "[)"),
                Range(now, None, "[)"),
                actor_id,
            ),
        )
    return vehicle_id


def _insert_decision(
    connection: Connection,
    *,
    resolution_case_id: UUID,
    outcome: str,
    selected_vehicle_id: UUID | None,
    decided_by: UUID | None,
    rationale: str,
    decision_source: str,
    metadata: dict[str, Any] | None = None,
) -> UUID:
    row = connection.execute(
        """
        INSERT INTO identity.decision
            (resolution_case_id, outcome, selected_vehicle_id, decided_by,
             rationale, decision_source, decision_metadata)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING decision_id
        """,
        (
            resolution_case_id,
            outcome,
            selected_vehicle_id,
            decided_by,
            rationale,
            decision_source,
            Jsonb(metadata or {}),
        ),
    ).fetchone()
    return row["decision_id"]



def _record_resolution_case_event(
    connection: Connection,
    *,
    resolution_case_id: UUID,
    event_type: str,
    actor_id: UUID | None,
    payload: dict[str, Any],
) -> None:
    connection.execute(
        """
        INSERT INTO identity.resolution_case_event
            (resolution_case_id, event_type, actor_id, payload)
        VALUES (%s, %s, %s, %s)
        """,
        (resolution_case_id, event_type, actor_id, Jsonb(payload)),
    )


def create_vehicle_resolution_case(
    connection: Connection,
    actor: Actor,
    body: VehicleResolutionIntake,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    try:
        identifiers = [
            normalize_identifier(
                item.identifier_type,
                item.issuing_authority,
                item.jurisdiction_id,
                item.value,
            )
            for item in body.identifiers
        ]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if len({identifier.lock_key for identifier in identifiers}) != len(identifiers):
        raise HTTPException(
            status_code=422,
            detail="Vehicle intake contains duplicate identifiers after normalization.",
        )

    raw_payload = dict(body.raw_payload)
    if body.specification_id is not None:
        raw_payload["reported_specification_id"] = str(body.specification_id)

    with connection.transaction():
        _acquire_identifier_locks(connection, identifiers)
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
        case_id = resolution_case["resolution_case_id"]
        input_identifiers = _insert_input_identifiers(
            connection,
            input_record["input_record_id"],
            identifiers,
        )
        hits = _candidate_hits(connection, input_identifiers, now)
        _persist_candidates(connection, case_id, hits)

        verified_targets = _verified_targets(hits)
        strong_targets = _strong_verified_targets(hits)
        candidate_targets = set(hits)

        if len(verified_targets) > 1:
            rationale = (
                "Current verified identifiers point to multiple canonical vehicle identities; "
                "automatic matching is blocked pending an explicit conflict review."
            )
            _persist_candidates(connection, case_id, hits, candidate_state="needs_review")
            connection.execute(
                """
                UPDATE identity.resolution_case
                   SET case_status = 'conflict'
                 WHERE resolution_case_id = %s
                """,
                (case_id,),
            )
            decision_id = _insert_decision(
                connection,
                resolution_case_id=case_id,
                outcome="conflict",
                selected_vehicle_id=None,
                decided_by=None,
                rationale=rationale,
                decision_source="automatic",
                metadata={"verified_target_ids": [str(value) for value in sorted(verified_targets, key=str)]},
            )
            _record_resolution_case_event(
                connection,
                resolution_case_id=case_id,
                event_type="identity.vehicle_resolution.conflict",
                actor_id=UUID(actor.participant_id),
                payload={"decision_id": str(decision_id), "rationale": rationale},
            )
            result = {
                "resolution_case_id": str(case_id),
                "case_status": "conflict",
                "resolution": "conflict",
                "candidate_count": len(hits),
                "vehicle_id": None,
            }
        elif (
            len(verified_targets) == 1
            and len(strong_targets) == 1
            and strong_targets == verified_targets
            and candidate_targets == verified_targets
        ):
            vehicle_id = next(iter(verified_targets))
            _attach_unverified_identifiers(
                connection,
                vehicle_id,
                identifiers,
                UUID(actor.participant_id),
                now,
            )
            reasons = hits[vehicle_id]
            rationale = (
                "Automatically matched using one unique exact verified VIN or chassis identifier; "
                "all current verified identifier matches agree with the selected canonical vehicle."
            )
            _persist_candidates(connection, case_id, hits, candidate_state="rejected")
            connection.execute(
                """
                UPDATE identity.candidate
                   SET candidate_state = 'accepted'
                 WHERE resolution_case_id = %s
                   AND vehicle_id = %s
                """,
                (case_id, vehicle_id),
            )
            _insert_decision(
                connection,
                resolution_case_id=case_id,
                outcome="matched_existing",
                selected_vehicle_id=vehicle_id,
                decided_by=None,
                rationale=rationale,
                decision_source="automatic",
                metadata={"match_reasons": reasons, "matching_version": 1},
            )
            connection.execute(
                """
                UPDATE identity.resolution_case
                   SET case_status = 'resolved_match', closed_at = %s
                 WHERE resolution_case_id = %s
                """,
                (now, case_id),
            )
            record_event(
                connection,
                event_type="identity.vehicle_resolution.auto_matched",
                aggregate_type="vehicle_unit",
                aggregate_id=vehicle_id,
                actor_id=UUID(actor.participant_id),
                payload={"resolution_case_id": str(case_id), "matching_version": 1},
            )
            result = {
                "resolution_case_id": str(case_id),
                "case_status": "resolved_match",
                "resolution": "matched_existing",
                "candidate_count": len(hits),
                "vehicle_id": str(vehicle_id),
            }
        elif not hits:
            vehicle_id = _create_provisional_vehicle(
                connection,
                actor_id=UUID(actor.participant_id),
                specification_id=body.specification_id,
                identifiers=identifiers,
                now=now,
            )
            rationale = (
                "No current identifier assignment matched the submitted normalized identifiers; "
                "a new provisional vehicle identity was created."
            )
            _insert_decision(
                connection,
                resolution_case_id=case_id,
                outcome="created_new",
                selected_vehicle_id=vehicle_id,
                decided_by=None,
                rationale=rationale,
                decision_source="automatic",
                metadata={"matching_version": 1, "candidate_count": 0},
            )
            connection.execute(
                """
                UPDATE identity.resolution_case
                   SET case_status = 'resolved_new', closed_at = %s
                 WHERE resolution_case_id = %s
                """,
                (now, case_id),
            )
            record_event(
                connection,
                event_type="identity.vehicle_resolution.created_new",
                aggregate_type="vehicle_unit",
                aggregate_id=vehicle_id,
                actor_id=UUID(actor.participant_id),
                payload={"resolution_case_id": str(case_id), "input_record_id": str(input_record["input_record_id"])},
            )
            result = {
                "resolution_case_id": str(case_id),
                "case_status": "resolved_new",
                "resolution": "created_new",
                "candidate_count": 0,
                "vehicle_id": str(vehicle_id),
            }
        else:
            connection.execute(
                """
                UPDATE identity.resolution_case
                   SET case_status = 'review_required'
                 WHERE resolution_case_id = %s
                """,
                (case_id,),
            )
            _record_resolution_case_event(
                connection,
                resolution_case_id=case_id,
                event_type="identity.vehicle_resolution.review_required",
                actor_id=UUID(actor.participant_id),
                payload={
                    "candidate_count": len(hits),
                    "verified_candidate_count": len(verified_targets),
                    "matching_version": 1,
                },
            )
            result = {
                "resolution_case_id": str(case_id),
                "case_status": "review_required",
                "resolution": "review_required",
                "candidate_count": len(hits),
                "vehicle_id": None,
            }

    return result


def _load_case_for_decision(connection: Connection, case_id: UUID) -> tuple[dict[str, Any], list[NormalizedIdentifier]]:
    case = connection.execute(
        """
        SELECT resolution_case.resolution_case_id, resolution_case.case_status,
               input_record.input_record_id, input_record.submitted_by,
               input_record.raw_payload
          FROM identity.resolution_case
          JOIN identity.input_record USING (input_record_id)
         WHERE resolution_case.resolution_case_id = %s
         FOR UPDATE OF resolution_case
        """,
        (case_id,),
    ).fetchone()
    if case is None:
        raise HTTPException(status_code=404, detail="Vehicle resolution case not found.")

    rows = connection.execute(
        """
        SELECT identifier_type, issuing_authority, jurisdiction_id,
               original_value, normalized_value
          FROM identity.input_identifier
         WHERE input_record_id = %s
         ORDER BY identifier_type, issuing_authority, normalized_value
        """,
        (case["input_record_id"],),
    ).fetchall()
    identifiers = [
        NormalizedIdentifier(
            identifier_type=row["identifier_type"],
            issuing_authority=row["issuing_authority"],
            jurisdiction_id=row["jurisdiction_id"],
            original_value=row["original_value"],
            normalized_value=row["normalized_value"],
        )
        for row in rows
    ]
    return case, identifiers


def _get_current_verified_targets(
    connection: Connection,
    identifiers: list[NormalizedIdentifier],
    now: datetime,
) -> set[UUID]:
    targets: set[UUID] = set()
    for identifier in identifiers:
        rows = connection.execute(
            """
            SELECT DISTINCT identity.resolve_canonical_vehicle_id(assignment.vehicle_id) AS vehicle_id
              FROM identity.vehicle_identifier identifier
              JOIN identity.vehicle_identifier_assignment assignment
                USING (identifier_id)
             WHERE identifier.identifier_type = %s
               AND lower(btrim(identifier.issuing_authority)) = %s
               AND identifier.jurisdiction_id IS NOT DISTINCT FROM %s
               AND identifier.normalized_value = %s
               AND assignment.verification_status = 'verified'
               AND assignment.valid_during @> %s
               AND assignment.recorded_during @> %s
            """,
            (
                identifier.identifier_type,
                identifier.issuing_authority,
                identifier.jurisdiction_id,
                identifier.normalized_value,
                now,
                now,
            ),
        ).fetchall()
        targets.update(row["vehicle_id"] for row in rows)
    return targets


def decide_vehicle_resolution_case(
    connection: Connection,
    actor: Actor,
    case_id: UUID,
    outcome: str,
    selected_vehicle_id: UUID | None,
    rationale: str,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    with connection.transaction():
        case, identifiers = _load_case_for_decision(connection, case_id)
        if case["case_status"] in {"resolved_match", "resolved_new", "closed"}:
            raise HTTPException(status_code=409, detail="This vehicle resolution case is already closed.")
        _acquire_identifier_locks(connection, identifiers)
        verified_targets = _get_current_verified_targets(connection, identifiers, now)

        if outcome == "matched_existing":
            candidate = connection.execute(
                """
                SELECT 1
                  FROM identity.candidate
                 WHERE resolution_case_id = %s
                   AND vehicle_id = %s
                """,
                (case_id, selected_vehicle_id),
            ).fetchone()
            if candidate is None:
                raise HTTPException(status_code=422, detail="The selected vehicle is not a candidate in this case.")
            canonical = connection.execute(
                "SELECT identity.resolve_canonical_vehicle_id(%s) AS vehicle_id",
                (selected_vehicle_id,),
            ).fetchone()["vehicle_id"]
            if len(verified_targets) > 1 or (verified_targets and canonical not in verified_targets):
                raise HTTPException(
                    status_code=409,
                    detail="Current verified identifiers conflict with the selected vehicle; resolve the verified-identifier conflict first.",
                )
            _attach_unverified_identifiers(
                connection,
                canonical,
                identifiers,
                UUID(actor.participant_id),
                now,
            )
            connection.execute(
                """
                UPDATE identity.candidate
                   SET candidate_state = CASE
                       WHEN vehicle_id = %s THEN 'accepted'
                       ELSE 'rejected'
                   END
                 WHERE resolution_case_id = %s
                """,
                (canonical, case_id),
            )
            decision_id = _insert_decision(
                connection,
                resolution_case_id=case_id,
                outcome="matched_existing",
                selected_vehicle_id=canonical,
                decided_by=UUID(actor.participant_id),
                rationale=rationale,
                decision_source="reviewer",
                metadata={"matching_version": 1},
            )
            connection.execute(
                """
                UPDATE identity.resolution_case
                   SET case_status = 'resolved_match', closed_at = %s
                 WHERE resolution_case_id = %s
                """,
                (now, case_id),
            )
            record_event(
                connection,
                event_type="identity.vehicle_resolution.review_matched",
                aggregate_type="vehicle_unit",
                aggregate_id=canonical,
                actor_id=UUID(actor.participant_id),
                payload={"resolution_case_id": str(case_id), "decision_id": str(decision_id)},
            )
            return {
                "resolution_case_id": str(case_id),
                "decision_id": str(decision_id),
                "outcome": outcome,
                "vehicle_id": str(canonical),
            }

        if outcome == "created_new":
            if verified_targets:
                raise HTTPException(
                    status_code=409,
                    detail="A new vehicle cannot be created while submitted identifiers remain verified against an existing vehicle.",
                )
            raw_payload = case["raw_payload"]
            specification_id = UUID(raw_payload["reported_specification_id"]) if raw_payload.get("reported_specification_id") else None
            vehicle_id = _create_provisional_vehicle(
                connection,
                actor_id=UUID(actor.participant_id),
                specification_id=specification_id,
                identifiers=identifiers,
                now=now,
            )
            decision_id = _insert_decision(
                connection,
                resolution_case_id=case_id,
                outcome="created_new",
                selected_vehicle_id=vehicle_id,
                decided_by=UUID(actor.participant_id),
                rationale=rationale,
                decision_source="reviewer",
                metadata={"matching_version": 1, "candidate_count": len(
                    connection.execute(
                        "SELECT 1 FROM identity.candidate WHERE resolution_case_id = %s",
                        (case_id,),
                    ).fetchall()
                )},
            )
            connection.execute(
                """
                UPDATE identity.candidate
                   SET candidate_state = 'rejected'
                 WHERE resolution_case_id = %s
                """,
                (case_id,),
            )
            connection.execute(
                """
                UPDATE identity.resolution_case
                   SET case_status = 'resolved_new', closed_at = %s
                 WHERE resolution_case_id = %s
                """,
                (now, case_id),
            )
            record_event(
                connection,
                event_type="identity.vehicle_resolution.review_created_new",
                aggregate_type="vehicle_unit",
                aggregate_id=vehicle_id,
                actor_id=UUID(actor.participant_id),
                payload={"resolution_case_id": str(case_id), "decision_id": str(decision_id)},
            )
            return {
                "resolution_case_id": str(case_id),
                "decision_id": str(decision_id),
                "outcome": outcome,
                "vehicle_id": str(vehicle_id),
            }

        if outcome in {"unresolved", "conflict", "rejected"}:
            decision_id = _insert_decision(
                connection,
                resolution_case_id=case_id,
                outcome=outcome,
                selected_vehicle_id=None,
                decided_by=UUID(actor.participant_id),
                rationale=rationale,
                decision_source="reviewer",
                metadata={"matching_version": 1},
            )
            if outcome == "rejected":
                case_status = "closed"
                closed_at = now
            elif outcome == "conflict":
                case_status = "conflict"
                closed_at = None
            else:
                case_status = "open"
                closed_at = None
            connection.execute(
                """
                UPDATE identity.resolution_case
                   SET case_status = %s, closed_at = %s
                 WHERE resolution_case_id = %s
                """,
                (case_status, closed_at, case_id),
            )
            _record_resolution_case_event(
                connection,
                resolution_case_id=case_id,
                event_type=f"identity.vehicle_resolution.{outcome}",
                actor_id=UUID(actor.participant_id),
                payload={"decision_id": str(decision_id), "rationale": rationale},
            )
            return {
                "resolution_case_id": str(case_id),
                "decision_id": str(decision_id),
                "outcome": outcome,
                "case_status": case_status,
                "vehicle_id": None,
            }

    raise HTTPException(status_code=422, detail="Unsupported resolution outcome.")


def merge_vehicle_identities(
    connection: Connection,
    actor: Actor,
    case_id: UUID,
    redirected_vehicle_id: UUID,
    canonical_vehicle_id: UUID,
    rationale: str,
) -> dict[str, str]:
    now = datetime.now(timezone.utc)
    if redirected_vehicle_id == canonical_vehicle_id:
        raise HTTPException(status_code=422, detail="A vehicle cannot be redirected to itself.")

    with connection.transaction():
        # Exclude mandate activation while the canonical identity graph changes.
        connection.execute("SELECT pg_advisory_xact_lock(0, 20070)")
        case, _ = _load_case_for_decision(connection, case_id)
        if case["case_status"] in {"resolved_match", "resolved_new", "closed"}:
            raise HTTPException(status_code=409, detail="This vehicle resolution case is already closed.")

        canonical_lock_rows = connection.execute(
            """
            SELECT identity.resolve_canonical_vehicle_id(%s) AS redirected_group,
                   identity.resolve_canonical_vehicle_id(%s) AS canonical_group
            """,
            (redirected_vehicle_id, canonical_vehicle_id),
        ).fetchone()
        advisory_lock_ids = sorted(
            {
                canonical_lock_rows["redirected_group"],
                canonical_lock_rows["canonical_group"],
            },
            key=str,
        )
        for canonical_lock_id in advisory_lock_ids:
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s::TEXT, 0))",
                (str(canonical_lock_id),),
            )

        lock_ids = sorted([redirected_vehicle_id, canonical_vehicle_id], key=str)
        for vehicle_id in lock_ids:
            connection.execute(
                "SELECT entity_id FROM identity.vehicle_unit WHERE entity_id = %s FOR UPDATE",
                (vehicle_id,),
            )

        candidates = connection.execute(
            """
            SELECT vehicle_id
              FROM identity.candidate
             WHERE resolution_case_id = %s
               AND vehicle_id = ANY(%s)
            """,
            (case_id, [redirected_vehicle_id, canonical_vehicle_id]),
        ).fetchall()
        if {row["vehicle_id"] for row in candidates} != {
            redirected_vehicle_id,
            canonical_vehicle_id,
        }:
            raise HTTPException(
                status_code=422,
                detail="Both source and canonical vehicle identities must be candidates in this case.",
            )

        decision_id = _insert_decision(
            connection,
            resolution_case_id=case_id,
            outcome="matched_existing",
            selected_vehicle_id=canonical_vehicle_id,
            decided_by=UUID(actor.participant_id),
            rationale=rationale,
            decision_source="reviewer",
            metadata={
                "matching_version": 1,
                "redirected_vehicle_id": str(redirected_vehicle_id),
                "canonical_vehicle_id": str(canonical_vehicle_id),
            },
        )
        connection.execute(
            """
            UPDATE identity.candidate
               SET candidate_state = CASE
                   WHEN vehicle_id = %s THEN 'accepted'
                   ELSE 'rejected'
               END
             WHERE resolution_case_id = %s
            """,
            (canonical_vehicle_id, case_id),
        )
        try:
            connection.execute(
                """
                INSERT INTO identity.vehicle_redirect
                    (redirected_vehicle_id, canonical_vehicle_id, decision_id,
                     rationale, redirected_by, redirected_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    redirected_vehicle_id,
                    canonical_vehicle_id,
                    decision_id,
                    rationale,
                    actor.participant_id,
                    now,
                ),
            )
        except CheckViolation as exc:
            raise HTTPException(
                status_code=409,
                detail=(
                    "The vehicle merge conflicts with an active exclusive selling mandate "
                    "or another identity integrity rule."
                ),
            ) from exc
        connection.execute(
            """
            UPDATE identity.resolution_case
               SET case_status = 'resolved_match', closed_at = %s
             WHERE resolution_case_id = %s
            """,
            (now, case_id),
        )
        record_event(
            connection,
            event_type="identity.vehicle_unit.redirected",
            aggregate_type="vehicle_unit",
            aggregate_id=canonical_vehicle_id,
            actor_id=UUID(actor.participant_id),
            payload={
                "resolution_case_id": str(case_id),
                "decision_id": str(decision_id),
                "redirected_vehicle_id": str(redirected_vehicle_id),
                "canonical_vehicle_id": str(canonical_vehicle_id),
            },
        )

    return {
        "resolution_case_id": str(case_id),
        "decision_id": str(decision_id),
        "redirected_vehicle_id": str(redirected_vehicle_id),
        "canonical_vehicle_id": str(canonical_vehicle_id),
        "identity_status": "merged",
    }


def get_canonical_vehicle_identity(
    connection: Connection,
    vehicle_id: UUID,
) -> dict[str, Any]:
    row = connection.execute(
        """
        SELECT requested.entity_id AS requested_vehicle_id,
               requested.identity_status AS requested_identity_status,
               identity.resolve_canonical_vehicle_id(requested.entity_id) AS canonical_vehicle_id,
               canonical.identity_status AS canonical_identity_status,
               ARRAY(
                   SELECT redirect.redirected_vehicle_id
                     FROM identity.vehicle_redirect redirect
                    WHERE redirect.canonical_vehicle_id = canonical.entity_id
                    ORDER BY redirect.redirected_at
               ) AS redirected_vehicle_ids
          FROM identity.vehicle_unit requested
          JOIN identity.vehicle_unit canonical
            ON canonical.entity_id = identity.resolve_canonical_vehicle_id(requested.entity_id)
         WHERE requested.entity_id = %s
        """,
        (vehicle_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Physical vehicle identity not found.")
    aliases = [str(value) for value in row["redirected_vehicle_ids"]]
    if str(row["canonical_vehicle_id"]) not in aliases:
        aliases.append(str(row["canonical_vehicle_id"]))
    return {
        "requested_vehicle_id": str(row["requested_vehicle_id"]),
        "canonical_vehicle_id": str(row["canonical_vehicle_id"]),
        "requested_identity_status": row["requested_identity_status"],
        "canonical_identity_status": row["canonical_identity_status"],
        "canonical_alias_ids": aliases,
    }
