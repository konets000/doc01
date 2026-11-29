-- DOC01 migration 0016: deterministic identity matching, explainable candidates and safe redirects.

CREATE TABLE identity.input_identifier (
    input_identifier_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    input_record_id UUID NOT NULL REFERENCES identity.input_record(input_record_id),
    identifier_type TEXT NOT NULL
        CHECK (identifier_type IN (
            'vin', 'chassis_number', 'registration_plate', 'engine_number', 'provider_id', 'other'
        )),
    issuing_authority TEXT NOT NULL,
    jurisdiction_id UUID REFERENCES core.jurisdiction(jurisdiction_id),
    original_value TEXT NOT NULL,
    normalized_value TEXT NOT NULL,
    normalization_version INTEGER NOT NULL DEFAULT 1 CHECK (normalization_version > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE NULLS NOT DISTINCT (
        input_record_id,
        identifier_type,
        issuing_authority,
        jurisdiction_id,
        normalized_value
    )
);
CREATE INDEX input_identifier_lookup_idx
    ON identity.input_identifier
        (identifier_type, issuing_authority, jurisdiction_id, normalized_value);

ALTER TABLE identity.candidate
    ADD COLUMN match_reasons JSONB NOT NULL DEFAULT '[]'::JSONB
        CHECK (jsonb_typeof(match_reasons) = 'array'),
    ADD COLUMN matching_version INTEGER NOT NULL DEFAULT 1
        CHECK (matching_version > 0);

ALTER TABLE identity.decision
    ADD COLUMN decision_source TEXT NOT NULL DEFAULT 'reviewer'
        CHECK (decision_source IN ('automatic', 'reviewer', 'system')),
    ADD COLUMN decision_metadata JSONB NOT NULL DEFAULT '{}'::JSONB
        CHECK (jsonb_typeof(decision_metadata) = 'object');

CREATE INDEX resolution_case_status_time_idx
    ON identity.resolution_case (case_status, created_at DESC);

CREATE INDEX candidate_vehicle_score_idx
    ON identity.candidate (vehicle_id, score DESC);

CREATE FUNCTION identity.prevent_resolution_decision_rewrite() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Identity decisions are immutable; append a subsequent decision'
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER identity_decision_immutable
    BEFORE UPDATE OR DELETE ON identity.decision
    FOR EACH ROW EXECUTE FUNCTION identity.prevent_resolution_decision_rewrite();

CREATE TABLE identity.vehicle_redirect (
    redirected_vehicle_id UUID PRIMARY KEY REFERENCES identity.vehicle_unit(entity_id),
    canonical_vehicle_id UUID NOT NULL REFERENCES identity.vehicle_unit(entity_id),
    decision_id UUID NOT NULL UNIQUE REFERENCES identity.decision(decision_id),
    rationale TEXT NOT NULL CHECK (length(trim(rationale)) >= 12),
    redirected_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    redirected_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (redirected_vehicle_id <> canonical_vehicle_id)
);
CREATE INDEX vehicle_redirect_canonical_idx
    ON identity.vehicle_redirect (canonical_vehicle_id);

CREATE FUNCTION identity.validate_vehicle_redirect() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    decision_case UUID;
    decision_outcome TEXT;
    decision_vehicle UUID;
    redirected_status TEXT;
    canonical_status TEXT;
BEGIN
    SELECT resolution_case_id, outcome, selected_vehicle_id
      INTO decision_case, decision_outcome, decision_vehicle
      FROM identity.decision
     WHERE decision_id = NEW.decision_id;

    IF decision_outcome IS DISTINCT FROM 'matched_existing'
       OR decision_vehicle IS DISTINCT FROM NEW.canonical_vehicle_id THEN
        RAISE EXCEPTION 'A vehicle redirect requires a matched-existing decision selecting the canonical vehicle'
            USING ERRCODE = '23514';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM identity.candidate
         WHERE resolution_case_id = decision_case
           AND vehicle_id = NEW.redirected_vehicle_id
    ) OR NOT EXISTS (
        SELECT 1
          FROM identity.candidate
         WHERE resolution_case_id = decision_case
           AND vehicle_id = NEW.canonical_vehicle_id
    ) THEN
        RAISE EXCEPTION 'Both vehicle identities must be candidates in the redirect decision case'
            USING ERRCODE = '23514';
    END IF;

    SELECT identity_status INTO redirected_status
      FROM identity.vehicle_unit
     WHERE entity_id = NEW.redirected_vehicle_id
     FOR UPDATE;

    SELECT identity_status INTO canonical_status
      FROM identity.vehicle_unit
     WHERE entity_id = NEW.canonical_vehicle_id
     FOR UPDATE;

    IF redirected_status IS NULL OR canonical_status IS NULL THEN
        RAISE EXCEPTION 'Both vehicle identities must exist'
            USING ERRCODE = '23503';
    END IF;
    IF redirected_status = 'merged' OR canonical_status = 'merged' THEN
        RAISE EXCEPTION 'Redirects must point directly between non-merged identities'
            USING ERRCODE = '23514';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM identity.vehicle_redirect redirect
         WHERE redirect.redirected_vehicle_id = NEW.canonical_vehicle_id
            OR redirect.redirected_vehicle_id = NEW.redirected_vehicle_id
            OR redirect.canonical_vehicle_id = NEW.redirected_vehicle_id
    ) THEN
        RAISE EXCEPTION 'Redirect chains are not allowed; choose the existing canonical identity'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER vehicle_redirect_validation
    BEFORE INSERT ON identity.vehicle_redirect
    FOR EACH ROW EXECUTE FUNCTION identity.validate_vehicle_redirect();

