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
    IF TG_OP = 'INSERT' THEN
        IF NEW.identity_status = 'merged' THEN
            RAISE EXCEPTION 'A vehicle identity must be created before it can be merged by a redirect decision'
                USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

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
    BEFORE INSERT OR UPDATE OF identity_status ON identity.vehicle_unit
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


INSERT INTO evidence.predicate
    (predicate_code, display_name, value_type, unit_dimension, unit_required, description)
VALUES
    ('vehicle.vin', 'Vehicle identification number', 'text', NULL, FALSE,
     'Manufacturer-assigned VIN asserted for a physical vehicle'),
    ('vehicle.chassis_number', 'Chassis number', 'text', NULL, FALSE,
     'Chassis identifier asserted for a physical vehicle'),
    ('vehicle.engine_number', 'Engine number', 'text', NULL, FALSE,
     'Engine identifier asserted for a physical vehicle')
ON CONFLICT (predicate_code) DO NOTHING;

CREATE TABLE identity.identifier_assignment_status_history (
    status_history_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    assignment_id UUID NOT NULL
        REFERENCES identity.vehicle_identifier_assignment(assignment_id),
    previous_status TEXT NOT NULL,
    new_status TEXT NOT NULL,
    changed_by UUID REFERENCES participants.participant(entity_id),
    evidence_assertion_id UUID REFERENCES evidence.assertion(assertion_id),
    change_note TEXT NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX identifier_assignment_status_history_time_idx
    ON identity.identifier_assignment_status_history (assignment_id, changed_at DESC);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
          FROM identity.vehicle_identifier_assignment assignment
         WHERE assignment.verification_status = 'verified'
           AND (
               assignment.evidence_assertion_id IS NULL
               OR NOT EXISTS (
                   SELECT 1
                     FROM evidence.assertion assertion
                    WHERE assertion.assertion_id = assignment.evidence_assertion_id
                      AND assertion.epistemic_status = 'verified'
                      AND identity.resolve_canonical_vehicle_id(assertion.subject_entity_id)
                          = identity.resolve_canonical_vehicle_id(assignment.vehicle_id)
               )
           )
    ) THEN
        RAISE EXCEPTION
            'Existing verified identifier assignments without matching verified evidence require manual remediation before migration 0016'
            USING ERRCODE = '23514';
    END IF;
END;
$$;

CREATE FUNCTION identity.require_evidence_for_verified_identifier() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    assertion_subject UUID;
    assertion_predicate TEXT;
    assertion_status TEXT;
    expected_predicate TEXT;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.verification_status = 'verified' THEN
            RAISE EXCEPTION 'Identifier assignments must enter as unverified and pass the evidence-backed review workflow'
                USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.verification_status = 'verified'
       AND NEW.verification_status NOT IN ('verified', 'disputed', 'superseded') THEN
        RAISE EXCEPTION 'A verified identifier cannot be silently downgraded or returned to unverified'
            USING ERRCODE = '55000';
    END IF;

    IF NEW.verification_status = 'verified'
       AND OLD.verification_status NOT IN ('unverified', 'disputed') THEN
        RAISE EXCEPTION 'Only an unverified or disputed identifier can enter verified status'
            USING ERRCODE = '55000';
    END IF;

    IF NEW.verification_status = 'verified'
       AND NEW.verified_by IS DISTINCT FROM NULLIF(current_setting('doc01.actor_id', TRUE), '')::UUID THEN
        RAISE EXCEPTION 'Identifier verification must be attributed to the active authenticated reviewer'
            USING ERRCODE = '23514';
    END IF;

    IF NEW.verification_status = 'verified'
       AND OLD.verification_status IS DISTINCT FROM 'verified' THEN
        IF NEW.verified_by IS NULL OR NEW.verified_at IS NULL OR NEW.evidence_assertion_id IS NULL THEN
            RAISE EXCEPTION 'A verified identifier requires a reviewer, timestamp and evidence assertion'
                USING ERRCODE = '23514';
        END IF;

        SELECT CASE identifier.identifier_type
                   WHEN 'vin' THEN 'vehicle.vin'
                   WHEN 'chassis_number' THEN 'vehicle.chassis_number'
                   WHEN 'registration_plate' THEN 'vehicle.registration_number'
                   WHEN 'engine_number' THEN 'vehicle.engine_number'
                   ELSE NULL
               END
          INTO expected_predicate
          FROM identity.vehicle_identifier_assignment assignment
          JOIN identity.vehicle_identifier identifier USING (identifier_id)
         WHERE assignment.assignment_id = NEW.assignment_id;

        IF expected_predicate IS NULL THEN
            RAISE EXCEPTION 'This identifier type does not yet support evidence-backed verification'
                USING ERRCODE = '23514';
        END IF;

        SELECT subject_entity_id, predicate_code, epistemic_status
          INTO assertion_subject, assertion_predicate, assertion_status
          FROM evidence.assertion
         WHERE assertion_id = NEW.evidence_assertion_id;

        IF assertion_subject IS NULL
           OR assertion_predicate IS DISTINCT FROM expected_predicate
           OR assertion_status IS DISTINCT FROM 'verified'
           OR identity.resolve_canonical_vehicle_id(assertion_subject)
                IS DISTINCT FROM identity.resolve_canonical_vehicle_id(NEW.vehicle_id) THEN
            RAISE EXCEPTION 'Identifier verification evidence must be a verified assertion of the matching identifier type for this vehicle'
                USING ERRCODE = '23514';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER identifier_verification_requires_evidence
    BEFORE INSERT OR UPDATE OF verification_status ON identity.vehicle_identifier_assignment
    FOR EACH ROW EXECUTE FUNCTION identity.require_evidence_for_verified_identifier();

