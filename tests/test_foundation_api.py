from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg

from autotrade.config import get_settings
from autotrade.dev_actor import create_dev_actor


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _actor(name: str, roles: list[str] | None = None) -> tuple[str, str]:
    participant_id, token = create_dev_actor(name, roles or [])
    return participant_id, token


def test_catalog_vehicle_evidence_authority_and_inventory_flow(api_client):
    client = api_client
    seller_id, seller_token = _actor(f"Seller {uuid4()}")
    principal_id, principal_token = _actor(f"Principal {uuid4()}")
    reviewer_id, reviewer_token = _actor(f"Reviewer {uuid4()}", ["platform:verify"])
    _, catalog_steward_token = _actor(
        f"Catalog steward {uuid4()}", ["platform:catalog_admin"]
    )
    _, outsider_token = _actor(f"Outsider {uuid4()}")

    jurisdictions = client.get("/api/v1/reference/jurisdictions").json()
    chile = next(row for row in jurisdictions if row["country_code"] == "CL")

    manufacturer_payload = {
        "legal_name": f"Test Motor Company {uuid4()}",
        "country_of_origin": "JP",
    }
    denied_catalog_write = client.post(
        "/api/v1/catalog/manufacturers",
        json=manufacturer_payload,
        headers=_headers(seller_token),
    )
    assert denied_catalog_write.status_code == 403, denied_catalog_write.text

    manufacturer = client.post(
        "/api/v1/catalog/manufacturers",
        json=manufacturer_payload,
        headers=_headers(catalog_steward_token),
    )
    assert manufacturer.status_code == 201, manufacturer.text
    manufacturer_id = manufacturer.json()["manufacturer_id"]

    brand = client.post(
        "/api/v1/catalog/brands",
        json={
            "brand_name": f"Test Brand {uuid4()}",
            "manufacturer_id": manufacturer_id,
            "relationship_type": "manufactured_by",
        },
        headers=_headers(catalog_steward_token),
    )
    assert brand.status_code == 201, brand.text

    concept = client.post(
        "/api/v1/catalog/vehicle-concepts",
        json={
            "brand_id": brand.json()["brand_id"],
            "concept_name": "Example Sedan",
            "vehicle_category": "sedan",
        },
        headers=_headers(catalog_steward_token),
    )
    assert concept.status_code == 201, concept.text

    generation = client.post(
        f"/api/v1/catalog/vehicle-concepts/{concept.json()['vehicle_concept_id']}/generations",
        json={
            "generation_code": "G1",
            "generation_name": "First generation",
            "first_model_year": 2020,
            "last_model_year": 2025,
        },
        headers=_headers(catalog_steward_token),
    )
    assert generation.status_code == 201, generation.text

    specification = client.post(
        f"/api/v1/catalog/generations/{generation.json()['generation_id']}/specifications",
        json={
            "jurisdiction_id": chile["jurisdiction_id"],
            "model_year": 2022,
            "variant_code": "2.0",
            "display_name": "Example Sedan 2.0 — Chile 2022",
        },
        headers=_headers(catalog_steward_token),
    )
    assert specification.status_code == 201, specification.text

    listed_brands = client.get("/api/v1/catalog/brands")
    assert listed_brands.status_code == 200
    assert any(row["brand_id"] == brand.json()["brand_id"] for row in listed_brands.json())

    listed_aliases = client.get(
        f"/api/v1/catalog/vehicle-concepts/{concept.json()['vehicle_concept_id']}/aliases"
    )
    assert listed_aliases.status_code == 200
    assert listed_aliases.json() == []

    listed_generations = client.get(
        f"/api/v1/catalog/vehicle-concepts/{concept.json()['vehicle_concept_id']}/generations"
    )
    assert listed_generations.status_code == 200
    assert any(row["generation_id"] == generation.json()["generation_id"] for row in listed_generations.json())

    listed_specifications = client.get(
        f"/api/v1/catalog/generations/{generation.json()['generation_id']}/specifications",
        params={"jurisdiction_id": chile["jurisdiction_id"], "model_year": 2022},
    )
    assert listed_specifications.status_code == 200
    assert any(
        row["specification_id"] == specification.json()["specification_id"]
        for row in listed_specifications.json()
    )

    unfiltered_specifications = client.get(
        f"/api/v1/catalog/generations/{generation.json()['generation_id']}/specifications"
    )
    assert unfiltered_specifications.status_code == 200
    assert any(
        row["specification_id"] == specification.json()["specification_id"]
        for row in unfiltered_specifications.json()
    )

    catalog_attributes = client.get("/api/v1/catalog/attributes")
    assert catalog_attributes.status_code == 200
    assert any(row["attribute_code"] == "engine.displacement" for row in catalog_attributes.json())

    specification_attributes = client.get(
        f"/api/v1/catalog/specifications/{specification.json()['specification_id']}/attributes"
    )
    assert specification_attributes.status_code == 200
    assert specification_attributes.json() == []

    specification_powertrains = client.get(
        f"/api/v1/catalog/specifications/{specification.json()['specification_id']}/powertrains"
    )
    assert specification_powertrains.status_code == 200
    assert specification_powertrains.json() == []

    vehicle = client.post(
        "/api/v1/vehicles",
        json={
            "input_channel": "manual",
            "raw_payload": {"seller_note": "Initial intake record"},
            "specification_id": specification.json()["specification_id"],
        },
        headers=_headers(seller_token),
    )
    assert vehicle.status_code == 201, vehicle.text
    vehicle_id = vehicle.json()["vehicle_id"]
    assert vehicle.json()["identity_status"] == "provisional"

    identifier = client.post(
        f"/api/v1/vehicles/{vehicle_id}/identifiers",
        json={
            "identifier_type": "vin",
            "issuing_authority": "manufacturer",
            "jurisdiction_id": chile["jurisdiction_id"],
            "value": "JTDBR32E720123456",
        },
        headers=_headers(seller_token),
    )
    assert identifier.status_code == 201, identifier.text
    assert identifier.json()["verification_status"] == "unverified"

    invalid_claim = client.post(
        f"/api/v1/vehicles/{vehicle_id}/claims",
        json={
            "predicate_code": "vehicle.mileage",
            "value": "unknown miles",
            "unit_code": "km",
        },
        headers=_headers(seller_token),
    )
    assert invalid_claim.status_code == 422, invalid_claim.text

    mileage_claim = client.post(
        f"/api/v1/vehicles/{vehicle_id}/claims",
        json={
            "predicate_code": "vehicle.mileage",
            "value": 42112,
            "unit_code": "km",
            "source_display_name": "Seller declaration",
        },
        headers=_headers(seller_token),
    )
    assert mileage_claim.status_code == 201, mileage_claim.text
    assert mileage_claim.json()["epistemic_status"] == "claimed"

    authority_claim = client.post(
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
    assert authority_claim.status_code == 201, authority_claim.text
    assertion_id = authority_claim.json()["assertion_id"]

    evidence_upload = client.post(
        f"/api/v1/vehicles/{vehicle_id}/assertions/{assertion_id}/evidence",
        data={
            "title": "Signed vehicle selling mandate",
            "artifact_type": "document",
            "confidentiality": "restricted",
        },
        files={
            "file": (
                "../../signed-mandate.pdf",
                b"%PDF-1.7\\nDOC01 integration evidence\\n",
                "application/pdf",
            )
        },
        headers=_headers(seller_token),
    )
    assert evidence_upload.status_code == 201, evidence_upload.text
    evidence_record = evidence_upload.json()
    assert evidence_record["lifecycle_status"] == "available"
    assert evidence_record["download_available"] is True

    evidence_download = client.get(
        f"/api/v1/evidence/{evidence_record['artifact_id']}/download",
        headers=_headers(seller_token),
    )
    assert evidence_download.status_code == 200
    assert evidence_download.content.startswith(b"%PDF-1.7")
    assert evidence_download.headers["content-type"] == "application/octet-stream"
    assert evidence_download.headers["x-content-type-options"] == "nosniff"
    assert "signed-mandate.pdf" in evidence_download.headers["content-disposition"]

    outsider_evidence = client.get(
        f"/api/v1/evidence/{evidence_record['artifact_id']}/download",
        headers=_headers(outsider_token),
    )
    assert outsider_evidence.status_code == 403

    unauthorized_review = client.post(
        f"/api/v1/assertions/{assertion_id}/verify",
        json={"outcome": "confirmed", "notes": "Reviewed signed authority document."},
        headers=_headers(seller_token),
    )
    assert unauthorized_review.status_code == 403

    reviewed = client.post(
        f"/api/v1/assertions/{assertion_id}/verify",
        json={"outcome": "confirmed", "notes": "Reviewed signed authority document."},
        headers=_headers(reviewer_token),
    )
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["epistemic_status"] == "verified"

    authorization = client.post(
        f"/api/v1/vehicles/{vehicle_id}/selling-authorizations",
        json={
            "principal_party_id": principal_id,
            "permissions": ["advertise", "negotiate"],
            "exclusive": True,
        },
        headers=_headers(seller_token),
    )
    assert authorization.status_code == 201, authorization.text
    authorization_id = authorization.json()["authorization_id"]
    assert authorization.json()["authorization_status"] == "pending_review"

    inventory_body = {
        "vehicle_id": vehicle_id,
        "authorization_id": authorization_id,
        "position_type": "consignment",
    }
    premature_inventory = client.post(
        "/api/v1/inventory/positions",
        json=inventory_body,
        headers=_headers(seller_token),
    )
    assert premature_inventory.status_code == 409

    blocked_activation = client.post(
        f"/api/v1/selling-authorizations/{authorization_id}/activate",
        json={"evidence_assertion_id": assertion_id, "review_note": "Independent evidence reviewed."},
        headers=_headers(reviewer_token),
    )
    assert blocked_activation.status_code == 422

    principal_decision = client.post(
        f"/api/v1/selling-authorizations/{authorization_id}/respond",
        json={"decision": "accepted", "note": "I approve this specific selling mandate."},
        headers=_headers(principal_token),
    )
    assert principal_decision.status_code == 200, principal_decision.text
    assert principal_decision.json()["principal_consent"] == "accepted"

    settings = get_settings()
    with psycopg.connect(settings.database_url) as connection:
        try:
            with connection.transaction():
                connection.execute(
                    """
                    UPDATE ownership.selling_authorization
                       SET permissions = ARRAY['advertise']::TEXT[]
                     WHERE authorization_id = %s
                    """,
                    (authorization_id,),
                )
        except psycopg.errors.ObjectNotInPrerequisiteState:
            pass
        else:
            raise AssertionError("Mandate terms must be immutable after principal consent.")

    activated = client.post(
        f"/api/v1/selling-authorizations/{authorization_id}/activate",
        json={
            "evidence_assertion_id": assertion_id,
            "review_note": "Principal and agent mandate verified.",
        },
        headers=_headers(reviewer_token),
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["authorization_status"] == "active"

    inventory = client.post(
        "/api/v1/inventory/positions",
        json=inventory_body,
        headers=_headers(seller_token),
    )
    assert inventory.status_code == 201, inventory.text
    assert inventory.json()["availability_status"] == "available"
    first_position_id = inventory.json()["inventory_position_id"]

    duplicate_position = client.post(
        "/api/v1/inventory/positions",
        json=inventory_body,
        headers=_headers(seller_token),
    )
    assert duplicate_position.status_code == 409, duplicate_position.text
    assert "already has a non-closed inventory position" in duplicate_position.json()["detail"]

    closed_first_position = client.post(
        f"/api/v1/inventory/positions/{first_position_id}/transition",
        json={
            "target_status": "closed",
            "reason": "Close the original position before replacing its operational record.",
        },
        headers=_headers(seller_token),
    )
    assert closed_first_position.status_code == 200, closed_first_position.text

    # Closing is terminal and releases the authorization's single live-position slot.
    inventory = client.post(
        "/api/v1/inventory/positions",
        json=inventory_body,
        headers=_headers(seller_token),
    )
    assert inventory.status_code == 201, inventory.text
    position_id = inventory.json()["inventory_position_id"]
    assert position_id != first_position_id

    duplicate_after_replacement = client.post(
        "/api/v1/inventory/positions",
        json=inventory_body,
        headers=_headers(seller_token),
    )
    assert duplicate_after_replacement.status_code == 409, duplicate_after_replacement.text

    my_positions = client.get("/api/v1/inventory/positions", headers=_headers(seller_token))
    assert my_positions.status_code == 200
    position_row = next(
        row for row in my_positions.json()
        if row["inventory_position_id"] == position_id
    )
    first_position_row = next(
        row for row in my_positions.json()
        if row["inventory_position_id"] == first_position_id
    )
    assert first_position_row["position_status"] == "closed"
    assert position_row["advertising_eligible"] is True

    cost_payload = {
        "cost_category": "inspection",
        "amount_minor": 125000,
        "currency_code": "CLP",
        "incurred_at": "2026-11-29T10:30:00Z",
        "paid_by": seller_id,
        "payment_status": "paid",
    }
    denied_cost_read = client.get(
        f"/api/v1/inventory/positions/{position_id}/costs",
        headers=_headers(outsider_token),
    )
    assert denied_cost_read.status_code == 403

    recorded_cost = client.post(
        f"/api/v1/inventory/positions/{position_id}/costs",
        json=cost_payload,
        headers=_headers(seller_token),
    )
    assert recorded_cost.status_code == 201, recorded_cost.text
    cost_id = recorded_cost.json()["inventory_cost_id"]

    cost_history = client.get(
        f"/api/v1/inventory/positions/{position_id}/costs",
        headers=_headers(seller_token),
    )
    assert cost_history.status_code == 200
    assert len(cost_history.json()) == 1
    assert cost_history.json()[0]["amount_minor"] == 125000
    assert cost_history.json()[0]["is_current"] is True

    corrected_cost = client.post(
        f"/api/v1/inventory/costs/{cost_id}/corrections",
        json={
            **cost_payload,
            "amount_minor": 135000,
            "reason": "Corrected amount from the inspection receipt.",
        },
        headers=_headers(seller_token),
    )
    assert corrected_cost.status_code == 201, corrected_cost.text
    corrected_cost_id = corrected_cost.json()["inventory_cost_id"]

    corrected_history = client.get(
        f"/api/v1/inventory/positions/{position_id}/costs",
        headers=_headers(seller_token),
    )
    assert corrected_history.status_code == 200
    assert len(corrected_history.json()) == 2
    original_cost = next(row for row in corrected_history.json() if row["inventory_cost_id"] == cost_id)
    latest_cost = next(
        row for row in corrected_history.json()
        if row["inventory_cost_id"] == corrected_cost_id
    )
    assert original_cost["amount_minor"] == 125000
    assert original_cost["is_current"] is False
    assert original_cost["superseded_by"] == corrected_cost_id
    assert latest_cost["amount_minor"] == 135000
    assert latest_cost["supersedes_inventory_cost_id"] == cost_id
    assert latest_cost["correction_reason"] == "Corrected amount from the inspection receipt."
    assert latest_cost["is_current"] is True
    assert original_cost["created_by"] == seller_id
    assert latest_cost["created_by"] == seller_id

    duplicate_correction = client.post(
        f"/api/v1/inventory/costs/{cost_id}/corrections",
        json={
            **cost_payload,
            "amount_minor": 140000,
            "reason": "Attempt to correct a superseded entry.",
        },
        headers=_headers(seller_token),
    )
    assert duplicate_correction.status_code == 409


    denied_position_transition = client.post(
        f"/api/v1/inventory/positions/{position_id}/transition",
        json={"target_status": "suspended", "reason": "Unrelated actor cannot change stock."},
        headers=_headers(outsider_token),
    )
    assert denied_position_transition.status_code == 403

    suspended = client.post(
        f"/api/v1/inventory/positions/{position_id}/transition",
        json={"target_status": "suspended", "reason": "Seller temporarily suspends this vehicle."},
        headers=_headers(seller_token),
    )
    assert suspended.status_code == 200, suspended.text
    suspended_row = client.get(
        "/api/v1/inventory/positions", headers=_headers(seller_token)
    ).json()[0]
    assert suspended_row["position_status"] == "suspended"
    assert suspended_row["availability_status"] == "temporarily_unavailable"
    assert suspended_row["advertising_eligible"] is False

    duplicate_while_suspended = client.post(
        "/api/v1/inventory/positions",
        json=inventory_body,
        headers=_headers(seller_token),
    )
    assert duplicate_while_suspended.status_code == 409, duplicate_while_suspended.text

    disputed = client.post(
        f"/api/v1/inventory/positions/{position_id}/transition",
        json={
            "target_status": "disputed",
            "reason": "A seller dispute is being reviewed by the platform.",
        },
        headers=_headers(seller_token),
    )
    assert disputed.status_code == 200, disputed.text
    duplicate_while_disputed = client.post(
        "/api/v1/inventory/positions",
        json=inventory_body,
        headers=_headers(seller_token),
    )
    assert duplicate_while_disputed.status_code == 409, duplicate_while_disputed.text

    resolved_dispute = client.post(
        f"/api/v1/inventory/positions/{position_id}/transition",
        json={
            "target_status": "suspended",
            "reason": "The review is complete and the position remains suspended.",
        },
        headers=_headers(seller_token),
    )
    assert resolved_dispute.status_code == 200, resolved_dispute.text

    unavailable_reopen = client.post(
        f"/api/v1/inventory/positions/{position_id}/availability",
        json={
            "availability_status": "available",
            "reason": "Attempt before reopening position.",
        },
        headers=_headers(seller_token),
    )
    assert unavailable_reopen.status_code == 409

    reopened = client.post(
        f"/api/v1/inventory/positions/{position_id}/transition",
        json={"target_status": "open", "reason": "Seller reopens the stock position."},
        headers=_headers(seller_token),
    )
    assert reopened.status_code == 200, reopened.text
    still_unavailable = client.get(
        "/api/v1/inventory/positions", headers=_headers(seller_token)
    ).json()[0]
    assert still_unavailable["position_status"] == "open"
    assert still_unavailable["availability_status"] == "temporarily_unavailable"
    assert still_unavailable["advertising_eligible"] is False

    available_again = client.post(
        f"/api/v1/inventory/positions/{position_id}/availability",
        json={
            "availability_status": "available",
            "reason": "Vehicle was prepared and is ready for sale.",
        },
        headers=_headers(seller_token),
    )
    assert available_again.status_code == 200, available_again.text
    eligible_again = client.get(
        "/api/v1/inventory/positions", headers=_headers(seller_token)
    ).json()[0]
    assert eligible_again["advertising_eligible"] is True

    passport = client.get(f"/api/v1/vehicles/{vehicle_id}/passport", headers=_headers(seller_token))
    assert passport.status_code == 200, passport.text
    assert passport.json()["vehicle"]["identity_status"] == "provisional"
    assert len(passport.json()["assertions"]) == 2
    assert passport.json()["identifiers"][0]["masked_value"].endswith("3456")
    assert passport.json()["configuration_assessments"][0]["assessment_status"] == "reported"

    denied_passport = client.get(
        f"/api/v1/vehicles/{vehicle_id}/passport",
        headers=_headers(outsider_token),
    )
    assert denied_passport.status_code == 403

    revoked = client.post(
        f"/api/v1/selling-authorizations/{authorization_id}/revoke",
        json={"reason": "Principal withdraws this selling mandate."},
        headers=_headers(principal_token),
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["authorization_status"] == "revoked"

    after_revocation = client.get(
        "/api/v1/inventory/positions", headers=_headers(seller_token)
    )
    assert after_revocation.status_code == 200
    revoked_position = next(
        row for row in after_revocation.json()
        if row["inventory_position_id"] == position_id
    )
    assert revoked_position["position_status"] == "suspended"
    assert revoked_position["availability_status"] == "temporarily_unavailable"
    assert revoked_position["advertising_eligible"] is False
    assert revoked_position["advertising_ineligibility_reason"] == "position_suspended"

    blocked_reopen = client.post(
        f"/api/v1/inventory/positions/{position_id}/transition",
        json={"target_status": "open", "reason": "Try to reopen revoked mandate stock."},
        headers=_headers(seller_token),
    )
    assert blocked_reopen.status_code == 409

    blocked_new_position = client.post(
        "/api/v1/inventory/positions",
        json=inventory_body,
        headers=_headers(seller_token),
    )
    assert blocked_new_position.status_code == 409

    # Create two overlapping, principal-consented mandates, then activate
    # them concurrently through independent PostgreSQL connections.
    concurrent_authorization_ids = []
    for _ in range(2):
        pending = client.post(
            f"/api/v1/vehicles/{vehicle_id}/selling-authorizations",
            json={
                "principal_party_id": principal_id,
                "permissions": ["advertise", "negotiate"],
                "exclusive": True,
            },
            headers=_headers(seller_token),
        )
        assert pending.status_code == 201, pending.text
        pending_id = pending.json()["authorization_id"]
        consent = client.post(
            f"/api/v1/selling-authorizations/{pending_id}/respond",
            json={
                "decision": "accepted",
                "note": "I approve this concurrent mandate request.",
            },
            headers=_headers(principal_token),
        )
        assert consent.status_code == 200, consent.text
        concurrent_authorization_ids.append(pending_id)

    settings = get_settings()
    activation_barrier = Barrier(2)

    def activate_directly(authorization_to_activate: str) -> str:
        try:
            with psycopg.connect(settings.database_url) as connection:
                with connection.transaction():
                    connection.execute(
                        """
                        SELECT set_config('doc01.actor_id', %s, TRUE),
                               set_config('doc01.status_reason', %s, TRUE)
                        """,
                        (reviewer_id, "Concurrent activation regression test."),
                    )
                    activation_barrier.wait(timeout=15)
                    connection.execute(
                        """
                        UPDATE ownership.selling_authorization
                           SET authorization_status = 'active',
                               evidence_assertion_id = %s,
                               reviewed_by = %s,
                               reviewed_at = clock_timestamp(),
                               review_note = %s
                         WHERE authorization_id = %s
                        """,
                        (
                            assertion_id,
                            reviewer_id,
                            "Concurrent activation regression test.",
                            authorization_to_activate,
                        ),
                    )
            return "active"
        except psycopg.errors.CheckViolation:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(activate_directly, concurrent_authorization_ids))

    assert sorted(outcomes) == ["active", "conflict"]

    with psycopg.connect(settings.database_url) as connection:
        concurrent_states = connection.execute(
            """
            SELECT authorization_status, count(*)
              FROM ownership.selling_authorization
             WHERE authorization_id = ANY(%s::UUID[])
             GROUP BY authorization_status
            """,
            (concurrent_authorization_ids,),
        ).fetchall()
    assert {row[0]: row[1] for row in concurrent_states} == {
        "active": 1,
        "pending_review": 1,
    }

    settings = get_settings()
    with psycopg.connect(settings.database_url) as connection:
        assertion_history = connection.execute(
            """
            SELECT changed_by, change_reason
              FROM evidence.assertion_status_history
             WHERE assertion_id = %s
               AND new_status = 'verified'
            """,
            (assertion_id,),
        ).fetchone()
        assert assertion_history is not None
        assert str(assertion_history[0]) == reviewer_id
        assert assertion_history[1] == "Reviewed signed authority document."

        authorization_history = connection.execute(
            """
            SELECT changed_by, change_reason
              FROM ownership.selling_authorization_status_history
             WHERE authorization_id = %s AND new_status = 'active'
            """,
            (authorization_id,),
        ).fetchone()
        assert authorization_history is not None
        assert str(authorization_history[0]) == reviewer_id
        assert authorization_history[1] == "Principal and agent mandate verified."

        revoked_authorization_history = connection.execute(
            """
            SELECT changed_by, change_reason
              FROM ownership.selling_authorization_status_history
             WHERE authorization_id = %s AND new_status = 'revoked'
            """,
            (authorization_id,),
        ).fetchone()
        assert revoked_authorization_history is not None
        assert str(revoked_authorization_history[0]) == principal_id
        assert revoked_authorization_history[1] == "Principal withdraws this selling mandate."

        position_history = connection.execute(
            """
            SELECT previous_status, new_status, changed_by, change_reason
              FROM inventory.position_status_history
             WHERE inventory_position_id = %s
             ORDER BY recorded_at
            """,
            (position_id,),
        ).fetchall()
        assert [(row[0], row[1]) for row in position_history] == [
            ("open", "suspended"),
            ("suspended", "disputed"),
            ("disputed", "suspended"),
            ("suspended", "open"),
            ("open", "suspended"),
        ]
        assert str(position_history[-1][2]) == principal_id
        assert position_history[-1][3] == "Principal withdraws this selling mandate."

        availability_history = connection.execute(
            """
            SELECT previous_status, new_status
              FROM inventory.availability_transition_history
             WHERE inventory_position_id = %s
             ORDER BY recorded_at
            """,
            (position_id,),
        ).fetchall()
        assert [(row[0], row[1]) for row in availability_history] == [
            ("available", "temporarily_unavailable"),
            ("temporarily_unavailable", "available"),
            ("available", "temporarily_unavailable"),
        ]

        try:
            with connection.transaction():
                connection.execute(
                    """
                    UPDATE inventory.position_status_history
                       SET change_reason = 'tampered'
                     WHERE inventory_position_id = %s
                    """,
                    (position_id,),
                )
        except psycopg.errors.ObjectNotInPrerequisiteState:
            pass
        else:
            raise AssertionError("Inventory position transition history must be immutable.")

        try:
            with connection.transaction():
                connection.execute(
                    """
                    UPDATE inventory.inventory_cost
                       SET amount_minor = amount_minor + 1
                     WHERE inventory_cost_id = %s
                    """,
                    (cost_id,),
                )
        except psycopg.errors.ObjectNotInPrerequisiteState:
            pass
        else:
            raise AssertionError("Inventory cost records must be immutable; corrections append a new row.")

        try:
            with connection.transaction():
                connection.execute(
                    """
                    DELETE FROM inventory.inventory_cost
                     WHERE inventory_cost_id = %s
                    """,
                    (cost_id,),
                )
        except psycopg.errors.ObjectNotInPrerequisiteState:
            pass
        else:
            raise AssertionError("Inventory cost records must not be deletable.")

        try:
            with connection.transaction():
                connection.execute(
                    """
                    UPDATE events.domain_event
                       SET event_type = 'tampered'
                     WHERE aggregate_id = %s
                    """,
                    (vehicle_id,),
                )
        except psycopg.errors.ObjectNotInPrerequisiteState:
            pass
        else:
            raise AssertionError("Domain event rows must be immutable.")


def test_authentication_and_reference_data(api_client):
    assert api_client.get("/health/live").json() == {"status": "alive"}
    ready = api_client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["migrations_applied"] >= 16

    assert api_client.get("/api/v1/reference/currencies").status_code == 200
    assert api_client.get("/api/v1/catalog/manufacturers").status_code == 200

    unauthorized = api_client.get("/api/v1/inventory/positions")
    assert unauthorized.status_code == 401

    invalid = api_client.get(
        "/api/v1/inventory/positions",
        headers={"Authorization": "Bearer not-a-jwt"},
    )
    assert invalid.status_code == 401
