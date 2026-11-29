-- DOC01 migration 0023: governed catalog providers and immutable import provenance.

INSERT INTO core.entity_type (entity_type_code, description) VALUES
    ('catalog_data_provider', 'Registered external automotive catalog data provider'),
    ('catalog_import_job', 'Operator-invoked catalog provider import job')
ON CONFLICT (entity_type_code) DO NOTHING;

CREATE TABLE catalog.data_provider (
    provider_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    source_id UUID NOT NULL UNIQUE REFERENCES evidence.source(source_id),
    provider_code TEXT NOT NULL UNIQUE
        CHECK (provider_code ~ '^[a-z0-9][a-z0-9._-]{1,63}$'),
    display_name TEXT NOT NULL,
    adapter_name TEXT NOT NULL,
    adapter_version TEXT NOT NULL,
    provider_schema_version TEXT,
    mapping_version TEXT NOT NULL,
    credential_reference TEXT,
    policy_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (policy_status IN ('pending', 'approved', 'restricted', 'revoked')),
    license_reference TEXT,
    permitted_uses TEXT[] NOT NULL DEFAULT '{}'
        CHECK (permitted_uses <@ ARRAY[
            'collect', 'store', 'normalize', 'display', 'redistribute', 'attribute'
        ]::TEXT[]),
    attribution_required BOOLEAN NOT NULL DEFAULT FALSE,
    attribution_text TEXT,
    license_valid_until TIMESTAMPTZ,
    policy_reviewed_at TIMESTAMPTZ,
    policy_reviewed_by UUID REFERENCES participants.participant(entity_id),
    policy_review_note TEXT,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (
        policy_status <> 'approved'
        OR (
            license_reference IS NOT NULL
            AND length(trim(license_reference)) > 0
            AND 'collect' = ANY(permitted_uses)
            AND 'store' = ANY(permitted_uses)
            AND policy_reviewed_at IS NOT NULL
            AND policy_reviewed_by IS NOT NULL
            AND policy_review_note IS NOT NULL
            AND length(trim(policy_review_note)) >= 12
        )
    ),
    CHECK (NOT enabled OR policy_status = 'approved'),
    CHECK (
        NOT attribution_required
        OR (attribution_text IS NOT NULL AND length(trim(attribution_text)) > 0)
    )
);
CREATE FUNCTION catalog.require_data_provider_entity_type() RETURNS TRIGGER
LANGUAGE plpgsql AS $doc01_entity_guard$
DECLARE
    actual_type TEXT;
BEGIN
    SELECT entity_type_code INTO actual_type
      FROM core.entity
     WHERE entity_id = NEW.provider_id;

    IF actual_type IS DISTINCT FROM 'catalog_data_provider' THEN
        RAISE EXCEPTION 'Provider % must have core entity type catalog_data_provider', NEW.provider_id
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$doc01_entity_guard$;

CREATE TRIGGER data_provider_entity_type_check
    BEFORE INSERT OR UPDATE ON catalog.data_provider
    FOR EACH ROW EXECUTE FUNCTION catalog.require_data_provider_entity_type();

CREATE INDEX data_provider_policy_idx
    ON catalog.data_provider (policy_status, enabled, provider_code);

CREATE TABLE catalog.provider_policy_history (
    policy_history_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID NOT NULL REFERENCES catalog.data_provider(provider_id),
    policy_status TEXT NOT NULL
        CHECK (policy_status IN ('pending', 'approved', 'restricted', 'revoked')),
    license_reference TEXT,
    permitted_uses TEXT[] NOT NULL DEFAULT '{}'
        CHECK (permitted_uses <@ ARRAY[
            'collect', 'store', 'normalize', 'display', 'redistribute', 'attribute'
        ]::TEXT[]),
    attribution_required BOOLEAN NOT NULL,
    attribution_text TEXT,
    license_valid_until TIMESTAMPTZ,
    reviewed_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    reason TEXT NOT NULL CHECK (length(trim(reason)) >= 12),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (
        NOT attribution_required
        OR (attribution_text IS NOT NULL AND length(trim(attribution_text)) > 0)
    )
);
CREATE INDEX provider_policy_history_time_idx
    ON catalog.provider_policy_history (provider_id, recorded_at DESC);