CREATE FUNCTION identity.mark_redirected_vehicle_merged() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE identity.vehicle_unit
       SET identity_status = 'merged'
     WHERE entity_id = NEW.redirected_vehicle_id;
    RETURN NEW;
END;
$$;

CREATE TRIGGER vehicle_redirect_marks_source_merged
    AFTER INSERT ON identity.vehicle_redirect
    FOR EACH ROW EXECUTE FUNCTION identity.mark_redirected_vehicle_merged();

CREATE FUNCTION identity.protect_vehicle_merged_status() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.identity_status = 'merged' AND NEW.identity_status <> 'merged' THEN
        RAISE EXCEPTION 'A merged vehicle identity cannot be reopened'
            USING ERRCODE = '55000';
    END IF;

    IF NEW.identity_status = 'merged' AND NOT EXISTS (
        SELECT 1
          FROM identity.vehicle_redirect
         WHERE redirected_vehicle_id = NEW.entity_id
    ) THEN
        RAISE EXCEPTION 'A vehicle identity can be marked merged only with a redirect record'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER vehicle_unit_merged_status_guard
    BEFORE UPDATE OF identity_status ON identity.vehicle_unit
    FOR EACH ROW EXECUTE FUNCTION identity.protect_vehicle_merged_status();

CREATE TRIGGER vehicle_redirect_immutable
    BEFORE UPDATE OR DELETE ON identity.vehicle_redirect
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();

CREATE FUNCTION identity.resolve_canonical_vehicle_id(requested_vehicle_id UUID)
RETURNS UUID
LANGUAGE SQL
STABLE
AS $$
    SELECT COALESCE(
        (
            SELECT redirect.canonical_vehicle_id
              FROM identity.vehicle_redirect redirect
             WHERE redirect.redirected_vehicle_id = requested_vehicle_id
        ),
        requested_vehicle_id
    )
$$;


CREATE TABLE identity.resolution_case_event (
    resolution_case_event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    resolution_case_id UUID NOT NULL REFERENCES identity.resolution_case(resolution_case_id),
    event_type TEXT NOT NULL,
    actor_id UUID REFERENCES participants.participant(entity_id),
    payload JSONB NOT NULL DEFAULT '{}'::JSONB
        CHECK (jsonb_typeof(payload) = 'object'),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX resolution_case_event_time_idx
    ON identity.resolution_case_event (resolution_case_id, recorded_at DESC);

CREATE TRIGGER resolution_case_event_immutable
    BEFORE UPDATE OR DELETE ON identity.resolution_case_event
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();


CREATE FUNCTION identity.vehicle_alias_ids(target_vehicle_id UUID)
RETURNS UUID[]
LANGUAGE SQL
STABLE
AS $$
    SELECT COALESCE(array_agg(alias.vehicle_id ORDER BY alias.vehicle_id), ARRAY[]::UUID[])
      FROM (
          SELECT target_vehicle_id AS vehicle_id
          UNION
          SELECT redirect.redirected_vehicle_id
            FROM identity.vehicle_redirect redirect
           WHERE redirect.canonical_vehicle_id = target_vehicle_id
      ) alias
$$;
