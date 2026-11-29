from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from psycopg import Connection
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation

from autotrade.auth import Actor, get_current_actor, require_role
from autotrade.config import get_settings
from autotrade.db import get_connection
from autotrade.events import record_event
from autotrade.evidence_scanner import ScanResult, scan_evidence_file
from autotrade.evidence_storage import (
    EvidenceStorage,
    LocalEvidenceStorage,
    detect_evidence_media_type,
    sanitize_original_filename,
)
from autotrade.policies.passport import resolve_vehicle_passport_access

router = APIRouter(tags=["evidence"])

EvidenceArtifactType = Literal["document", "image", "inspection_report"]
EvidenceConfidentiality = Literal["participant_only", "restricted", "sensitive"]


def _storage() -> EvidenceStorage:
    return LocalEvidenceStorage(get_settings().evidence_storage_root)


def _validate_artifact_media_type(
    artifact_type: EvidenceArtifactType,
    media_type: str,
) -> None:
    if artifact_type in {"document", "inspection_report"} and media_type != "application/pdf":
        raise HTTPException(
            status_code=415,
            detail="Document and inspection-report evidence must be a PDF.",
        )
    if artifact_type == "image" and media_type not in {
        "image/jpeg",
        "image/png",
        "image/webp",
    }:
        raise HTTPException(status_code=415, detail="Image evidence must be JPEG, PNG or WebP.")


async def _write_upload_to_quarantine(
    file: UploadFile,
    storage: EvidenceStorage,
    object_key: str,
    maximum_bytes: int,
) -> tuple[Path, int, str, str]:
    digest = hashlib.sha256()
    byte_count = 0
    prefix = bytearray()
    path = storage.quarantine_path(object_key)

    try:
        with storage.create_quarantine_file(object_key) as destination:
            while chunk := await file.read(1024 * 1024):
                byte_count += len(chunk)
                if byte_count > maximum_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"Evidence exceeds the {maximum_bytes}-byte upload limit.",
                    )
                if len(prefix) < 32:
                    prefix.extend(chunk[: 32 - len(prefix)])
                digest.update(chunk)
                destination.write(chunk)
            destination.flush()
            os.fsync(destination.fileno())

        if byte_count == 0:
            raise HTTPException(status_code=422, detail="The evidence file is empty.")

        try:
            media_type = detect_evidence_media_type(bytes(prefix))
        except ValueError as exc:
            raise HTTPException(status_code=415, detail=str(exc)) from exc
        return path, byte_count, digest.hexdigest(), media_type
    except Exception:
        storage.delete(object_key)
        raise
    finally:
        await file.close()


def _file_integrity_matches(path: Path, expected_sha256: str, expected_size: int) -> bool:
    digest = hashlib.sha256()
    byte_count = 0
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
            byte_count += len(chunk)
    return byte_count == expected_size and digest.hexdigest() == expected_sha256


def _record_scan(
    connection: Connection,
    *,
    artifact_id: UUID,
    outcome: str,
    scanner_name: str,
    scanner_version: str | None,
    detail: str | None,
) -> None:
    connection.execute(
        """
        INSERT INTO evidence.artifact_review
            (artifact_id, version_number, review_type, outcome, scanner_name,
             scanner_version, review_note)
        VALUES (%s, 1, 'malware_scan', %s, %s, %s, %s)
        """,
        (artifact_id, outcome, scanner_name, scanner_version, detail),
    )


def _scan(
    path: Path,
) -> ScanResult | None:
    settings = get_settings()
    if settings.evidence_scan_mode == "disabled":
        return None
    return scan_evidence_file(path, settings)


