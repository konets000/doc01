from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier
from uuid import uuid4

import psycopg

from autotrade.config import get_settings
from autotrade.dev_actor import create_dev_actor


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _actor(name: str, roles: list[str] | None = None) -> tuple[str, str]:
    return create_dev_actor(name, roles or [])




def _create_selling_authorization(
    client,
    vehicle_id: str,
    seller_id: str,
    seller_token: str,
    principal_id: str,
    principal_token: str,
    reviewer_token: str,
    *,
    exclusive: bool,
    activate: bool = True,
    expected_activation_status: int = 200,
) -> tuple[str, str]:
    claim = client.post(
        f"/api/v1/vehicles/{vehicle_id}/claims",
        json={
            "predicate_code": "ownership.selling_authority",
            "value": {
                "principal_party_id": principal_id,
                "authorized_party_id": seller_id,
                "permissions": ["advertise", "negotiate"],
            },
            "source_display_name": "Signed seller mandate",
        },
        headers=_headers(seller_token),
    )
    assert claim.status_code == 201, claim.text
    assertion_id = claim.json()["assertion_id"]

    uploaded = client.post(
        f"/api/v1/vehicles/{vehicle_id}/assertions/{assertion_id}/evidence",
        data={
            "title": "Signed vehicle selling mandate",
            "artifact_type": "document",
            "confidentiality": "restricted",
        },
        files={
            "file": (
                "signed-mandate.pdf",
                b"%PDF-1.7\\nDOC01 mandate evidence\\n",
                "application/pdf",
            )
        },
        headers=_headers(seller_token),
    )
    assert uploaded.status_code == 201, uploaded.text

    verified = client.post(
        f"/api/v1/assertions/{assertion_id}/verify",
        json={
            "outcome": "confirmed",
            "notes": "The signed mandate supports the named parties and permissions.",
        },
        headers=_headers(reviewer_token),
    )
    assert verified.status_code == 200, verified.text

    requested = client.post(
        f"/api/v1/vehicles/{vehicle_id}/selling-authorizations",
        json={
            "principal_party_id": principal_id,
            "permissions": ["advertise", "negotiate"],
            "exclusive": exclusive,
        },
        headers=_headers(seller_token),
    )
    assert requested.status_code == 201, requested.text
    authorization_id = requested.json()["authorization_id"]

    consent = client.post(
        f"/api/v1/selling-authorizations/{authorization_id}/respond",
        json={
            "decision": "accepted",
            "note": "I approve these exact vehicle selling mandate terms.",
        },
        headers=_headers(principal_token),
    )
    assert consent.status_code == 200, consent.text

    if activate:
        _activate_selling_authorization(
            client,
            authorization_id,
            assertion_id,
            reviewer_token,
            expected_status=expected_activation_status,
        )

    return authorization_id, assertion_id


def _activate_selling_authorization(
    client,
    authorization_id: str,
    assertion_id: str,
    reviewer_token: str,
    *,
    expected_status: int = 200,
) -> None:
    activated = client.post(
        f"/api/v1/selling-authorizations/{authorization_id}/activate",
        json={
            "evidence_assertion_id": assertion_id,
            "review_note": "The signed authority evidence and principal consent were reviewed.",
        },
        headers=_headers(reviewer_token),
    )
    assert activated.status_code == expected_status, activated.text

    if expected_status == 409:
        with psycopg.connect(get_settings().database_url) as connection:
            row = connection.execute(
                """
                SELECT authorization_status
                  FROM ownership.selling_authorization
                 WHERE authorization_id = %s
                """,
                (authorization_id,),
            ).fetchone()
        assert row is not None
        assert row[0] == "pending_review"

def _intake(client, token: str, identifiers: list[dict]):
    return client.post(
        "/api/v1/vehicle-intakes",
        json={
            "input_channel": "manual",
            "raw_payload": {"intake_note": "Identity resolution integration test"},
            "identifiers": identifiers,
        },
        headers=_headers(token),
    )


