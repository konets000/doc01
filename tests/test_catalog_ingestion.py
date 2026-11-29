import json
from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

import psycopg

from autotrade.config import get_settings
from autotrade.dev_actor import create_dev_actor


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _actor(name: str, roles: list[str] | None = None) -> tuple[str, str]:
    participant_id, token = create_dev_actor(name, roles or [])
    return participant_id, token


def test_catalog_provider_policy_gates_imports_and_records_are_immutable(api_client):
    client = api_client
    steward_id, steward_token = _actor(f"Catalog steward {uuid4()}", ["platform:catalog_admin"])
    _, outsider_token = _actor(f"Catalog outsider {uuid4()}")

    provider_payload = {
        "provider_code": f"fixture-{uuid4().hex[:12]}",
        "display_name": "DOC01 licensed fixture provider",
        "source_url": "https://provider.example/catalog",
        "adapter_name": "fixture-json",
        "adapter_version": "1.0.0",
        "provider_schema_version": "2026-01",
        "mapping_version": "1",
        "credential_reference": "secret-manager://doc01/test/catalog-fixture",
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
        headers=_headers(steward_token),
    )
    assert registered.status_code == 201, registered.text
    provider = registered.json()
    provider_id = provider["provider_id"]
    assert provider["policy_status"] == "pending"
    assert provider["enabled"] is False

    blocked_job = client.post(
        f"/api/v1/catalog/providers/{provider_id}/import-jobs",
        json={"idempotency_key": "blocked-before-license"},
        headers=_headers(steward_token),
    )
    assert blocked_job.status_code == 409

    approved = client.post(
        f"/api/v1/catalog/providers/{provider_id}/policy",
        json={
            "decision": "approve",
            "license_reference": "contract:fixture-provider:catalog-use-v1",
            "permitted_uses": ["collect", "store", "normalize"],
            "attribution_required": True,
            "attribution_text": "Fixture provider; test-only attribution.",
            "reason": "Approved for deterministic test ingestion only.",
        },
        headers=_headers(steward_token),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["enabled"] is True

    job_payload = {
        "idempotency_key": f"job-{uuid4().hex}",
        "requested_scope": {"market": "CL", "limit": 10},
    }
    created_job = client.post(
        f"/api/v1/catalog/providers/{provider_id}/import-jobs",
        json=job_payload,
        headers=_headers(steward_token),
    )
    assert created_job.status_code == 201, created_job.text
    job_id = created_job.json()["import_job_id"]

    replayed_job = client.post(
        f"/api/v1/catalog/providers/{provider_id}/import-jobs",
        json=job_payload,
        headers=_headers(steward_token),
    )
    assert replayed_job.status_code == 200
    assert replayed_job.json()["import_job_id"] == job_id
    assert replayed_job.json()["replayed"] is True

    conflicting_replay = client.post(
        f"/api/v1/catalog/providers/{provider_id}/import-jobs",
        json={
            "idempotency_key": job_payload["idempotency_key"],
            "requested_scope": {"market": "CL", "limit": 11},
        },
        headers=_headers(steward_token),
    )
    assert conflicting_replay.status_code == 409

    started = client.post(
        f"/api/v1/catalog/import-jobs/{job_id}/start",
        headers=_headers(steward_token),
    )
    assert started.status_code == 200, started.text
    assert started.json()["job_status"] == "running"

    raw_payload = {
        "manufacturer": "Example Motors",
        "model": "Example One",
        "model_year": 2025,
        "specification": {"engine_cc": 1998, "transmission": "automatic"},
    }
    record_payload = {
        "external_record_id": "example-one-2025",
        "provider_record_version": "revision-1",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "raw_payload": raw_payload,
    }
    received = client.post(
        f"/api/v1/catalog/import-jobs/{job_id}/records",
        json=record_payload,
        headers=_headers(steward_token),
    )
    assert received.status_code == 201, received.text
    first_record = received.json()
    expected_hash = sha256(
        json.dumps(raw_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    assert first_record["content_hash"] == expected_hash

    replayed_record = client.post(
        f"/api/v1/catalog/import-jobs/{job_id}/records",
        json=record_payload,
        headers=_headers(steward_token),
    )
    assert replayed_record.status_code == 200
    assert replayed_record.json()["import_record_id"] == first_record["import_record_id"]
    assert replayed_record.json()["replayed"] is True

    listed = client.get(
        f"/api/v1/catalog/import-jobs/{job_id}/records",
        headers=_headers(steward_token),
    )
    assert listed.status_code == 200, listed.text
    assert len(listed.json()) == 1
    assert listed.json()[0]["payload"] == raw_payload

    job = client.get(
        f"/api/v1/catalog/import-jobs/{job_id}",
        headers=_headers(steward_token),
    )
    assert job.status_code == 200, job.text
    assert job.json()["received_records"] == 1
    assert job.json()["adapter_version_snapshot"] == "1.0.0"
    assert job.json()["mapping_version_snapshot"] == "1"
    assert job.json()["license_reference_snapshot"] == "contract:fixture-provider:catalog-use-v1"
    assert job.json()["attribution_required_snapshot"] is True
    assert job.json()["attribution_text_snapshot"] == "Fixture provider; test-only attribution."
    assert job.json()["policy_reviewed_by_snapshot"] == steward_id
    assert job.json()["license_valid_until_snapshot"] is None

    completed = client.post(
        f"/api/v1/catalog/import-jobs/{job_id}/complete",
        json={"outcome": "completed", "reason": "All fixture records were received successfully."},
        headers=_headers(steward_token),
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["job_status"] == "completed"

    with psycopg.connect(get_settings().database_url) as connection:
        source_record_id = first_record["source_record_id"]
        try:
            with connection.transaction():
                connection.execute(
                    """
                    UPDATE evidence.source_record
                       SET payload = '{}'::jsonb
                     WHERE source_record_id = %s
                    """,
                    (source_record_id,),
                )
        except psycopg.errors.ObjectNotInPrerequisiteState:
            pass
        else:
            raise AssertionError("Imported provider source records must be immutable.")

        try:
            with connection.transaction():
                connection.execute(
                    """
                    DELETE FROM catalog.provider_import_record
                     WHERE import_record_id = %s
                    """,
                    (first_record["import_record_id"],),
                )
        except psycopg.errors.ObjectNotInPrerequisiteState:
            pass
        else:
            raise AssertionError("Catalog import records must be append-only.")