def _apply_scan_result(
    connection: Connection,
    storage: EvidenceStorage,
    *,
    artifact_id: UUID,
    object_key: str,
    result: ScanResult | None,
) -> str:
    if result is None:
        return "quarantined"

    _record_scan(
        connection,
        artifact_id=artifact_id,
        outcome=result.outcome,
        scanner_name=result.scanner_name,
        scanner_version=result.scanner_version,
        detail=result.detail,
    )

    if result.outcome == "clean":
        storage.promote(object_key)
        connection.execute(
            """
            UPDATE evidence.evidence_artifact
               SET lifecycle_status = 'available'
             WHERE artifact_id = %s
            """,
            (artifact_id,),
        )
        return "available"

    if result.outcome == "infected":
        connection.execute(
            """
            UPDATE evidence.evidence_artifact
               SET lifecycle_status = 'rejected'
             WHERE artifact_id = %s
            """,
            (artifact_id,),
        )
        return "rejected"

    return "quarantined"


@router.post(
    "/vehicles/{vehicle_id}/assertions/{assertion_id}/evidence",
    status_code=status.HTTP_201_CREATED,
)
async def upload_assertion_evidence(
    vehicle_id: UUID,
    assertion_id: UUID,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form(min_length=1, max_length=180)],
    artifact_type: Annotated[EvidenceArtifactType, Form()],
    confidentiality: Annotated[EvidenceConfidentiality, Form()] = "restricted",
) -> dict:
    assertion = connection.execute(
        """
        SELECT assertion_id, subject_entity_id, created_by
          FROM evidence.assertion
         WHERE assertion_id = %s
        """,
        (assertion_id,),
    ).fetchone()
    if assertion is None:
        raise HTTPException(status_code=404, detail="Assertion not found for this vehicle.")

    vehicle_identity = connection.execute(
        "SELECT identity.resolve_canonical_vehicle_id(%s) AS canonical_id",
        (vehicle_id,),
    ).fetchone()
    assertion_identity = connection.execute(
        "SELECT identity.resolve_canonical_vehicle_id(%s) AS canonical_id",
        (assertion["subject_entity_id"],),
    ).fetchone()
    if vehicle_identity is None or assertion_identity is None:
        raise HTTPException(status_code=404, detail="Vehicle identity not found.")
    if vehicle_identity["canonical_id"] != assertion_identity["canonical_id"]:
        raise HTTPException(status_code=404, detail="Assertion not found for this vehicle.")
    vehicle_id = vehicle_identity["canonical_id"]

    access = resolve_vehicle_passport_access(
        connection,
        actor,
        vehicle_id=vehicle_id,
    )
    if access.level == "contributor" and str(assertion["created_by"]) != actor.participant_id:
        raise HTTPException(
            status_code=403,
            detail="Contributors can attach evidence only to their own assertions.",
        )

    storage = _storage()
    settings = get_settings()
    object_key = storage.new_object_key()
    original_filename = sanitize_original_filename(file.filename)
    stored_path: Path | None = None

    try:
        stored_path, byte_count, digest, media_type = await _write_upload_to_quarantine(
            file,
            storage,
            object_key,
            settings.evidence_max_upload_bytes,
        )
        _validate_artifact_media_type(artifact_type, media_type)

        scan_result = _scan(stored_path)
        artifact_id = uuid4()
        source_name = title.strip()
        if not source_name:
            raise HTTPException(status_code=422, detail="Evidence title cannot be blank.")

        with connection.transaction():
            source = connection.execute(
                """
                INSERT INTO evidence.source
                    (source_type, display_name, source_entity_id)
                VALUES ('participant_statement', %s, %s)
                RETURNING source_id
                """,
                (source_name, actor.participant_id),
            ).fetchone()

            connection.execute(
                """
                INSERT INTO evidence.evidence_artifact
                    (artifact_id, title, artifact_type, confidentiality, created_by,
                     subject_entity_id, original_filename, lifecycle_status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'quarantined')
                """,
                (
                    artifact_id,
                    source_name,
                    artifact_type,
                    confidentiality,
                    actor.participant_id,
                    assertion["subject_entity_id"],
                    original_filename,
                ),
            )
            connection.execute(
                """
                INSERT INTO evidence.artifact_version
                    (artifact_id, version_number, storage_object_key, sha256,
                     media_type, file_size_bytes, source_id)
                VALUES (%s, 1, %s, %s, %s, %s, %s)
                """,
                (artifact_id, object_key, digest, media_type, byte_count, source["source_id"]),
            )
            connection.execute(
                """
                INSERT INTO evidence.assertion_evidence
                    (assertion_id, artifact_id, artifact_version_number, relationship_type)
                VALUES (%s, %s, 1, 'supports')
                """,
                (assertion_id, artifact_id),
            )

            lifecycle_status = _apply_scan_result(
                connection,
                storage,
                artifact_id=artifact_id,
                object_key=object_key,
                result=scan_result,
            )
            record_event(
                connection,
                event_type="evidence.artifact.uploaded",
                aggregate_type="vehicle_unit",
                aggregate_id=vehicle_id,
                actor_id=UUID(actor.participant_id),
                payload={
                    "artifact_id": str(artifact_id),
                    "assertion_id": str(assertion_id),
                    "version_number": 1,
                    "sha256": digest,
                    "file_size_bytes": byte_count,
                    "media_type": media_type,
                    "lifecycle_status": lifecycle_status,
                    "confidentiality": confidentiality,
                },
            )
    except HTTPException:
        storage.delete(object_key)
        raise
    except (CheckViolation, ForeignKeyViolation, UniqueViolation) as exc:
        storage.delete(object_key)
        raise HTTPException(
            status_code=422,
            detail="The evidence record violates an assertion or artifact invariant.",
        ) from exc
    except Exception:
        storage.delete(object_key)
        raise

    return {
        "artifact_id": str(artifact_id),
        "assertion_id": str(assertion_id),
        "version_number": 1,
        "sha256": digest,
        "file_size_bytes": byte_count,
        "media_type": media_type,
        "lifecycle_status": lifecycle_status,
        "download_available": lifecycle_status == "available",
    }