CREATE TABLE catalog.import_job (
    import_job_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    provider_id UUID NOT NULL REFERENCES catalog.data_provider(provider_id),
    adapter_version_snapshot TEXT NOT NULL,
    provider_schema_version_snapshot TEXT,
    mapping_version_snapshot TEXT NOT NULL,
    license_reference_snapshot TEXT NOT NULL,
    permitted_uses_snapshot TEXT[] NOT NULL,
    attribution_required_snapshot BOOLEAN NOT NULL,
    attribution_text_snapshot TEXT,
    license_valid_until_snapshot TIMESTAMPTZ,
    policy_reviewed_at_snapshot TIMESTAMPTZ NOT NULL,
    policy_reviewed_by_snapshot UUID NOT NULL REFERENCES participants.participant(entity_id),
    job_status TEXT NOT NULL DEFAULT 'queued'
        CHECK (job_status IN ('queued', 'running', 'completed', 'partial', 'failed', 'cancelled')),
    idempotency_key TEXT NOT NULL CHECK (length(trim(idempotency_key)) BETWEEN 8 AND 128),
    requested_scope JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(requested_scope) = 'object'),
    source_cursor TEXT,
    completion_note TEXT,
    created_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    UNIQUE (provider_id, idempotency_key),
    CHECK (
        (job_status IN ('queued', 'running') AND completed_at IS NULL)
        OR
        (job_status IN ('completed', 'partial', 'failed', 'cancelled') AND completed_at IS NOT NULL)
    ),
    CHECK (job_status <> 'running' OR started_at IS NOT NULL)
);
CREATE FUNCTION catalog.require_import_job_entity_type() RETURNS TRIGGER
LANGUAGE plpgsql AS $doc01_entity_guard$
DECLARE
    actual_type TEXT;
BEGIN
    SELECT entity_type_code INTO actual_type
      FROM core.entity
     WHERE entity_id = NEW.import_job_id;

    IF actual_type IS DISTINCT FROM 'catalog_import_job' THEN
        RAISE EXCEPTION 'Import job % must have core entity type catalog_import_job', NEW.import_job_id
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$doc01_entity_guard$;

CREATE TRIGGER import_job_entity_type_check
    BEFORE INSERT OR UPDATE ON catalog.import_job
    FOR EACH ROW EXECUTE FUNCTION catalog.require_import_job_entity_type();

CREATE INDEX catalog_import_job_provider_status_idx
    ON catalog.import_job (provider_id, job_status, created_at DESC);

CREATE TABLE catalog.import_job_transition (
    transition_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    import_job_id UUID NOT NULL REFERENCES catalog.import_job(import_job_id),
    previous_status TEXT,
    new_status TEXT NOT NULL
        CHECK (new_status IN ('queued', 'running', 'completed', 'partial', 'failed', 'cancelled')),
    actor_id UUID REFERENCES participants.participant(entity_id),
    reason TEXT NOT NULL CHECK (length(trim(reason)) >= 12),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX catalog_import_job_transition_time_idx
    ON catalog.import_job_transition (import_job_id, recorded_at);

CREATE TABLE catalog.provider_import_record (
    import_record_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    import_job_id UUID NOT NULL REFERENCES catalog.import_job(import_job_id),
    source_record_id UUID NOT NULL REFERENCES evidence.source_record(source_record_id),
    external_record_id TEXT NOT NULL CHECK (length(trim(external_record_id)) > 0),
    provider_record_version TEXT,
    content_hash CHAR(64) NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    adapter_version TEXT NOT NULL,
    mapping_version TEXT NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (import_job_id, external_record_id, content_hash),
    UNIQUE (source_record_id, import_job_id)
);
CREATE INDEX provider_import_record_external_idx
    ON catalog.provider_import_record (external_record_id, received_at DESC);

CREATE FUNCTION catalog.prevent_import_record_mutation() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Catalog provider import records are immutable; create a new observation'
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER provider_import_record_immutable
    BEFORE UPDATE OR DELETE ON catalog.provider_import_record
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_import_record_mutation();

CREATE FUNCTION catalog.prevent_imported_source_record_mutation() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1
          FROM catalog.provider_import_record
         WHERE source_record_id = OLD.source_record_id
    ) THEN
        RAISE EXCEPTION 'A source record used by catalog ingestion is immutable'
            USING ERRCODE = '55000';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER imported_source_record_immutable
    BEFORE UPDATE OR DELETE ON evidence.source_record
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_imported_source_record_mutation();

CREATE FUNCTION catalog.prevent_policy_history_mutation() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Provider policy history is immutable; append a new policy decision'
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER provider_policy_history_immutable
    BEFORE UPDATE OR DELETE ON catalog.provider_policy_history
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_policy_history_mutation();

CREATE FUNCTION catalog.prevent_job_transition_mutation() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Import job transition history is immutable'
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER import_job_transition_immutable
    BEFORE UPDATE OR DELETE ON catalog.import_job_transition
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_job_transition_mutation();
