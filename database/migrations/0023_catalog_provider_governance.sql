-- DOC01 migration 0023: governed catalog-provider registration and versioned usage policies.

CREATE TABLE catalog.provider (
    provider_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    source_id UUID NOT NULL UNIQUE REFERENCES evidence.source(source_id),
    provider_code TEXT NOT NULL UNIQUE
        CHECK (provider_code ~ '^[a-z0-9][a-z0-9_-]{1,62}$'),
    created_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE catalog.provider_usage_policy_version (
    policy_version_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID NOT NULL REFERENCES catalog.provider(provider_id),
    policy_version INTEGER NOT NULL CHECK (policy_version > 0),
    license_name TEXT NOT NULL CHECK (length(trim(license_name)) > 0),
    license_url TEXT,
    terms_url TEXT NOT NULL CHECK (length(trim(terms_url)) > 0),
    terms_sha256 CHAR(64) NOT NULL CHECK (terms_sha256 ~ '^[0-9a-f]{64}$'),
    collection_allowed BOOLEAN NOT NULL,
    storage_allowed BOOLEAN NOT NULL,
    normalization_allowed BOOLEAN NOT NULL,
    display_allowed BOOLEAN NOT NULL,
    redistribution_allowed BOOLEAN NOT NULL,
    attribution_required BOOLEAN NOT NULL DEFAULT FALSE,
    attribution_text TEXT,
    retention_days INTEGER CHECK (retention_days IS NULL OR retention_days > 0),
    effective_during TSTZRANGE NOT NULL,
    created_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (provider_id, policy_version),
    CHECK (core.is_valid_tstzrange(effective_during)),
    CHECK (
        (attribution_required AND attribution_text IS NOT NULL
            AND length(trim(attribution_text)) > 0)
        OR (NOT attribution_required AND attribution_text IS NULL)
    )
);
CREATE INDEX provider_usage_policy_provider_version_idx
    ON catalog.provider_usage_policy_version (provider_id, policy_version DESC);

CREATE TABLE catalog.provider_usage_policy_jurisdiction (
    policy_version_id UUID NOT NULL
        REFERENCES catalog.provider_usage_policy_version(policy_version_id),
    jurisdiction_id UUID NOT NULL REFERENCES core.jurisdiction(jurisdiction_id),
    PRIMARY KEY (policy_version_id, jurisdiction_id)
);

CREATE TABLE catalog.provider_usage_policy_decision (
    policy_decision_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    policy_version_id UUID NOT NULL
        REFERENCES catalog.provider_usage_policy_version(policy_version_id),
    decision_code TEXT NOT NULL
        CHECK (decision_code IN ('approved', 'rejected', 'revoked')),
    decided_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    rationale TEXT NOT NULL CHECK (length(trim(rationale)) >= 12),
    decided_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX provider_policy_decision_history_idx
    ON catalog.provider_usage_policy_decision (policy_version_id, decided_at DESC);

CREATE TABLE catalog.provider_mapping_version (
    mapping_version_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID NOT NULL REFERENCES catalog.provider(provider_id),
    adapter_name TEXT NOT NULL CHECK (length(trim(adapter_name)) > 0),
    adapter_version TEXT NOT NULL CHECK (length(trim(adapter_version)) > 0),
    provider_schema_version TEXT,
    mapping_version TEXT NOT NULL CHECK (length(trim(mapping_version)) > 0),
    mapping_definition JSONB NOT NULL
        CHECK (jsonb_typeof(mapping_definition) = 'object'),
    mapping_sha256 CHAR(64) NOT NULL CHECK (mapping_sha256 ~ '^[0-9a-f]{64}
    created_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (provider_id, adapter_name, adapter_version, mapping_version)
);
CREATE INDEX provider_mapping_version_history_idx
    ON catalog.provider_mapping_version
       (provider_id, adapter_name, created_at DESC);

CREATE FUNCTION catalog.hash_provider_mapping_definition() RETURNS TRIGGER
LANGUAGE plpgsql AS $
BEGIN
    NEW.mapping_sha256 := encode(
        digest(convert_to(NEW.mapping_definition::TEXT, 'UTF8'), 'sha256'),
        'hex'
    );
    RETURN NEW;
END;
$;

CREATE TRIGGER provider_mapping_definition_hash
    BEFORE INSERT ON catalog.provider_mapping_version
    FOR EACH ROW EXECUTE FUNCTION catalog.hash_provider_mapping_definition();

-- Governance records are append-only. A correction is a new policy or mapping
-- version; a decision is a new row and never rewrites the earlier decision.
CREATE FUNCTION catalog.prevent_provider_governance_mutation() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION
        'Catalog provider governance records are immutable; create a new version or decision'
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER provider_registration_immutable
    BEFORE UPDATE OR DELETE ON catalog.provider
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_provider_governance_mutation();

CREATE TRIGGER provider_usage_policy_immutable
    BEFORE UPDATE OR DELETE ON catalog.provider_usage_policy_version
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_provider_governance_mutation();

CREATE TRIGGER provider_policy_jurisdiction_immutable
    BEFORE UPDATE OR DELETE ON catalog.provider_usage_policy_jurisdiction
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_provider_governance_mutation();

CREATE TRIGGER provider_policy_decision_immutable
    BEFORE UPDATE OR DELETE ON catalog.provider_usage_policy_decision
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_provider_governance_mutation();

CREATE TRIGGER provider_mapping_version_immutable
    BEFORE UPDATE OR DELETE ON catalog.provider_mapping_version
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_provider_governance_mutation();

CREATE FUNCTION catalog.validate_provider_policy_decision() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    policy_creator UUID;
    previous_decision TEXT;
BEGIN
    -- Serialize decisions for this policy version and enforce two-person review.
    SELECT created_by
      INTO policy_creator
      FROM catalog.provider_usage_policy_version
     WHERE policy_version_id = NEW.policy_version_id
     FOR UPDATE;

    IF policy_creator IS NULL THEN
        RAISE EXCEPTION 'Provider usage policy version does not exist'
            USING ERRCODE = '23503';
    END IF;

    IF NEW.decided_by = policy_creator THEN
        RAISE EXCEPTION 'The policy author cannot approve or reject their own usage policy'
            USING ERRCODE = '23514';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM participants.role_grant
         WHERE participant_id = NEW.decided_by
           AND role_code = 'platform:catalog_admin'
           AND scope_type = 'platform'
           AND scope_id IS NULL
           AND revoked_at IS NULL
           AND valid_during @> NEW.decided_at
    ) THEN
        RAISE EXCEPTION 'A current platform catalog-admin grant is required to decide provider usage policy'
            USING ERRCODE = '23514';
    END IF;

    SELECT decision_code
      INTO previous_decision
      FROM catalog.provider_usage_policy_decision
     WHERE policy_version_id = NEW.policy_version_id
     ORDER BY decided_at DESC, policy_decision_id DESC
     LIMIT 1;

    IF previous_decision IS NULL THEN
        IF NEW.decision_code NOT IN ('approved', 'rejected') THEN
            RAISE EXCEPTION 'A provider usage policy must be approved or rejected before it can be revoked'
                USING ERRCODE = '23514';
        END IF;
    ELSIF previous_decision = 'approved' AND NEW.decision_code = 'revoked' THEN
        NULL;
    ELSE
        RAISE EXCEPTION 'Invalid provider usage policy decision transition from % to %',
            previous_decision, NEW.decision_code
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER provider_policy_decision_transition
    BEFORE INSERT ON catalog.provider_usage_policy_decision
    FOR EACH ROW EXECUTE FUNCTION catalog.validate_provider_policy_decision();

COMMENT ON TABLE catalog.provider IS
    'Registered upstream catalog data providers. Registration does not itself authorize collection or ingestion.';
COMMENT ON TABLE catalog.provider_usage_policy_version IS
    'Immutable, versioned record of provider licensing and permitted uses. A separate decision is required before a version is approved.';
COMMENT ON TABLE catalog.provider_mapping_version IS
    'Immutable adapter and field-mapping contract version. Mapping registration does not mutate canonical catalog facts.';
),
    created_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (provider_id, adapter_name, adapter_version, mapping_version)
);
CREATE INDEX provider_mapping_version_history_idx
    ON catalog.provider_mapping_version
       (provider_id, adapter_name, created_at DESC);

