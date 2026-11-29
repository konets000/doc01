from datetime import datetime, timedelta, timezone
from uuid import uuid4

import psycopg

from autotrade.config import get_settings
from autotrade.dev_actor import create_dev_actor


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _actor(name: str) -> tuple[str, str]:
    return create_dev_actor(name)


def _vehicle(client, token: str) -> str:
    response = client.post(
        "/api/v1/vehicles",
        json={"input_channel": "manual", "raw_payload": {"purpose": "passport privacy test"}},
        headers=_headers(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["vehicle_id"]


def _claim(client, vehicle_id: str, token: str, predicate: str, value, source: str) -> str:
    response = client.post(
        f"/api/v1/vehicles/{vehicle_id}/claims",
        json={
            "predicate_code": predicate,
            "value": value,
            "unit_code": "km" if predicate == "vehicle.mileage" else None,
            "source_display_name": source,
        },
        headers=_headers(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["assertion_id"]


def test_contributor_passport_is_limited_to_own_safe_claims_and_revocable(api_client):
    client = api_client
    contributor_id, contributor_token = _actor(f"Contributor {uuid4()}")
    other_id, _ = _actor(f"Other contributor {uuid4()}")
    vehicle_id = _vehicle(client, contributor_token)

    own_mileage = _claim(
        client, vehicle_id, contributor_token, "vehicle.mileage", 38120, "Contributor mileage note"
    )
    registration_claim = _claim(
        client, vehicle_id, contributor_token,
        "vehicle.registration_number", "ABCD12", "Private registration declaration"
    )
    # Simulate an imported third-party assertion: it belongs to the same vehicle,
    # but the contributor is not authorized to create or read it.
    settings = get_settings()
    with psycopg.connect(settings.database_url) as connection:
        source_id = connection.execute(
            """
            INSERT INTO evidence.source (source_type, display_name, source_entity_id)
            VALUES ('participant_statement', 'Other participant observation', %s)
            RETURNING source_id
            """,
            (other_id,),
        ).fetchone()[0]
        other_claim = connection.execute(
            """
            INSERT INTO evidence.assertion
                (subject_entity_id, predicate_code, value_json, source_id,
                 epistemic_status, valid_during, recorded_during, created_by)
            VALUES (
                %s, 'vehicle.exterior_color', to_jsonb(%s::TEXT), %s,
                'claimed', tstzrange(clock_timestamp(), NULL, '[)'),
                tstzrange(clock_timestamp(), NULL, '[)'), %s
            )
            RETURNING assertion_id
            """,
            (vehicle_id, "blue", source_id, other_id),
        ).fetchone()[0]
        other_claim = str(other_claim)

    # Only a current contributor grant permits the submitter's limited passport view.
    passport = client.get(
        f"/api/v1/vehicles/{vehicle_id}/passport",
        headers=_headers(contributor_token),
    )
    assert passport.status_code == 200, passport.text
    assert passport.json()["access"]["level"] == "contributor"
    assert passport.json()["access"]["ownership_details"] is False
    assert passport.json()["ownership_interests"] == []

    assertions = passport.json()["assertions"]
    assert {row["assertion_id"] for row in assertions} == {own_mileage, registration_claim}
    assert other_claim not in {row["assertion_id"] for row in assertions}

    mileage = next(row for row in assertions if row["assertion_id"] == own_mileage)
    assert mileage["value_json"] == 38120
    assert mileage["source_name"] is None

    registration = next(row for row in assertions if row["predicate_code"] == "vehicle.registration_number")
    assert registration["value_json"] is None

    with psycopg.connect(settings.database_url) as connection:
        grant = connection.execute(
            """
            SELECT access_grant_id
              FROM identity.vehicle_access_grant
             WHERE vehicle_id = %s
               AND participant_id = %s
               AND access_level = 'contributor'
               AND access_status = 'active'
            """,
            (vehicle_id, contributor_id),
        ).fetchone()
        assert grant is not None

        now = datetime.now(timezone.utc)
        try:
            with connection.transaction():
                connection.execute(
                    """
                    UPDATE identity.vehicle_access_grant
                       SET valid_during = tstzrange(%s, NULL, '[)')
                     WHERE access_grant_id = %s
                    """,
                    (now, grant[0]),
                )
        except psycopg.errors.ObjectNotInPrerequisiteState:
            pass
        else:
            raise AssertionError("Contributor grant scope must be immutable after creation.")

        connection.execute(
            """
            UPDATE identity.vehicle_access_grant
               SET access_status = 'revoked',
                   revoked_at = %s,
                   revoked_by = %s,
                   revocation_reason = %s
             WHERE access_grant_id = %s
            """,
            (now, contributor_id, "Contributor access is no longer required.", grant[0]),
        )

        events = connection.execute(
            """
            SELECT event_type
              FROM events.domain_event
             WHERE aggregate_id = %s
               AND event_type IN (
                   'identity.vehicle_access_grant.created',
                   'identity.vehicle_access_grant.revoked',
                   'vehicle.passport.accessed'
               )
            """,
            (vehicle_id,),
        ).fetchall()
        event_types = {row[0] for row in events}
        assert "identity.vehicle_access_grant.created" in event_types
        assert "identity.vehicle_access_grant.revoked" in event_types
        assert "vehicle.passport.accessed" in event_types

    revoked_passport = client.get(
        f"/api/v1/vehicles/{vehicle_id}/passport",
        headers=_headers(contributor_token),
    )
    assert revoked_passport.status_code == 403


def test_unverified_or_expired_ownership_rows_do_not_grant_passport_access(api_client):
    client = api_client
    _, submitter_token = _actor(f"Vehicle submitter {uuid4()}")
    outsider_id, outsider_token = _actor(f"Unrelated claimed owner {uuid4()}")
    vehicle_id = _vehicle(client, submitter_token)

    now = datetime.now(timezone.utc)
    past_start = now - timedelta(days=4)
    past_end = now - timedelta(days=3)

    settings = get_settings()
    with psycopg.connect(settings.database_url) as connection:
        connection.execute(
            """
            INSERT INTO ownership.ownership_interest
                (vehicle_id, participant_id, interest_type, epistemic_status,
                 valid_during, recorded_during, created_by)
            VALUES
                (%s, %s, 'legal', 'claimed',
                 tstzrange(%s, NULL, '[)'), tstzrange(%s, NULL, '[)'), %s),
                (%s, %s, 'legal', 'verified',
                 tstzrange(%s, %s, '[)'), tstzrange(%s, NULL, '[)'), %s)
            """,
            (
                vehicle_id, outsider_id, now, now, outsider_id,
                vehicle_id, outsider_id, past_start, past_end, now, outsider_id,
            ),
        )

    denied = client.get(
        f"/api/v1/vehicles/{vehicle_id}/passport",
        headers=_headers(outsider_token),
    )
    assert denied.status_code == 403

    # The vehicle creator has a separate contributor permission, but the unrelated
    # claimant does not gain access from a current unverified claim or old verified interest.
    submitter_passport = client.get(
        f"/api/v1/vehicles/{vehicle_id}/passport",
        headers=_headers(submitter_token),
    )
    assert submitter_passport.status_code == 200
    assert submitter_passport.json()["access"]["level"] == "contributor"


def test_contributor_can_revoke_own_vehicle_access_grant(api_client):
    client = api_client
    contributor_id, contributor_token = _actor(f"Self-revoking contributor {uuid4()}")
    vehicle_id = _vehicle(client, contributor_token)

    settings = get_settings()
    with psycopg.connect(settings.database_url) as connection:
        grant = connection.execute(
            """
            SELECT access_grant_id
              FROM identity.vehicle_access_grant
             WHERE vehicle_id = %s
               AND participant_id = %s
               AND access_status = 'active'
            """,
            (vehicle_id, contributor_id),
        ).fetchone()
    assert grant is not None

    _, unrelated_token = _actor(f"Unrelated access revoker {uuid4()}")
    unauthorized_revoke = client.post(
        f"/api/v1/vehicles/{vehicle_id}/access-grants/{grant[0]}/revoke",
        json={"reason": "Attempted unauthorized access revocation."},
        headers=_headers(unrelated_token),
    )
    assert unauthorized_revoke.status_code == 403

    response = client.post(
        f"/api/v1/vehicles/{vehicle_id}/access-grants/{grant[0]}/revoke",
        json={"reason": "I no longer need access to this intake."},
        headers=_headers(contributor_token),
    )
    assert response.status_code == 200, response.text

    denied = client.get(
        f"/api/v1/vehicles/{vehicle_id}/passport",
        headers=_headers(contributor_token),
    )
    assert denied.status_code == 403