@router.post("/evidence/{artifact_id}/scan")
def rescan_quarantined_artifact(
    artifact_id: UUID,
    actor: Annotated[Actor, Depends(require_role("platform:verify"))],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    storage = _storage()
    settings = get_settings()
    if settings.evidence_scan_mode != "clamav":
        raise HTTPException(status_code=503, detail="Malware scanning is not configured.")

    integrity_failure = False
    result: ScanResult | None = None
    lifecycle_status = "quarantined"
    subject_entity_id: UUID | None = None
    object_key: str | None = None

    with connection.transaction():
        artifact = connection.execute(
            """
            SELECT artifact.artifact_id, artifact.subject_entity_id,
                   artifact.lifecycle_status, version.storage_object_key,
                   version.sha256, version.file_size_bytes
              FROM evidence.evidence_artifact artifact
              JOIN evidence.artifact_version version USING (artifact_id)
             WHERE artifact.artifact_id = %s
               AND version.version_number = 1
             FOR UPDATE OF artifact
            """,
            (artifact_id,),
        ).fetchone()
        if artifact is None:
            raise HTTPException(status_code=404, detail="Evidence artifact not found.")
        if artifact["lifecycle_status"] != "quarantined":
            raise HTTPException(status_code=409, detail="Only quarantined evidence can be scanned.")

        subject_entity_id = artifact["subject_entity_id"]
        object_key = artifact["storage_object_key"]
        quarantined_path = storage.quarantine_path(object_key)
        integrity_failure = not quarantined_path.is_file()
        if not integrity_failure:
            integrity_failure = not _file_integrity_matches(
                quarantined_path,
                artifact["sha256"],
                artifact["file_size_bytes"],
            )

        if integrity_failure:
            record_event(
                connection,
                event_type="evidence.artifact.integrity_check_failed",
                aggregate_type="vehicle_unit",
                aggregate_id=subject_entity_id,
                actor_id=UUID(actor.participant_id),
                payload={"artifact_id": str(artifact_id), "stage": "quarantine_rescan"},
            )
        else:
            result = _scan(quarantined_path)
            if result is None:
                raise HTTPException(status_code=503, detail="No malware scanner is available.")
            lifecycle_status = _apply_scan_result(
                connection,
                storage,
                artifact_id=artifact_id,
                object_key=object_key,
                result=result,
            )
            record_event(
                connection,
                event_type="evidence.artifact.scan_completed",
                aggregate_type="vehicle_unit",
                aggregate_id=subject_entity_id,
                actor_id=UUID(actor.participant_id),
                payload={
                    "artifact_id": str(artifact_id),
                    "outcome": result.outcome,
                    "lifecycle_status": lifecycle_status,
                    "scanner_name": result.scanner_name,
                },
            )

    if integrity_failure:
        # Authentication may already have opened an outer read transaction.
        # Commit the audit record before raising, otherwise dependency teardown
        # would roll the security event back with the HTTP exception.
        connection.commit()
        raise HTTPException(status_code=503, detail="Quarantined evidence failed its integrity check.")
    assert result is not None
    return {
        "artifact_id": str(artifact_id),
        "scan_outcome": result.outcome,
        "lifecycle_status": lifecycle_status,
        "download_available": lifecycle_status == "available",
    }


@router.get("/evidence/{artifact_id}/download")
def download_evidence_artifact(
    artifact_id: UUID,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> FileResponse:
    storage = _storage()
    integrity_failure = False
    path: Path | None = None

    with connection.transaction():
        artifact = connection.execute(
            """
            SELECT artifact.artifact_id, artifact.created_by, artifact.subject_entity_id,
                   artifact.lifecycle_status, artifact.original_filename,
                   version.storage_object_key, version.sha256, version.file_size_bytes
              FROM evidence.evidence_artifact artifact
              JOIN evidence.artifact_version version USING (artifact_id)
             WHERE artifact.artifact_id = %s
               AND version.version_number = 1
            """,
            (artifact_id,),
        ).fetchone()
        if artifact is None:
            raise HTTPException(status_code=404, detail="Evidence artifact not found.")
        if artifact["lifecycle_status"] != "available":
            raise HTTPException(status_code=409, detail="Evidence is not available for download.")

        is_uploader = str(artifact["created_by"]) == actor.participant_id
        is_platform_reviewer = "platform:verify" in actor.roles
        if not (is_uploader or is_platform_reviewer):
            raise HTTPException(
                status_code=403,
                detail="Only the uploader or an authorized platform reviewer can download this evidence.",
            )

        resolve_vehicle_passport_access(
            connection,
            actor,
            vehicle_id=artifact["subject_entity_id"],
        )
        try:
            path = storage.resolve_available(artifact["storage_object_key"])
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=503,
                detail="Evidence object is missing from private storage.",
            ) from exc

        integrity_failure = not _file_integrity_matches(
            path,
            artifact["sha256"],
            artifact["file_size_bytes"],
        )
        if integrity_failure:
            record_event(
                connection,
                event_type="evidence.artifact.integrity_check_failed",
                aggregate_type="vehicle_unit",
                aggregate_id=artifact["subject_entity_id"],
                actor_id=UUID(actor.participant_id),
                payload={"artifact_id": str(artifact_id), "stage": "download"},
            )
        else:
            record_event(
                connection,
                event_type="evidence.artifact.downloaded",
                aggregate_type="vehicle_unit",
                aggregate_id=artifact["subject_entity_id"],
                actor_id=UUID(actor.participant_id),
                payload={"artifact_id": str(artifact_id)},
            )

    if integrity_failure:
        # Persist the integrity-failure event before the HTTP error unwinds the request.
        connection.commit()
        raise HTTPException(status_code=503, detail="Evidence object failed its integrity check.")
    assert path is not None
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=artifact["original_filename"] or "evidence",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
        },
    )