def _verify_identifier(
    client,
    vehicle_id: str,
    submitter_token: str,
    reviewer_token: str,
    identifier_type: str,
    value: str,
) -> str:
    predicate = {
        "vin": "vehicle.vin",
        "chassis_number": "vehicle.chassis_number",
        "registration_plate": "vehicle.registration_number",
        "engine_number": "vehicle.engine_number",
    }[identifier_type]
    claim = client.post(
        f"/api/v1/vehicles/{vehicle_id}/claims",
        json={
            "predicate_code": predicate,
            "value": value,
            "source_display_name": "Identifier verification evidence",
        },
        headers=_headers(submitter_token),
    )
    assert claim.status_code == 201, claim.text
    assertion_id = claim.json()["assertion_id"]

    uploaded = client.post(
        f"/api/v1/vehicles/{vehicle_id}/assertions/{assertion_id}/evidence",
        data={
            "title": "Identifier confirmation document",
            "artifact_type": "document",
            "confidentiality": "restricted",
        },
        files={
            "file": (
                "identifier-confirmation.pdf",
                b"%PDF-1.7\\nDOC01 identifier proof\\n",
                "application/pdf",
            )
        },
        headers=_headers(submitter_token),
    )
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["lifecycle_status"] == "available"

    reviewed = client.post(
        f"/api/v1/assertions/{assertion_id}/verify",
        json={
            "outcome": "confirmed",
            "notes": "The attached document confirms this physical vehicle identifier.",
        },
        headers=_headers(reviewer_token),
    )
    assert reviewed.status_code == 200, reviewed.text

    assignment_id = _assignment_id(vehicle_id, identifier_type, "".join(
        character for character in value.upper() if character.isalnum()
    ))
    identifier_review = client.post(
        f"/api/v1/vehicle-identifiers/{assignment_id}/verify",
        json={
            "evidence_assertion_id": assertion_id,
            "notes": "The verified assertion matches the submitted identifier assignment.",
        },
        headers=_headers(reviewer_token),
    )
    assert identifier_review.status_code == 200, identifier_review.text
    return assignment_id


def _assignment_id(vehicle_id: str, identifier_type: str, normalized_value: str):
    settings = get_settings()
    with psycopg.connect(settings.database_url) as connection:
        row = connection.execute(
            """
            SELECT assignment.assignment_id
              FROM identity.vehicle_identifier_assignment assignment
              JOIN identity.vehicle_identifier identifier USING (identifier_id)
             WHERE assignment.vehicle_id = %s
               AND identifier.identifier_type = %s
               AND identifier.normalized_value = %s
            """,
            (vehicle_id, identifier_type, normalized_value),
        ).fetchone()
    assert row is not None
    return row[0]


