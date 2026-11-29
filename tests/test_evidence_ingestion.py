from uuid import uuid4

import psycopg

from autotrade.config import get_settings
from autotrade.dev_actor import create_dev_actor
from autotrade.evidence_scanner import ScanResult
from autotrade.routes import evidence as evidence_routes


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _actor(name: str, roles: list[str] | None = None) -> tuple[str, str]:
    return create_dev_actor(name, roles or [])


def _vehicle_with_claim(client, token: str) -> tuple[str, str]:
    vehicle = client.post(
        "/api/v1/vehicles",
        json={"input_channel": "manual", "raw_payload": {"evidence": "test"}},
        headers=_headers(token),
    )
    assert vehicle.status_code == 201, vehicle.text
    vehicle_id = vehicle.json()["vehicle_id"]

    claim = client.post(
        f"/api/v1/vehicles/{vehicle_id}/claims",
        json={
            "predicate_code": "vehicle.mileage",
            "value": 50231,
            "unit_code": "km",
            "source_display_name": "Odometer evidence test",
        },
        headers=_headers(token),
    )
    assert claim.status_code == 201, claim.text
    return vehicle_id, claim.json()["assertion_id"]


def _upload(client, vehicle_id: str, assertion_id: str, token: str):
    return client.post(
        f"/api/v1/vehicles/{vehicle_id}/assertions/{assertion_id}/evidence",
        data={
            "title": "Odometer inspection report",
            "artifact_type": "document",
            "confidentiality": "restricted",
        },
        files={
            "file": (
                "inspection.pdf",
                b"%PDF-1.7\\nDOC01 evidence fixture\\n",
                "application/pdf",
            )
        },
        headers=_headers(token),
    )


def test_quarantine_requires_clean_scan_before_download_or_verification(api_client, monkeypatch):
    client = api_client
    _, submitter_token = _actor(f"Evidence uploader {uuid4()}")
    _, reviewer_token = _actor(f"Evidence reviewer {uuid4()}", ["platform:verify"])
    vehicle_id, assertion_id = _vehicle_with_claim(client, submitter_token)

    monkeypatch.setattr(evidence_routes, "scan_evidence_file", lambda _path, _settings: None)
    uploaded = _upload(client, vehicle_id, assertion_id, submitter_token)
    assert uploaded.status_code == 201, uploaded.text
    artifact_id = uploaded.json()["artifact_id"]
    assert uploaded.json()["lifecycle_status"] == "quarantined"
    assert uploaded.json()["download_available"] is False

    unavailable = client.get(
        f"/api/v1/evidence/{artifact_id}/download",
        headers=_headers(submitter_token),
    )
    assert unavailable.status_code == 409

    premature_verification = client.post(
        f"/api/v1/assertions/{assertion_id}/verify",
        json={"outcome": "confirmed", "notes": "Evidence is still in quarantine."},
        headers=_headers(reviewer_token),
    )
    assert premature_verification.status_code == 422

    settings = get_settings()
    with psycopg.connect(settings.database_url) as connection:
        try:
            with connection.transaction():
                connection.execute(
                    """
                    UPDATE evidence.assertion
                       SET epistemic_status = 'verified'
                     WHERE assertion_id = %s
                    """,
                    (assertion_id,),
                )
        except psycopg.errors.CheckViolation:
            pass
        else:
            raise AssertionError("The database must reject verification without clean evidence.")

    monkeypatch.setattr(
        evidence_routes,
        "scan_evidence_file",
        lambda _path, _settings: ScanResult(
            outcome="clean",
            scanner_name="test-rescan",
            scanner_version="fixture",
            detail="The test scanner accepted this file.",
        ),
    )
    rescanned = client.post(
        f"/api/v1/evidence/{artifact_id}/scan",
        headers=_headers(reviewer_token),
    )
    assert rescanned.status_code == 200, rescanned.text
    assert rescanned.json()["lifecycle_status"] == "available"

    downloaded = client.get(
        f"/api/v1/evidence/{artifact_id}/download",
        headers=_headers(submitter_token),
    )
    assert downloaded.status_code == 200
    assert downloaded.content.startswith(b"%PDF-1.7")

    verified = client.post(
        f"/api/v1/assertions/{assertion_id}/verify",
        json={"outcome": "confirmed", "notes": "The attached inspection report supports the reading."},
        headers=_headers(reviewer_token),
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["epistemic_status"] == "verified"

    with psycopg.connect(settings.database_url) as connection:
        linked = connection.execute(
            """
            SELECT artifact_id, artifact_version_number
              FROM evidence.verification_evidence
             WHERE verification_id = %s
            """,
            (verified.json()["verification_id"],),
        ).fetchone()
        assert linked is not None
        assert str(linked[0]) == artifact_id
        assert linked[1] == 1


def test_infected_evidence_is_rejected_and_never_downloadable(api_client, monkeypatch):
    client = api_client
    _, submitter_token = _actor(f"Infected uploader {uuid4()}")
    vehicle_id, assertion_id = _vehicle_with_claim(client, submitter_token)

    monkeypatch.setattr(
        evidence_routes,
        "scan_evidence_file",
        lambda _path, _settings: ScanResult(
            outcome="infected",
            scanner_name="test-scanner",
            scanner_version="fixture",
            detail="Test malware signature detected.",
        ),
    )
    uploaded = _upload(client, vehicle_id, assertion_id, submitter_token)
    assert uploaded.status_code == 201, uploaded.text
    artifact_id = uploaded.json()["artifact_id"]
    assert uploaded.json()["lifecycle_status"] == "rejected"
    assert uploaded.json()["download_available"] is False

    denied = client.get(
        f"/api/v1/evidence/{artifact_id}/download",
        headers=_headers(submitter_token),
    )
    assert denied.status_code == 409


def test_evidence_upload_rejects_mime_spoofing(api_client):
    client = api_client
    _, submitter_token = _actor(f"Bad format uploader {uuid4()}")
    vehicle_id, assertion_id = _vehicle_with_claim(client, submitter_token)

    response = client.post(
        f"/api/v1/vehicles/{vehicle_id}/assertions/{assertion_id}/evidence",
        data={
            "title": "Spoofed report",
            "artifact_type": "document",
            "confidentiality": "restricted",
        },
        files={"file": ("report.pdf", b"<html>not a PDF</html>", "application/pdf")},
        headers=_headers(submitter_token),
    )
    assert response.status_code == 415