-- Governance records are append-only. A correction is a new policy or mapping
-- version; a decision is a new row and never rewrites the earlier decision.
CREATE FUNCTION catalog.prevent_provider_governance_mutation() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION
        'Catalog provider governance records are immutable; create a new version or decision'
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER provider_registration_immutable
    BEFORE UPDATE OR DELETE ON catalog.provider
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_provider_governance_mutation();

CREATE TRIGGER provider_usage_policy_immutable
    BEFORE UPDATE OR DELETE ON catalog.provider_usage_policy_version
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_provider_governance_mutation();

CREATE TRIGGER provider_policy_jurisdiction_immutable
    BEFORE UPDATE OR DELETE ON catalog.provider_usage_policy_jurisdiction
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_provider_governance_mutation();

CREATE TRIGGER provider_policy_decision_immutable
    BEFORE UPDATE OR DELETE ON catalog.provider_usage_policy_decision
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_provider_governance_mutation();

CREATE TRIGGER provider_mapping_version_immutable
    BEFORE UPDATE OR DELETE ON catalog.provider_mapping_version
    FOR EACH ROW EXECUTE FUNCTION catalog.prevent_provider_governance_mutation();

CREATE FUNCTION catalog.validate_provider_policy_decision() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    policy_creator UUID;
    previous_decision TEXT;
