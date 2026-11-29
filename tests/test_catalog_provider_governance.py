from __future__ import annotations

from uuid import uuid4

import psycopg
from psycopg.errors import ObjectNotInPrerequisiteState

from autotrade.config import get_settings
from autotrade.dev_actor import create_dev_actor


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _actor(name: str, roles: list[str] | None = None) -> tuple[str, str]:
    return create_dev_actor(name, roles or [])


def test_provider_governance_requires_review_and_keeps_versions_immutable(api_client) -> None:
    client = api_client
    creator_id, creator_token = _actor(
        f"Catalog provider creator {uuid4()}",
        ["platform:catalog_admin"],
    )
    reviewer_id, reviewer_token = _actor(
        f"Catalog policy reviewer {uuid4()}",
        ["platform:catalog_admin"],
    )
    _, outsider_token = _actor(f"Catalog provider outsider {uuid4()}")

    jurisdictions_response = client.get("/api/v1/reference/jurisdictions")
    assert jurisdictions_response.status_code == 200
    chile = next(
        row for row in jurisdictions_response.json()
        if row["country_code"] == "CL"
    )

    provider_payload = {
        "provider_code": f"test-provider-{uuid4().hex[:10]}",
        "display_name": "Example Manufacturer Data Feed",
        "source_type": "manufacturer",
        "source_url": "https://provider.example.test/catalog",
    }
    denied = client.post(
        "/api/v1/catalog/providers",
        json=provider_payload,
        headers=_headers(outsider_token),
    )
    assert denied.status_code == 403, denied.text

    registered = client.post(
        "/api/v1/catalog/providers",
        json=provider_payload,
        headers=_headers(creator_token),
    )
    assert registered.status_code == 201, registered.text
    provider_id = registered.json()["provider_id"]

    duplicate_code = client.post(
        "/api/v1/catalog/providers",
        json=provider_payload,
        headers=_headers(creator_token),
    )
    assert duplicate_code.status_code == 409, duplicate_code.text

    policy_payload = {
        "license_name": "Example restricted research license",
        "license_url": "https://provider.example.test/license",
        "terms_url": "https://provider.example.test/terms/2026-01",
        "terms_sha256": "a" * 64,
        "collection_allowed": True,
        "storage_allowed": True,
        "normalization_allowed": True,
        "display_allowed": False,
        "redistribution_allowed": False,
        "attribution_required": True,
        "attribution_text": "Source: Example Manufacturer Data Feed",
        "retention_days": 365,
        "jurisdiction_ids": [chile["jurisdiction_id"]],
    }
    first_policy = client.post(
        f"/api/v1/catalog/providers/{provider_id}/usage-policies",
        json=policy_payload,
        headers=_headers(creator_token),
    )
    assert first_policy.status_code == 201, first_policy.text
    first_policy_id = first_policy.json()["policy_version_id"]
    assert first_policy.json()["policy_version"] == 1
    assert first_policy.json()["review_status"] == "pending"

    self_approval = client.post(
        f"/api/v1/catalog/provider-usage-policies/{first_policy_id}/decisions",
        json={
            "decision": "approved",
            "rationale": "I authored this policy and cannot independently approve it.",
        },
        headers=_headers(creator_token),
    )
    assert self_approval.status_code == 409, self_approval.text

    approval = client.post(
        f"/api/v1/catalog/provider-usage-policies/{first_policy_id}/decisions",
        json={
            "decision": "approved",
            "rationale": "The source terms and permitted uses were independently reviewed.",
        },
        headers=_headers(reviewer_token),
    )
    assert approval.status_code == 201, approval.text

    repeated_approval = client.post(
        f"/api/v1/catalog/provider-usage-policies/{first_policy_id}/decisions",
        json={
            "decision": "approved",
            "rationale": "A second approval must not rewrite the first decision.",
        },
        headers=_headers(reviewer_token),
    )
    assert repeated_approval.status_code == 409, repeated_approval.text

    revocation = client.post(
        f"/api/v1/catalog/provider-usage-policies/{first_policy_id}/decisions",
        json={
            "decision": "revoked",
            "rationale": "The provider has withdrawn these terms for continued collection.",
        },
        headers=_headers(reviewer_token),
    )
    assert revocation.status_code == 201, revocation.text

    second_policy = client.post(
        f"/api/v1/catalog/providers/{provider_id}/usage-policies",
        json=policy_payload,
        headers=_headers(creator_token),
    )
    assert second_policy.status_code == 201, second_policy.text
    second_policy_id = second_policy.json()["policy_version_id"]
    assert second_policy.json()["policy_version"] == 2

    second_approval = client.post(
        f"/api/v1/catalog/provider-usage-policies/{second_policy_id}/decisions",
        json={
            "decision": "approved",
            "rationale": "Version two has been separately reviewed and approved.",
        },
        headers=_headers(reviewer_token),
    )
    assert second_approval.status_code == 201, second_approval.text

    mapping_payload = {
        "adapter_name": "provider-json",
        "adapter_version": "1.0.0",
        "provider_schema_version": "2026-01",
        "mapping_version": "1.0.0",
        "mapping_definition": {
            "fields": {
                "manufacturer": "catalog.manufacturer.legal_name",
                "model_name": "catalog.vehicle_concept.concept_name",
            },
            "units": {"displacement": "cm3"},
        },
    }
    mapping = client.post(
        f"/api/v1/catalog/providers/{provider_id}/mapping-versions",
        json=mapping_payload,
        headers=_headers(creator_token),
    )
    assert mapping.status_code == 201, mapping.text
    mapping_id = mapping.json()["mapping_version_id"]
    assert len(mapping.json()["mapping_sha256"]) == 64

    duplicate_mapping = client.post(
        f"/api/v1/catalog/providers/{provider_id}/mapping-versions",
        json=mapping_payload,
        headers=_headers(creator_token),
    )
    assert duplicate_mapping.status_code == 409, duplicate_mapping.text

    governance = client.get(
        f"/api/v1/catalog/providers/{provider_id}/governance",
        headers=_headers(creator_token),
    )
    assert governance.status_code == 200, governance.text
    governance_body = governance.json()
    assert governance_body["ingestion_enabled"] is False
    assert governance_body["provider"]["provider_code"] == provider_payload["provider_code"]
    policies = governance_body["usage_policy_versions"]
    assert [row["policy_version"] for row in policies] == [2, 1]
    assert policies[0]["latest_decision"] == "approved"
    assert policies[1]["latest_decision"] == "revoked"
    assert governance_body["mapping_versions"][0]["mapping_version_id"] == mapping_id

    settings = get_settings()
    with psycopg.connect(settings.database_url) as connection:
        mapping_hash = connection.execute(
            """
            SELECT mapping_sha256,
                   encode(digest(convert_to(mapping_definition::TEXT, 'UTF8'), 'sha256'), 'hex')
              FROM catalog.provider_mapping_version
             WHERE mapping_version_id = %s
            """,
            (mapping_id,),
        ).fetchone()
    assert mapping_hash[0].strip() == mapping_hash[1]

    immutable_updates = [
        (
            """
            UPDATE catalog.provider_usage_policy_version
               SET license_name = 'rewritten'
             WHERE policy_version_id = %s
            """,
            first_policy_id,
        ),
        (
            """
            UPDATE catalog.provider_mapping_version
               SET mapping_version = 'rewritten'
             WHERE mapping_version_id = %s
            """,
            mapping_id,
        ),
    ]
    for statement, record_id in immutable_updates:
        mutation_rejected = False
        try:
            with psycopg.connect(settings.database_url) as connection:
                connection.execute(statement, (record_id,))
        except ObjectNotInPrerequisiteState:
            mutation_rejected = True
        assert mutation_rejected, "A provider governance record was mutable after creation."