def test_vehicle_intake_creates_provisional_identity_when_no_candidate_exists(api_client):
    client = api_client
    _, submitter_token = _actor(f"First-time submitter {uuid4()}")

    response = _intake(
        client,
        submitter_token,
        [
            {
                "identifier_type": "vin",
                "issuing_authority": "Manufacturer",
                "value": "JTDBR32E720123456",
            }
        ],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["resolution"] == "created_new"
    assert body["case_status"] == "resolved_new"
    assert body["vehicle_id"]

    settings = get_settings()
    with psycopg.connect(settings.database_url) as connection:
        decision = connection.execute(
            """
            SELECT outcome, selected_vehicle_id, decision_source
              FROM identity.decision
             WHERE resolution_case_id = %s
            """,
            (body["resolution_case_id"],),
        ).fetchone()
        input_identifier = connection.execute(
            """
            SELECT normalized_value, normalization_version
              FROM identity.input_identifier
             WHERE input_record_id = (
                 SELECT input_record_id
                   FROM identity.resolution_case
                  WHERE resolution_case_id = %s
             )
            """,
            (body["resolution_case_id"],),
        ).fetchone()

    assert decision[0] == "created_new"
    assert str(decision[1]) == body["vehicle_id"]
    assert decision[2] == "automatic"
    assert input_identifier[0] == "JTDBR32E720123456"
    assert input_identifier[1] == 1


def test_unique_verified_vin_auto_matches_existing_vehicle_with_explainable_reason(api_client):
    client = api_client
    _, submitter_token = _actor(f"Verified VIN submitter {uuid4()}")
    _, reviewer_token = _actor(f"Identity reviewer {uuid4()}", ["platform:verify"])

    first = _intake(
        client,
        submitter_token,
        [
            {
                "identifier_type": "vin",
                "issuing_authority": "Manufacturer",
                "value": "WVWZZZ1JZXW000001",
            }
        ],
    )
    assert first.status_code == 201, first.text
    first_body = first.json()
    vehicle_id = first_body["vehicle_id"]
    assignment_id = _verify_identifier(
        client, vehicle_id, submitter_token, reviewer_token, "vin", "WVWZZZ1JZXW000001"
    )

    # Verified identifier provenance cannot be rewritten after approval.
    settings = get_settings()
    with psycopg.connect(settings.database_url) as connection:
        try:
            with connection.transaction():
                connection.execute(
                    """
                    UPDATE identity.vehicle_identifier_assignment
                       SET evidence_assertion_id = NULL
                     WHERE assignment_id = %s
                    """,
                    (assignment_id,),
                )
        except psycopg.errors.ObjectNotInPrerequisiteState:
            pass
        else:
            raise AssertionError("Verified identifier evidence provenance must be immutable.")

    second = _intake(
        client,
        submitter_token,
        [
            {
                "identifier_type": "vin",
                "issuing_authority": " MANUFACTURER ",
                "value": "wvwzzz1jzxw 000001",
            }
        ],
    )
    assert second.status_code == 201, second.text
    second_body = second.json()
    assert second_body["resolution"] == "matched_existing"
    assert second_body["case_status"] == "resolved_match"
    assert second_body["vehicle_id"] == vehicle_id

    reviewer_headers = _headers(reviewer_token)
    detail = client.get(
        f"/api/v1/vehicle-resolution-cases/{second_body['resolution_case_id']}",
        headers=reviewer_headers,
    )
    assert detail.status_code == 200, detail.text
    candidate = detail.json()["candidates"][0]
    assert candidate["candidate_state"] == "accepted"
    assert candidate["match_reasons"][0]["match_method"] == "exact_normalized_identifier"
    assert candidate["match_reasons"][0]["verification_status"] == "verified"


def test_unverified_identifier_match_requires_platform_review(api_client):
    client = api_client
    _, submitter_token = _actor(f"Ambiguous intake submitter {uuid4()}")
    _, reviewer_token = _actor(f"Case reviewer {uuid4()}", ["platform:verify"])

    first = _intake(
        client,
        submitter_token,
        [
            {
                "identifier_type": "vin",
                "issuing_authority": "Manufacturer",
                "value": "1HGBH41JXMN109186",
            }
        ],
    )
    assert first.status_code == 201, first.text
    vehicle_id = first.json()["vehicle_id"]

    second = _intake(
        client,
        submitter_token,
        [
            {
                "identifier_type": "vin",
                "issuing_authority": "manufacturer",
                "value": "1HGBH41JXMN109186",
            }
        ],
    )
    assert second.status_code == 201, second.text
    body = second.json()
    assert body["resolution"] == "review_required"
    assert body["vehicle_id"] is None
    assert body["candidate_count"] == 1

    detail = client.get(
        f"/api/v1/vehicle-resolution-cases/{body['resolution_case_id']}",
        headers=_headers(reviewer_token),
    )
    assert detail.status_code == 200, detail.text
    candidate = detail.json()["candidates"][0]
    assert candidate["candidate_state"] == "proposed"
    assert candidate["match_reasons"][0]["verification_status"] == "unverified"

    decision = client.post(
        f"/api/v1/vehicle-resolution-cases/{body['resolution_case_id']}/decision",
        json={
            "outcome": "matched_existing",
            "selected_vehicle_id": vehicle_id,
            "rationale": "The submitted record was manually checked against the existing vehicle identity.",
        },
        headers=_headers(reviewer_token),
    )
    assert decision.status_code == 200, decision.text
    assert decision.json()["vehicle_id"] == vehicle_id
    assert decision.json()["outcome"] == "matched_existing"


def test_conflicting_verified_identifiers_require_explicit_redirect_decision(api_client):
    client = api_client
    submitter_id, submitter_token = _actor(f"Conflict intake submitter {uuid4()}")
    _, reviewer_token = _actor(f"Conflict reviewer {uuid4()}", ["platform:verify"])

    first = _intake(
        client,
        submitter_token,
        [
            {
                "identifier_type": "vin",
                "issuing_authority": "Manufacturer",
                "value": "1HGCM82633A004352",
            }
        ],
    )
    assert first.status_code == 201, first.text
    vehicle_a = first.json()["vehicle_id"]
    _verify_identifier(
        client, vehicle_a, submitter_token, reviewer_token, "vin", "1HGCM82633A004352"
    )

    second = _intake(
        client,
        submitter_token,
        [
            {
                "identifier_type": "chassis_number",
                "issuing_authority": "Manufacturer",
                "value": "CHASSIS2026A001",
            }
        ],
    )
    assert second.status_code == 201, second.text
    vehicle_b = second.json()["vehicle_id"]
    _verify_identifier(
        client, vehicle_b, submitter_token, reviewer_token, "chassis_number", "CHASSIS2026A001"
    )

    conflict = _intake(
        client,
        submitter_token,
        [
            {
                "identifier_type": "vin",
                "issuing_authority": "Manufacturer",
                "value": "1HGCM82633A004352",
            },
            {
                "identifier_type": "chassis_number",
                "issuing_authority": "Manufacturer",
                "value": "CHASSIS2026A001",
            },
        ],
    )
    assert conflict.status_code == 201, conflict.text
    conflict_body = conflict.json()
    assert conflict_body["resolution"] == "conflict"
    assert conflict_body["candidate_count"] == 2

    blocked_match = client.post(
        f"/api/v1/vehicle-resolution-cases/{conflict_body['resolution_case_id']}/decision",
        json={
            "outcome": "matched_existing",
            "selected_vehicle_id": vehicle_a,
            "rationale": "Attempted match before reconciling two verified identifiers.",
        },
        headers=_headers(reviewer_token),
    )
    assert blocked_match.status_code == 409

    seller_id = submitter_id
    seller_token = submitter_token
    principal_id, principal_token = _actor(f"Merge mandate principal {uuid4()}")
    exclusive_authorization_id, _ = _create_selling_authorization(
        client,
        vehicle_a,
        seller_id,
        seller_token,
        principal_id,
        principal_token,
        reviewer_token,
        exclusive=True,
    )
    _create_selling_authorization(
        client,
        vehicle_b,
        seller_id,
        seller_token,
        principal_id,
        principal_token,
        reviewer_token,
        exclusive=False,
    )
    # Prepare an exclusive mandate against the historical vehicle ID while
    # it is still a live identity; activation happens only after the merge.
    pending_alias_authorization_id, pending_alias_assertion_id = _create_selling_authorization(
        client,
        vehicle_b,
        seller_id,
        seller_token,
        principal_id,
        principal_token,
        reviewer_token,
        exclusive=True,
        activate=False,
    )

    # The merge itself must be rejected: it would make the two active mandates
    # refer to one physical vehicle, with one of them exclusive.
    blocked_merge = client.post(
        f"/api/v1/vehicle-resolution-cases/{conflict_body['resolution_case_id']}/merge",
        json={
            "redirected_vehicle_id": vehicle_b,
            "canonical_vehicle_id": vehicle_a,
            "rationale": "The two records were inspected and confirmed to describe the same physical vehicle.",
        },
        headers=_headers(reviewer_token),
    )
    assert blocked_merge.status_code == 409, blocked_merge.text

    # Revoking the exclusive mandate removes the conflict; the same reviewed
    # identity decision may then be applied without rewriting either mandate.
    revoked = client.post(
        f"/api/v1/selling-authorizations/{exclusive_authorization_id}/revoke",
        json={
            "reason": "The principal releases the exclusive mandate before identity reconciliation."
        },
        headers=_headers(principal_token),
    )
    assert revoked.status_code == 200, revoked.text

    merge = client.post(
        f"/api/v1/vehicle-resolution-cases/{conflict_body['resolution_case_id']}/merge",
        json={
            "redirected_vehicle_id": vehicle_b,
            "canonical_vehicle_id": vehicle_a,
            "rationale": "The two records were inspected and confirmed to describe the same physical vehicle.",
        },
        headers=_headers(reviewer_token),
    )
    assert merge.status_code == 200, merge.text
    assert merge.json()["identity_status"] == "merged"

    # Historical vehicle IDs resolve to the same canonical identity. Therefore
    # a new exclusive mandate on the alias cannot bypass the existing
    # non-exclusive mandate, while another non-exclusive mandate may coexist.
    _create_selling_authorization(
        client,
        vehicle_a,
        seller_id,
        seller_token,
        principal_id,
        principal_token,
        reviewer_token,
        exclusive=False,
    )
    # The previously consented mandate still names the old vehicle ID. Its
    # evidence matches that original subject; activation must resolve the ID
    # to the canonical vehicle and reject the now-conflicting exclusivity.
    _activate_selling_authorization(
        client,
        pending_alias_authorization_id,
        pending_alias_assertion_id,
        reviewer_token,
        expected_status=409,
    )

    canonical = client.get(
        f"/api/v1/vehicle-identities/{vehicle_b}/canonical",
        headers=_headers(reviewer_token),
    )
    assert canonical.status_code == 200, canonical.text
    assert canonical.json()["canonical_vehicle_id"] == vehicle_a
    assert set(canonical.json()["canonical_alias_ids"]) == {vehicle_a, vehicle_b}

    with psycopg.connect(get_settings().database_url) as connection:
        resolved_ids = connection.execute(
            """
            SELECT identity.resolve_canonical_vehicle_id(%s),
                   identity.resolve_canonical_vehicle_id(%s)
            """,
            (vehicle_a, vehicle_b),
        ).fetchone()
    assert str(resolved_ids[0]) == vehicle_a
    assert str(resolved_ids[1]) == vehicle_a

    passport = client.get(
        f"/api/v1/vehicles/{vehicle_b}/passport",
        headers=_headers(reviewer_token),
    )
    assert passport.status_code == 200, passport.text
    assert passport.json()["vehicle"]["vehicle_id"] == vehicle_a
    assert {row["identifier_type"] for row in passport.json()["identifiers"]} >= {
        "vin",
        "chassis_number",
    }


def test_vehicle_merge_and_mandate_activation_are_serialized(api_client):
    client = api_client
    seller_id, seller_token = _actor(f"Concurrent merge seller {uuid4()}")
    principal_id, principal_token = _actor(f"Concurrent merge principal {uuid4()}")
    _, reviewer_token = _actor(f"Concurrent merge reviewer {uuid4()}", ["platform:verify"])

    vin = f"1HGCM82633A{uuid4().hex[:6].upper()}"
    chassis = f"CHASSIS{uuid4().hex[:8].upper()}"
    first = _intake(
        client,
        seller_token,
        [{"identifier_type": "vin", "issuing_authority": "Manufacturer", "value": vin}],
    )
    assert first.status_code == 201, first.text
    vehicle_a = first.json()["vehicle_id"]
    _verify_identifier(client, vehicle_a, seller_token, reviewer_token, "vin", vin)

    second = _intake(
        client,
        seller_token,
        [
            {
                "identifier_type": "chassis_number",
                "issuing_authority": "Manufacturer",
                "value": chassis,
            }
        ],
    )
    assert second.status_code == 201, second.text
    vehicle_b = second.json()["vehicle_id"]
    _verify_identifier(client, vehicle_b, seller_token, reviewer_token, "chassis_number", chassis)

    conflict = _intake(
        client,
        seller_token,
        [
            {"identifier_type": "vin", "issuing_authority": "Manufacturer", "value": vin},
            {
                "identifier_type": "chassis_number",
                "issuing_authority": "Manufacturer",
                "value": chassis,
            },
        ],
    )
    assert conflict.status_code == 201, conflict.text
    assert conflict.json()["resolution"] == "conflict"
    case_id = conflict.json()["resolution_case_id"]

    _create_selling_authorization(
        client,
        vehicle_a,
        seller_id,
        seller_token,
        principal_id,
        principal_token,
        reviewer_token,
        exclusive=True,
    )
    pending_authorization_id, evidence_assertion_id = _create_selling_authorization(
        client,
        vehicle_b,
        seller_id,
        seller_token,
        principal_id,
        principal_token,
        reviewer_token,
        exclusive=False,
        activate=False,
    )

    merge_payload = {
        "redirected_vehicle_id": vehicle_b,
        "canonical_vehicle_id": vehicle_a,
        "rationale": "Concurrent merge and activation must serialize on canonical identity.",
    }
    start = Barrier(2)

    def activate_alias():
        start.wait(timeout=10)
        return client.post(
            f"/api/v1/selling-authorizations/{pending_authorization_id}/activate",
            json={
                "evidence_assertion_id": evidence_assertion_id,
                "review_note": "The signed mandate evidence and principal consent were reviewed.",
            },
            headers=_headers(reviewer_token),
        )

    def merge_alias():
        start.wait(timeout=10)
        return client.post(
            f"/api/v1/vehicle-resolution-cases/{case_id}/merge",
            json=merge_payload,
            headers=_headers(reviewer_token),
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        activation_future = executor.submit(activate_alias)
        merge_future = executor.submit(merge_alias)
        activation_result = activation_future.result(timeout=30)
        merge_result = merge_future.result(timeout=30)

    # Exactly one operation wins. If activation wins, the merge trigger sees
    # the new active mandate and rejects; if merge wins, activation resolves
    # the alias to the canonical vehicle and rejects against the active mandate.
    assert {activation_result.status_code, merge_result.status_code} == {200, 409}, (
        activation_result.text,
        merge_result.text,
    )

    with psycopg.connect(get_settings().database_url) as connection:
        conflicting_pairs = connection.execute(
            """
            SELECT count(*)
              FROM ownership.selling_authorization first
              JOIN ownership.selling_authorization second
                ON second.authorization_id > first.authorization_id
             WHERE first.authorization_status = 'active'
               AND second.authorization_status = 'active'
               AND first.valid_during && second.valid_during
               AND (first.exclusive OR second.exclusive)
               AND identity.resolve_canonical_vehicle_id(first.vehicle_id)
                   = identity.resolve_canonical_vehicle_id(second.vehicle_id)
            """
        ).fetchone()[0]
    assert conflicting_pairs == 0

    canonical_b = client.get(
        f"/api/v1/vehicle-identities/{vehicle_b}/canonical",
        headers=_headers(reviewer_token),
    )
    assert canonical_b.status_code == 200, canonical_b.text
    if merge_result.status_code == 200:
        assert canonical_b.json()["canonical_vehicle_id"] == vehicle_a
    else:
        assert activation_result.status_code == 200
        assert canonical_b.json()["canonical_vehicle_id"] == vehicle_b


def test_vehicle_intake_rejects_invalid_vin_and_duplicate_normalized_identifiers(api_client):
    client = api_client
    _, token = _actor(f"Invalid intake submitter {uuid4()}")

    invalid_vin = _intake(
        client,
        token,
        [
            {
                "identifier_type": "vin",
                "issuing_authority": "Manufacturer",
                "value": "INVALIDVIN",
            }
        ],
    )
    assert invalid_vin.status_code == 422

    non_ascii_vin = _intake(
        client,
        token,
        [
            {
                "identifier_type": "vin",
                "issuing_authority": "Manufacturer",
                "value": "JTDBR32E72012345Ω",
            }
        ],
    )
    assert non_ascii_vin.status_code == 422

    normalized_duplicate = _intake(
        client,
        token,
        [
            {
                "identifier_type": "registration_plate",
                "issuing_authority": "Transport Registry",
                "jurisdiction_id": "00000000-0000-0000-0000-000000000001",
                "value": "AB-123",
            },
            {
                "identifier_type": "registration_plate",
                "issuing_authority": " transport registry ",
                "jurisdiction_id": "00000000-0000-0000-0000-000000000001",
                "value": "AB123",
            },
        ],
    )
    assert normalized_duplicate.status_code == 422


def test_database_rejects_direct_preverified_identifier_assignment(api_client):
    client = api_client
    submitter_id, submitter_token = _actor(f"Direct verification bypass submitter {uuid4()}")

    created = _intake(
        client,
        submitter_token,
        [
            {
                "identifier_type": "vin",
                "issuing_authority": "Manufacturer",
                "value": "2FTRX18W1XCA12345",
            }
        ],
    )
    assert created.status_code == 201, created.text
    vehicle_id = created.json()["vehicle_id"]
    assignment_id = _assignment_id(vehicle_id, "vin", "2FTRX18W1XCA12345")

    settings = get_settings()
    with psycopg.connect(settings.database_url) as connection:
        identifier_id = connection.execute(
            """
            SELECT identifier_id
              FROM identity.vehicle_identifier_assignment
             WHERE assignment_id = %s
            """,
            (assignment_id,),
        ).fetchone()[0]
        now = datetime.now(timezone.utc)
        try:
            with connection.transaction():
                connection.execute(
                    """
                    INSERT INTO identity.vehicle_identifier_assignment
                        (identifier_id, vehicle_id, verification_status,
                         valid_during, recorded_during, assigned_by, verified_by, verified_at)
                    VALUES (%s, %s, 'verified',
                            tstzrange(%s, NULL, '[)'), tstzrange(%s, NULL, '[)'),
                            %s, %s, %s)
                    """,
                    (
                        identifier_id,
                        vehicle_id,
                        now,
                        now,
                        submitter_id,
                        submitter_id,
                        now,
                    ),
                )
        except psycopg.errors.CheckViolation:
            pass
        else:
            raise AssertionError("Verified identifier assignments must use the evidence-backed API.")


def test_unrelated_participant_cannot_add_identifiers_or_claims_to_vehicle(api_client):
    client = api_client
    _, submitter_token = _actor(f"Vehicle owner contributor {uuid4()}")
    _, unrelated_token = _actor(f"Unrelated participant {uuid4()}")
    created = client.post(
        "/api/v1/vehicles",
        json={"input_channel": "manual", "raw_payload": {"purpose": "access-control test"}},
        headers=_headers(submitter_token),
    )
    assert created.status_code == 201, created.text
    vehicle_id = created.json()["vehicle_id"]

    identifier = client.post(
        f"/api/v1/vehicles/{vehicle_id}/identifiers",
        json={
            "identifier_type": "vin",
            "issuing_authority": "Manufacturer",
            "value": "1FTFW1E50MFA12345",
        },
        headers=_headers(unrelated_token),
    )
    assert identifier.status_code == 403

    claim = client.post(
        f"/api/v1/vehicles/{vehicle_id}/claims",
        json={
            "predicate_code": "vehicle.exterior_color",
            "value": "red",
            "source_display_name": "Unrelated observation",
        },
        headers=_headers(unrelated_token),
    )
    assert claim.status_code == 403