BEGIN
    -- Serialize decisions for this policy version and enforce two-person review.
    SELECT created_by
      INTO policy_creator
      FROM catalog.provider_usage_policy_version
     WHERE policy_version_id = NEW.policy_version_id
     FOR UPDATE;

    IF policy_creator IS NULL THEN
        RAISE EXCEPTION 'Provider usage policy version does not exist'
            USING ERRCODE = '23503';
    END IF;

    IF NEW.decided_by = policy_creator THEN
        RAISE EXCEPTION 'The policy author cannot approve or reject their own usage policy'
            USING ERRCODE = '23514';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM participants.role_grant
         WHERE participant_id = NEW.decided_by
           AND role_code = 'platform:catalog_admin'
           AND scope_type = 'platform'
           AND scope_id IS NULL
           AND revoked_at IS NULL
           AND valid_during @> NEW.decided_at
    ) THEN
        RAISE EXCEPTION 'A current platform catalog-admin grant is required to decide provider usage policy'
            USING ERRCODE = '23514';
    END IF;

    SELECT decision_code
      INTO previous_decision
      FROM catalog.provider_usage_policy_decision
     WHERE policy_version_id = NEW.policy_version_id
     ORDER BY decided_at DESC, policy_decision_id DESC
     LIMIT 1;

    IF previous_decision IS NULL THEN
        IF NEW.decision_code NOT IN ('approved', 'rejected') THEN
            RAISE EXCEPTION 'A provider usage policy must be approved or rejected before it can be revoked'
                USING ERRCODE = '23514';
        END IF;
    ELSIF previous_decision = 'approved' AND NEW.decision_code = 'revoked' THEN
        NULL;
    ELSE
        RAISE EXCEPTION 'Invalid provider usage policy decision transition from % to %',
            previous_decision, NEW.decision_code
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER provider_policy_decision_transition
    BEFORE INSERT ON catalog.provider_usage_policy_decision
    FOR EACH ROW EXECUTE FUNCTION catalog.validate_provider_policy_decision();

COMMENT ON TABLE catalog.provider IS
    'Registered upstream catalog data providers. Registration does not itself authorize collection or ingestion.';
COMMENT ON TABLE catalog.provider_usage_policy_version IS
    'Immutable, versioned record of provider licensing and permitted uses. A separate decision is required before a version is approved.';
COMMENT ON TABLE catalog.provider_mapping_version IS
    'Immutable adapter and field-mapping contract version. Mapping registration does not mutate canonical catalog facts.';
