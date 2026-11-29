import hashlib
import json
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, status
from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from autotrade.auth import Actor, require_role
from autotrade.db import get_connection
from autotrade.events import record_event
from autotrade.schemas import (
    CatalogImportJobComplete,
    CatalogImportJobCreate,
    CatalogImportRecordCreate,
    CatalogProviderCreate,
    CatalogProviderPolicyDecision,
)

router = APIRouter(prefix="/catalog", tags=["catalog ingestion"])
CATALOG_ADMIN = require_role("platform:catalog_admin")


def _license_is_current(provider: dict) -> bool:
    valid_until = provider["license_valid_until"]
    return valid_until is None or valid_until > datetime.now(timezone.utc)


def _require_import_permission(provider: dict) -> None:
    if (
        not provider["enabled"]
        or provider["policy_status"] != "approved"
        or not _license_is_current(provider)
        or not {"collect", "store"}.issubset(set(provider["permitted_uses"]))
    ):
        raise HTTPException(
            status_code=409,
            detail="The provider does not have a current approved collection and storage policy.",
        )


@router.post("/providers", status_code=status.HTTP_201_CREATED)
def register_provider(
    body: CatalogProviderCreate,
    actor: Annotated[Actor, Depends(CATALOG_ADMIN)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    provider_id = uuid4()
    source_id = uuid4()
    try:
        with connection.transaction():
            connection.execute(
                """
                INSERT INTO core.entity (entity_id, entity_type_code)
                VALUES (%s, 'catalog_data_provider')
                """,
                (provider_id,),
            )
            connection.execute(
                """
                INSERT INTO evidence.source
                    (source_id, source_type, display_name, source_entity_id, source_url)
                VALUES (%s, 'other', %s, %s, %s)
                """,
                (
                    source_id,
                    body.display_name.strip(),
                    provider_id,
                    str(body.source_url) if body.source_url else None,
                ),
            )
            connection.execute(
                """
                INSERT INTO catalog.data_provider
                    (provider_id, source_id, provider_code, display_name, adapter_name,
                     adapter_version, provider_schema_version, mapping_version, credential_reference)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    provider_id,
                    source_id,
                    body.provider_code,
                    body.display_name.strip(),
                    body.adapter_name.strip(),
                    body.adapter_version.strip(),
                    body.provider_schema_version,
                    body.mapping_version.strip(),
                    body.credential_reference,
                ),
            )
            connection.execute(
                """
                INSERT INTO catalog.provider_policy_history
                    (provider_id, policy_status, attribution_required, reviewed_by, reason)
                VALUES (%s, 'pending', FALSE, %s, %s)
                """,
                (provider_id, actor.participant_id, "Provider registered; usage review is pending."),
            )
            record_event(
                connection,
                event_type="catalog.provider.registered",
                aggregate_type="catalog_data_provider",
                aggregate_id=provider_id,
                actor_id=actor.participant_id,
                payload={"provider_code": body.provider_code, "policy_status": "pending"},
            )
    except UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="A provider with this code already exists.") from exc

    return {
        "provider_id": str(provider_id),
        "provider_code": body.provider_code,
        "source_id": str(source_id),
        "policy_status": "pending",
        "enabled": False,
    }


@router.get("/providers")
def list_providers(
    actor: Annotated[Actor, Depends(CATALOG_ADMIN)],
    connection: Annotated[Connection, Depends(get_connection)],
    limit: int = 100,
) -> list[dict]:
    del actor
    limit = max(1, min(limit, 200))
    return connection.execute(
        """
        SELECT provider_id, provider_code, display_name, adapter_name, adapter_version,
               provider_schema_version, mapping_version, policy_status, license_reference,
               permitted_uses, attribution_required, attribution_text, license_valid_until,
               policy_reviewed_at, enabled, created_at
          FROM catalog.data_provider
         ORDER BY provider_code
         LIMIT %s
        """,
        (limit,),
    ).fetchall()


@router.post("/providers/{provider_id}/policy")
def decide_provider_policy(
    provider_id: UUID,
    body: CatalogProviderPolicyDecision,
    actor: Annotated[Actor, Depends(CATALOG_ADMIN)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    policy_status = {
        "approve": "approved",
        "restrict": "restricted",
        "revoke": "revoked",
    }[body.decision]

    with connection.transaction():
        provider = connection.execute(
            "SELECT provider_id FROM catalog.data_provider WHERE provider_id = %s FOR UPDATE",
            (provider_id,),
        ).fetchone()
        if provider is None:
            raise HTTPException(status_code=404, detail="Catalog provider not found.")

        connection.execute(
            """
            UPDATE catalog.data_provider
               SET policy_status = %s,
                   license_reference = %s,
                   permitted_uses = %s,
                   attribution_required = %s,
                   attribution_text = %s,
                   license_valid_until = %s,
                   policy_reviewed_at = clock_timestamp(),
                   policy_reviewed_by = %s,
                   policy_review_note = %s,
                   enabled = (%s = 'approved')
             WHERE provider_id = %s
            """,
            (
                policy_status,
                body.license_reference,
                body.permitted_uses,
                body.attribution_required,
                body.attribution_text,
                body.license_valid_until,
                actor.participant_id,
                body.reason.strip(),
                policy_status,
                provider_id,
            ),
        )
        connection.execute(
            """
            INSERT INTO catalog.provider_policy_history
                (provider_id, policy_status, license_reference, permitted_uses,
                 attribution_required, attribution_text, license_valid_until, reviewed_by, reason)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                provider_id,
                policy_status,
                body.license_reference,
                body.permitted_uses,
                body.attribution_required,
                body.attribution_text,
                body.license_valid_until,
                actor.participant_id,
                body.reason.strip(),
            ),
        )
        record_event(
            connection,
            event_type="catalog.provider.policy_changed",
            aggregate_type="catalog_data_provider",
            aggregate_id=provider_id,
            actor_id=actor.participant_id,
            payload={"policy_status": policy_status, "permitted_uses": body.permitted_uses},
        )

    return {
        "provider_id": str(provider_id),
        "policy_status": policy_status,
        "permitted_uses": body.permitted_uses,
        "enabled": policy_status == "approved",
    }


@router.post("/providers/{provider_id}/import-jobs", status_code=status.HTTP_201_CREATED)
def create_import_job(
    provider_id: UUID,
    body: CatalogImportJobCreate,
    actor: Annotated[Actor, Depends(CATALOG_ADMIN)],
    connection: Annotated[Connection, Depends(get_connection)],
    response: Response,
) -> dict:
    with connection.transaction():
        provider = connection.execute(
            "SELECT * FROM catalog.data_provider WHERE provider_id = %s FOR UPDATE",
            (provider_id,),
        ).fetchone()
        if provider is None:
            raise HTTPException(status_code=404, detail="Catalog provider not found.")
        existing = connection.execute(
            """
            SELECT import_job_id, job_status, requested_scope
              FROM catalog.import_job
             WHERE provider_id = %s AND idempotency_key = %s
            """,
            (provider_id, body.idempotency_key.strip()),
        ).fetchone()
        if existing is not None:
            if existing["requested_scope"] != body.requested_scope:
                raise HTTPException(
                    status_code=409,
                    detail="The idempotency key was already used with a different import scope.",
                )
            response.status_code = status.HTTP_200_OK
            return {
                "import_job_id": str(existing["import_job_id"]),
                "job_status": existing["job_status"],
                "replayed": True,
            }
        _require_import_permission(provider)
        job_id = uuid4()
        connection.execute(
            """
            INSERT INTO core.entity (entity_id, entity_type_code)
            VALUES (%s, 'catalog_import_job')
            """,
            (job_id,),
        )
        connection.execute(
            """
            INSERT INTO catalog.import_job
                (import_job_id, provider_id, adapter_version_snapshot,
                 provider_schema_version_snapshot, mapping_version_snapshot,
                 license_reference_snapshot, permitted_uses_snapshot,
                 attribution_required_snapshot, attribution_text_snapshot, license_valid_until_snapshot,
                 policy_reviewed_at_snapshot, policy_reviewed_by_snapshot,
                 job_status, idempotency_key, requested_scope, created_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'queued', %s, %s, %s)
            """,
            (
                job_id,
                provider_id,
                provider["adapter_version"],
                provider["provider_schema_version"],
                provider["mapping_version"],
                provider["license_reference"],
                provider["permitted_uses"],
                provider["attribution_required"],
                provider["attribution_text"],
                provider["license_valid_until"],
                provider["policy_reviewed_at"],
                provider["policy_reviewed_by"],
                body.idempotency_key.strip(),
                Jsonb(body.requested_scope),
                actor.participant_id,
            ),
        )
        connection.execute(
            """
            INSERT INTO catalog.import_job_transition
                (import_job_id, previous_status, new_status, actor_id, reason)
            VALUES (%s, NULL, 'queued', %s, %s)
            """,
            (job_id, actor.participant_id, "Import job created and queued by catalog operator."),
        )
        record_event(
            connection,
            event_type="catalog.import_job.created",
            aggregate_type="catalog_import_job",
            aggregate_id=job_id,
            actor_id=actor.participant_id,
            payload={"provider_id": str(provider_id), "job_status": "queued"},
        )

    return {"import_job_id": str(job_id), "job_status": "queued", "replayed": False}


@router.post("/import-jobs/{job_id}/start")
def start_import_job(
    job_id: UUID,
    actor: Annotated[Actor, Depends(CATALOG_ADMIN)],
    connection: Annotated[Connection, Depends(get_connection)],
    response: Response,
) -> dict:
    with connection.transaction():
        job = connection.execute(
            """
            SELECT job.import_job_id, job.job_status, provider.*
              FROM catalog.import_job job
              JOIN catalog.data_provider provider ON provider.provider_id = job.provider_id
             WHERE job.import_job_id = %s
             FOR UPDATE OF job, provider
            """,
            (job_id,),
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="Catalog import job not found.")
        if job["job_status"] == "running":
            response.status_code = status.HTTP_200_OK
            return {"import_job_id": str(job_id), "job_status": "running", "replayed": True}
        if job["job_status"] != "queued":
            raise HTTPException(status_code=409, detail="Only a queued import job can be started.")
        _require_import_permission(job)
        connection.execute(
            """
            UPDATE catalog.import_job
               SET job_status = 'running', started_at = clock_timestamp()
             WHERE import_job_id = %s
            """,
            (job_id,),
        )
        connection.execute(
            """
            INSERT INTO catalog.import_job_transition
                (import_job_id, previous_status, new_status, actor_id, reason)
            VALUES (%s, 'queued', 'running', %s, %s)
            """,
            (job_id, actor.participant_id, "Catalog operator started the bounded import job."),
        )
        record_event(
            connection,
            event_type="catalog.import_job.started",
            aggregate_type="catalog_import_job",
            aggregate_id=job_id,
            actor_id=actor.participant_id,
            payload={"job_status": "running"},
        )

    return {"import_job_id": str(job_id), "job_status": "running", "replayed": False}


@router.post("/import-jobs/{job_id}/records", status_code=status.HTTP_201_CREATED)
def receive_import_record(
    job_id: UUID,
    body: CatalogImportRecordCreate,
    actor: Annotated[Actor, Depends(CATALOG_ADMIN)],
    connection: Annotated[Connection, Depends(get_connection)],
    response: Response,
) -> dict:
    canonical_payload = json.dumps(
        body.raw_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    content_hash = hashlib.sha256(canonical_payload).hexdigest()

    with connection.transaction():
        job = connection.execute(
            """
            SELECT job.import_job_id, job.job_status, provider.provider_id, provider.source_id,
                   job.adapter_version_snapshot, job.mapping_version_snapshot,
                   provider.policy_status, provider.permitted_uses,
                   provider.license_valid_until, provider.enabled
              FROM catalog.import_job job
              JOIN catalog.data_provider provider ON provider.provider_id = job.provider_id
             WHERE job.import_job_id = %s
             FOR UPDATE OF job, provider
            """,
            (job_id,),
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="Catalog import job not found.")
        if job["job_status"] != "running":
            raise HTTPException(status_code=409, detail="Import records can only be received by a running job.")
        _require_import_permission(job)

        external_record_id = body.external_record_id.strip()
        existing = connection.execute(
            """
            SELECT import_record_id, source_record_id
              FROM catalog.provider_import_record
             WHERE import_job_id = %s
               AND external_record_id = %s
               AND content_hash = %s
            """,
            (job_id, external_record_id, content_hash),
        ).fetchone()
        if existing is not None:
            response.status_code = status.HTTP_200_OK
            return {
                "import_record_id": str(existing["import_record_id"]),
                "source_record_id": str(existing["source_record_id"]),
                "content_hash": content_hash,
                "replayed": True,
            }

        source_record = connection.execute(
            """
            SELECT source_record_id
              FROM evidence.source_record
             WHERE source_id = %s
               AND external_record_id = %s
               AND content_hash = %s
             ORDER BY recorded_at
             LIMIT 1
            """,
            (job["source_id"], external_record_id, content_hash),
        ).fetchone()
        if source_record is None:
            source_record_id = uuid4()
            connection.execute(
                """
                INSERT INTO evidence.source_record
                    (source_record_id, source_id, external_record_id, retrieved_at, payload, content_hash)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    source_record_id,
                    job["source_id"],
                    external_record_id,
                    body.retrieved_at,
                    Jsonb(body.raw_payload),
                    content_hash,
                ),
            )
        else:
            source_record_id = source_record["source_record_id"]

        import_record_id = uuid4()
        connection.execute(
            """
            INSERT INTO catalog.provider_import_record
                (import_record_id, import_job_id, source_record_id, external_record_id,
                 provider_record_version, content_hash, adapter_version, mapping_version)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                import_record_id,
                job_id,
                source_record_id,
                external_record_id,
                body.provider_record_version,
                content_hash,
                job["adapter_version_snapshot"],
                job["mapping_version_snapshot"],
            ),
        )
        record_event(
            connection,
            event_type="catalog.import_record.received",
            aggregate_type="catalog_import_job",
            aggregate_id=job_id,
            actor_id=actor.participant_id,
            payload={
                "import_record_id": str(import_record_id),
                "source_record_id": str(source_record_id),
                "external_record_id": external_record_id,
                "content_hash": content_hash,
                "mapping_version": job["mapping_version_snapshot"],
            },
        )

    return {
        "import_record_id": str(import_record_id),
        "source_record_id": str(source_record_id),
        "content_hash": content_hash,
        "replayed": False,
    }


@router.post("/import-jobs/{job_id}/complete")
def complete_import_job(
    job_id: UUID,
    body: CatalogImportJobComplete,
    actor: Annotated[Actor, Depends(CATALOG_ADMIN)],
    connection: Annotated[Connection, Depends(get_connection)],
    response: Response,
) -> dict:
    with connection.transaction():
        job = connection.execute(
            "SELECT job_status FROM catalog.import_job WHERE import_job_id = %s FOR UPDATE",
            (job_id,),
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="Catalog import job not found.")
        if job["job_status"] == body.outcome:
            response.status_code = status.HTTP_200_OK
            return {"import_job_id": str(job_id), "job_status": body.outcome, "replayed": True}
        if job["job_status"] != "running":
            raise HTTPException(status_code=409, detail="Only a running import job can be completed.")
        connection.execute(
            """
            UPDATE catalog.import_job
               SET job_status = %s, completion_note = %s, completed_at = clock_timestamp()
             WHERE import_job_id = %s
            """,
            (body.outcome, body.reason.strip(), job_id),
        )
        connection.execute(
            """
            INSERT INTO catalog.import_job_transition
                (import_job_id, previous_status, new_status, actor_id, reason)
            VALUES (%s, 'running', %s, %s, %s)
            """,
            (job_id, body.outcome, actor.participant_id, body.reason.strip()),
        )
        record_event(
            connection,
            event_type="catalog.import_job.completed",
            aggregate_type="catalog_import_job",
            aggregate_id=job_id,
            actor_id=actor.participant_id,
            payload={"job_status": body.outcome},
        )

    return {"import_job_id": str(job_id), "job_status": body.outcome, "replayed": False}


@router.get("/import-jobs/{job_id}")
def get_import_job(
    job_id: UUID,
    actor: Annotated[Actor, Depends(CATALOG_ADMIN)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    del actor
    job = connection.execute(
        """
        SELECT job.import_job_id, job.provider_id, provider.provider_code,
               job.job_status, job.requested_scope, job.source_cursor, job.completion_note,
               job.created_by, job.created_at, job.started_at, job.completed_at,
               job.adapter_version_snapshot, job.provider_schema_version_snapshot,
               job.mapping_version_snapshot, job.license_reference_snapshot,
               job.permitted_uses_snapshot, job.attribution_required_snapshot,
               job.attribution_text_snapshot, job.license_valid_until_snapshot,
               job.policy_reviewed_at_snapshot, job.policy_reviewed_by_snapshot,
               count(record.import_record_id) AS received_records
          FROM catalog.import_job job
          JOIN catalog.data_provider provider ON provider.provider_id = job.provider_id
          LEFT JOIN catalog.provider_import_record record ON record.import_job_id = job.import_job_id
         WHERE job.import_job_id = %s
         GROUP BY job.import_job_id, provider.provider_code
        """,
        (job_id,),
    ).fetchone()
    if job is None:
        raise HTTPException(status_code=404, detail="Catalog import job not found.")
    return job


@router.get("/import-jobs/{job_id}/records")
def list_import_records(
    job_id: UUID,
    actor: Annotated[Actor, Depends(CATALOG_ADMIN)],
    connection: Annotated[Connection, Depends(get_connection)],
    limit: int = 100,
) -> list[dict]:
    del actor
    limit = max(1, min(limit, 200))
    exists = connection.execute(
        "SELECT 1 FROM catalog.import_job WHERE import_job_id = %s",
        (job_id,),
    ).fetchone()
    if exists is None:
        raise HTTPException(status_code=404, detail="Catalog import job not found.")
    return connection.execute(
        """
        SELECT record.import_record_id, record.source_record_id, record.external_record_id,
               record.provider_record_version, record.content_hash, record.adapter_version,
               record.mapping_version, record.received_at, source_record.payload
          FROM catalog.provider_import_record record
          JOIN evidence.source_record source_record
            ON source_record.source_record_id = record.source_record_id
         WHERE record.import_job_id = %s
         ORDER BY record.received_at, record.import_record_id
         LIMIT %s
        """,
        (job_id, limit),
    ).fetchall()