CREATE FUNCTION identity.capture_identifier_assignment_status() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    actor_value UUID;
    reason_value TEXT;
BEGIN
    IF OLD.verification_status IS NOT DISTINCT FROM NEW.verification_status THEN
        RETURN NEW;
    END IF;

    actor_value := NULLIF(current_setting('doc01.actor_id', TRUE), '')::UUID;
    reason_value := NULLIF(current_setting('doc01.status_reason', TRUE), '');

    INSERT INTO identity.identifier_assignment_status_history
        (assignment_id, previous_status, new_status, changed_by,
         evidence_assertion_id, change_note)
    VALUES (
        NEW.assignment_id,
        OLD.verification_status,
        NEW.verification_status,
        COALESCE(actor_value, NEW.verified_by, NEW.assigned_by),
        NEW.evidence_assertion_id,
        COALESCE(reason_value, 'Identifier verification status changed')
    );
    RETURN NEW;
END;
$$;

CREATE TRIGGER identifier_assignment_status_history_capture
    AFTER UPDATE OF verification_status ON identity.vehicle_identifier_assignment
    FOR EACH ROW EXECUTE FUNCTION identity.capture_identifier_assignment_status();

CREATE TRIGGER identifier_assignment_status_history_immutable
    BEFORE UPDATE OR DELETE ON identity.identifier_assignment_status_history
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();


CREATE FUNCTION identity.prevent_identifier_assignment_rewrite() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(
        NEW.identifier_id,
        NEW.vehicle_id,
        NEW.valid_during,
        NEW.recorded_during,
        NEW.assigned_by,
        NEW.created_at
    ) IS DISTINCT FROM ROW(
        OLD.identifier_id,
        OLD.vehicle_id,
        OLD.valid_during,
        OLD.recorded_during,
        OLD.assigned_by,
        OLD.created_at
    ) THEN
        RAISE EXCEPTION 'Identifier assignment identity, scope and provenance are immutable'
            USING ERRCODE = '55000';
    END IF;

    IF OLD.verification_status = 'verified' THEN
        IF NEW.verification_status NOT IN ('verified', 'disputed', 'superseded') THEN
            RAISE EXCEPTION 'A verified identifier can only remain verified, be disputed or be superseded'
                USING ERRCODE = '55000';
        END IF;

        IF ROW(NEW.verified_by, NEW.verified_at, NEW.evidence_assertion_id)
           IS DISTINCT FROM ROW(OLD.verified_by, OLD.verified_at, OLD.evidence_assertion_id) THEN
            RAISE EXCEPTION 'Verified identifier evidence and reviewer provenance are immutable'
                USING ERRCODE = '55000';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER identifier_assignment_provenance_immutable
    BEFORE UPDATE ON identity.vehicle_identifier_assignment
    FOR EACH ROW EXECUTE FUNCTION identity.prevent_identifier_assignment_rewrite();


CREATE INDEX vehicle_identifier_normalized_issuer_lookup_idx
    ON identity.vehicle_identifier (
        identifier_type,
        lower(btrim(issuing_authority)),
        jurisdiction_id,
        normalized_value
    );
