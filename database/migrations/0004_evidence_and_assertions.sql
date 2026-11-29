-- DOC01 migration 0004: provenance, assertions, evidence artifacts and verification.
CREATE SCHEMA IF NOT EXISTS evidence;

CREATE TABLE evidence.source (
    source_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_type TEXT NOT NULL
        CHECK (source_type IN ('participant_statement', 'dealer_feed', 'government_registry',
            'manufacturer', 'inspection_provider', 'insurance_provider', 'marketplace', 'other')),
    display_name TEXT NOT NULL,
    source_entity_id UUID REFERENCES core.entity(entity_id),
    source_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE evidence.source_record (
    source_record_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id UUID NOT NULL REFERENCES evidence.source(source_id),
    external_record_id TEXT,
    retrieved_at TIMESTAMPTZ,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(payload) = 'object'),
    content_hash CHAR(64),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX source_record_source_time_idx
    ON evidence.source_record (source_id, recorded_at DESC);

CREATE TABLE evidence.evidence_artifact (
    artifact_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT,
    artifact_type TEXT NOT NULL
        CHECK (artifact_type IN ('document', 'image', 'video', 'audio', 'inspection_report', 'other')),
    confidentiality TEXT NOT NULL DEFAULT 'restricted'
        CHECK (confidentiality IN ('public', 'participant_only', 'restricted', 'sensitive')),
    created_by UUID REFERENCES participants.participant(entity_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE evidence.artifact_version (
    artifact_id UUID NOT NULL REFERENCES evidence.evidence_artifact(artifact_id),
    version_number INTEGER NOT NULL CHECK (version_number > 0),
    storage_object_key TEXT NOT NULL,
    sha256 CHAR(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    media_type TEXT NOT NULL,
    file_size_bytes BIGINT NOT NULL CHECK (file_size_bytes >= 0),
    source_id UUID REFERENCES evidence.source(source_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (artifact_id, version_number),
    UNIQUE (storage_object_key)
);

CREATE TABLE evidence.predicate (
    predicate_code TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    value_type TEXT NOT NULL
        CHECK (value_type IN ('text', 'number', 'boolean', 'date', 'object', 'array', 'entity')),
    unit_dimension TEXT,
    unit_required BOOLEAN NOT NULL DEFAULT FALSE,
    description TEXT
);

INSERT INTO evidence.predicate
    (predicate_code, display_name, value_type, unit_dimension, unit_required, description)
VALUES
    ('vehicle.mileage', 'Odometer reading', 'number', 'distance', TRUE,
     'A source claim or observation of the vehicle odometer value'),
    ('vehicle.exterior_color', 'Exterior color', 'text', NULL, FALSE,
     'Reported or observed exterior color'),
    ('vehicle.registration_number', 'Registration number', 'text', NULL, FALSE,
     'A registration identifier asserted by a source'),
    ('vehicle.accident_history', 'Accident history', 'boolean', NULL, FALSE,
     'A source claim about prior accident involvement'),
    ('vehicle.owner_count', 'Previous owner count', 'number', NULL, FALSE,
     'A source claim about the count of previous owners')
ON CONFLICT (predicate_code) DO NOTHING;

CREATE TABLE evidence.assertion (
    assertion_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_entity_id UUID NOT NULL REFERENCES core.entity(entity_id),
    predicate_code TEXT NOT NULL REFERENCES evidence.predicate(predicate_code),
    object_entity_id UUID REFERENCES core.entity(entity_id),
    value_json JSONB,
    unit_code TEXT REFERENCES core.measurement_unit(unit_code),
    source_id UUID NOT NULL REFERENCES evidence.source(source_id),
    epistemic_status TEXT NOT NULL DEFAULT 'claimed'
        CHECK (epistemic_status IN ('claimed', 'observed', 'supported', 'verified',
            'disputed', 'retracted', 'superseded')),
    valid_during TSTZRANGE NOT NULL,
    recorded_during TSTZRANGE NOT NULL,
    created_by UUID REFERENCES participants.participant(entity_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (core.is_valid_tstzrange(valid_during)),
    CHECK (core.is_valid_tstzrange(recorded_during)),
    CHECK ((object_entity_id IS NOT NULL AND value_json IS NULL)
        OR (object_entity_id IS NULL AND value_json IS NOT NULL))
);
CREATE INDEX assertion_subject_predicate_idx
    ON evidence.assertion (subject_entity_id, predicate_code, created_at DESC);
CREATE INDEX assertion_source_idx ON evidence.assertion (source_id, created_at DESC);

CREATE FUNCTION evidence.validate_assertion_value() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    expected_type TEXT;
    expected_dimension TEXT;
    requires_unit BOOLEAN;
    actual_type TEXT;
BEGIN
    SELECT value_type, unit_dimension, unit_required
      INTO expected_type, expected_dimension, requires_unit
      FROM evidence.predicate WHERE predicate_code = NEW.predicate_code;

    IF expected_type = 'entity' THEN
        IF NEW.object_entity_id IS NULL OR NEW.value_json IS NOT NULL THEN
            RAISE EXCEPTION 'Predicate % requires an entity reference', NEW.predicate_code
                USING ERRCODE = '23514';
        END IF;
        IF NEW.unit_code IS NOT NULL THEN
            RAISE EXCEPTION 'Entity-valued predicate % cannot have a unit', NEW.predicate_code
                USING ERRCODE = '23514';
        END IF;
    ELSE
        actual_type := jsonb_typeof(NEW.value_json);
        IF expected_type = 'date' THEN
            IF actual_type <> 'string' OR (NEW.value_json #>> '{}') !~ '^\d{4}-\d{2}-\d{2}$' THEN
                RAISE EXCEPTION 'Predicate % requires an ISO date string', NEW.predicate_code
                    USING ERRCODE = '23514';
            END IF;
        ELSIF actual_type IS DISTINCT FROM expected_type THEN
            RAISE EXCEPTION 'Predicate % requires JSON type %, received %',
                NEW.predicate_code, expected_type, actual_type
                USING ERRCODE = '23514';
        END IF;
        IF NEW.object_entity_id IS NOT NULL THEN
            RAISE EXCEPTION 'Literal predicate % cannot contain an entity reference',
                NEW.predicate_code USING ERRCODE = '23514';
        END IF;
    END IF;

    IF requires_unit AND NEW.unit_code IS NULL THEN
        RAISE EXCEPTION 'Predicate % requires a measurement unit', NEW.predicate_code
            USING ERRCODE = '23514';
    END IF;

    IF NEW.unit_code IS NOT NULL AND expected_dimension IS NOT NULL
       AND NOT EXISTS (
           SELECT 1 FROM core.measurement_unit
            WHERE unit_code = NEW.unit_code AND dimension_code = expected_dimension
       ) THEN
        RAISE EXCEPTION 'Unit % is incompatible with predicate %',
            NEW.unit_code, NEW.predicate_code USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER assertion_value_validation
    BEFORE INSERT OR UPDATE ON evidence.assertion
    FOR EACH ROW EXECUTE FUNCTION evidence.validate_assertion_value();

CREATE TABLE evidence.assertion_evidence (
    assertion_id UUID NOT NULL REFERENCES evidence.assertion(assertion_id),
    artifact_id UUID NOT NULL,
    artifact_version_number INTEGER NOT NULL,
    relationship_type TEXT NOT NULL DEFAULT 'supports'
        CHECK (relationship_type IN ('supports', 'contradicts', 'contextualizes', 'derived_from')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (assertion_id, artifact_id, artifact_version_number),
    FOREIGN KEY (artifact_id, artifact_version_number)
        REFERENCES evidence.artifact_version(artifact_id, version_number)
);

CREATE TABLE evidence.observation (
    observation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_entity_id UUID NOT NULL REFERENCES core.entity(entity_id),
    observer_id UUID REFERENCES participants.participant(entity_id),
    observation_type TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    context JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(context) = 'object'),
    assertion_id UUID REFERENCES evidence.assertion(assertion_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE evidence.verification_procedure (
    procedure_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    procedure_code TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    description TEXT
);

CREATE TABLE evidence.verification_procedure_version (
    procedure_id UUID NOT NULL REFERENCES evidence.verification_procedure(procedure_id),
    version_number INTEGER NOT NULL CHECK (version_number > 0),
    procedure_definition JSONB NOT NULL CHECK (jsonb_typeof(procedure_definition) = 'object'),
    effective_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (procedure_id, version_number)
);

CREATE TABLE evidence.verification (
    verification_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    assertion_id UUID NOT NULL REFERENCES evidence.assertion(assertion_id),
    procedure_id UUID NOT NULL,
    procedure_version INTEGER NOT NULL,
    outcome TEXT NOT NULL
        CHECK (outcome IN ('confirmed', 'not_confirmed', 'inconclusive', 'expired', 'invalidated')),
    verified_by UUID REFERENCES participants.participant(entity_id),
    verified_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    valid_until TIMESTAMPTZ,
    notes TEXT,
    FOREIGN KEY (procedure_id, procedure_version)
        REFERENCES evidence.verification_procedure_version(procedure_id, version_number)
);

CREATE TABLE evidence.contradiction (
    contradiction_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    assertion_a UUID NOT NULL REFERENCES evidence.assertion(assertion_id),
    assertion_b UUID NOT NULL REFERENCES evidence.assertion(assertion_id),
    contradiction_type TEXT NOT NULL
        CHECK (contradiction_type IN ('value_conflict', 'temporal_conflict', 'scope_conflict', 'source_conflict', 'other')),
    lifecycle_status TEXT NOT NULL DEFAULT 'open'
        CHECK (lifecycle_status IN ('open', 'under_review', 'explained', 'resolved', 'accepted_uncertainty')),
    detected_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    resolved_at TIMESTAMPTZ,
    resolution_note TEXT,
    CHECK (assertion_a <> assertion_b)
);
CREATE UNIQUE INDEX contradiction_pair_unique_idx
    ON evidence.contradiction (LEAST(assertion_a, assertion_b), GREATEST(assertion_a, assertion_b));

ALTER TABLE ownership.selling_authorization
    ADD COLUMN evidence_assertion_id UUID REFERENCES evidence.assertion(assertion_id);
ALTER TABLE identity.vehicle_identifier_assignment
    ADD COLUMN evidence_assertion_id UUID REFERENCES evidence.assertion(assertion_id);
ALTER TABLE identity.vehicle_configuration_record
    ADD COLUMN evidence_assertion_id UUID REFERENCES evidence.assertion(assertion_id);
