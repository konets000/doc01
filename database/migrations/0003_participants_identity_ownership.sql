-- DOC01 migration 0003: participant identity, physical vehicle identity and legal authority.
CREATE SCHEMA IF NOT EXISTS participants;
CREATE SCHEMA IF NOT EXISTS identity;
CREATE SCHEMA IF NOT EXISTS ownership;

CREATE TABLE participants.participant (
    entity_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    participant_kind TEXT NOT NULL CHECK (participant_kind IN ('person', 'organization')),
    display_name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TRIGGER participant_entity_type_check
    BEFORE INSERT OR UPDATE ON participants.participant
    FOR EACH ROW EXECUTE FUNCTION core.require_entity_type('participant');

CREATE TABLE participants.identity_binding (
    identity_binding_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    participant_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (issuer, subject)
);

CREATE TABLE identity.vehicle_unit (
    entity_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    identity_status TEXT NOT NULL DEFAULT 'provisional'
        CHECK (identity_status IN ('provisional', 'confirmed', 'disputed', 'merged', 'retired')),
    created_by UUID REFERENCES participants.participant(entity_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TRIGGER vehicle_unit_entity_type_check
    BEFORE INSERT OR UPDATE ON identity.vehicle_unit
    FOR EACH ROW EXECUTE FUNCTION core.require_entity_type('vehicle_unit');

CREATE TABLE identity.vehicle_configuration_record (
    configuration_record_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    vehicle_id UUID NOT NULL REFERENCES identity.vehicle_unit(entity_id),
    specification_id UUID NOT NULL REFERENCES catalog.vehicle_specification(entity_id),
    assessment_status TEXT NOT NULL
        CHECK (assessment_status IN ('candidate', 'reported', 'observed', 'verified', 'disputed', 'superseded')),
    valid_during TSTZRANGE NOT NULL,
    recorded_during TSTZRANGE NOT NULL,
    created_by UUID REFERENCES participants.participant(entity_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (core.is_valid_tstzrange(valid_during)),
    CHECK (core.is_valid_tstzrange(recorded_during))
);
CREATE INDEX vehicle_configuration_vehicle_idx
    ON identity.vehicle_configuration_record (vehicle_id, created_at DESC);

CREATE TABLE identity.vehicle_identifier (
    identifier_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    identifier_type TEXT NOT NULL
        CHECK (identifier_type IN ('vin', 'chassis_number', 'registration_plate', 'engine_number', 'provider_id', 'other')),
    issuing_authority TEXT NOT NULL,
    jurisdiction_id UUID REFERENCES core.jurisdiction(jurisdiction_id),
    original_value TEXT NOT NULL,
    normalized_value TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE NULLS NOT DISTINCT
        (identifier_type, issuing_authority, jurisdiction_id, normalized_value)
);
CREATE INDEX vehicle_identifier_normalized_idx
    ON identity.vehicle_identifier (identifier_type, normalized_value);

CREATE TABLE identity.vehicle_identifier_assignment (
    assignment_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    identifier_id UUID NOT NULL REFERENCES identity.vehicle_identifier(identifier_id),
    vehicle_id UUID NOT NULL REFERENCES identity.vehicle_unit(entity_id),
    verification_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN ('unverified', 'verified', 'disputed', 'rejected', 'superseded')),
    valid_during TSTZRANGE NOT NULL,
    recorded_during TSTZRANGE NOT NULL,
    assigned_by UUID REFERENCES participants.participant(entity_id),
    verified_by UUID REFERENCES participants.participant(entity_id),
    verified_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (core.is_valid_tstzrange(valid_during)),
    CHECK (core.is_valid_tstzrange(recorded_during)),
    CHECK ((verification_status <> 'verified') OR (verified_by IS NOT NULL AND verified_at IS NOT NULL))
);
ALTER TABLE identity.vehicle_identifier_assignment
    ADD CONSTRAINT verified_identifier_nonoverlap
    EXCLUDE USING gist (identifier_id WITH =, valid_during WITH &&)
    WHERE (verification_status = 'verified');
CREATE INDEX vehicle_identifier_assignment_vehicle_idx
    ON identity.vehicle_identifier_assignment (vehicle_id, created_at DESC);

CREATE TABLE identity.input_record (
    input_record_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    submitted_by UUID REFERENCES participants.participant(entity_id),
    input_channel TEXT NOT NULL
        CHECK (input_channel IN ('manual', 'dealer_feed', 'registry', 'marketplace', 'inspection', 'import', 'other')),
    raw_payload JSONB NOT NULL CHECK (jsonb_typeof(raw_payload) = 'object'),
    received_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE identity.resolution_case (
    resolution_case_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    input_record_id UUID NOT NULL REFERENCES identity.input_record(input_record_id),
    case_status TEXT NOT NULL DEFAULT 'open'
        CHECK (case_status IN ('open', 'review_required', 'resolved_match', 'resolved_new', 'conflict', 'closed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    closed_at TIMESTAMPTZ
);

CREATE TABLE identity.candidate (
    candidate_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    resolution_case_id UUID NOT NULL REFERENCES identity.resolution_case(resolution_case_id),
    vehicle_id UUID NOT NULL REFERENCES identity.vehicle_unit(entity_id),
    candidate_state TEXT NOT NULL DEFAULT 'proposed'
        CHECK (candidate_state IN ('proposed', 'accepted', 'rejected', 'needs_review')),
    score NUMERIC(6,5) CHECK (score IS NULL OR score BETWEEN 0 AND 1),
    UNIQUE (resolution_case_id, vehicle_id)
);

CREATE TABLE identity.decision (
    decision_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    resolution_case_id UUID NOT NULL REFERENCES identity.resolution_case(resolution_case_id),
    outcome TEXT NOT NULL
        CHECK (outcome IN ('matched_existing', 'created_new', 'unresolved', 'conflict', 'rejected')),
    selected_vehicle_id UUID REFERENCES identity.vehicle_unit(entity_id),
    decided_by UUID REFERENCES participants.participant(entity_id),
    rationale TEXT NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK ((outcome = 'matched_existing' AND selected_vehicle_id IS NOT NULL)
        OR (outcome <> 'matched_existing'))
);

CREATE TABLE ownership.ownership_interest (
    ownership_interest_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    vehicle_id UUID NOT NULL REFERENCES identity.vehicle_unit(entity_id),
    participant_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    interest_type TEXT NOT NULL
        CHECK (interest_type IN ('legal', 'beneficial', 'security_interest', 'leasehold', 'other')),
    share_percentage NUMERIC(5,2) CHECK (share_percentage IS NULL OR share_percentage BETWEEN 0.01 AND 100),
    epistemic_status TEXT NOT NULL DEFAULT 'claimed'
        CHECK (epistemic_status IN ('claimed', 'supported', 'verified', 'disputed', 'superseded')),
    valid_during TSTZRANGE NOT NULL,
    recorded_during TSTZRANGE NOT NULL,
    created_by UUID REFERENCES participants.participant(entity_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (core.is_valid_tstzrange(valid_during)),
    CHECK (core.is_valid_tstzrange(recorded_during))
);
CREATE INDEX ownership_vehicle_period_idx
    ON ownership.ownership_interest (vehicle_id, created_at DESC);

CREATE TABLE ownership.registration_record (
    registration_record_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    vehicle_id UUID NOT NULL REFERENCES identity.vehicle_unit(entity_id),
    jurisdiction_id UUID NOT NULL REFERENCES core.jurisdiction(jurisdiction_id),
    registration_number TEXT NOT NULL,
    registration_status TEXT NOT NULL
        CHECK (registration_status IN ('current', 'expired', 'cancelled', 'disputed', 'unknown')),
    valid_during TSTZRANGE NOT NULL,
    recorded_during TSTZRANGE NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (core.is_valid_tstzrange(valid_during)),
    CHECK (core.is_valid_tstzrange(recorded_during))
);
CREATE INDEX registration_vehicle_idx ON ownership.registration_record (vehicle_id, created_at DESC);

CREATE TABLE ownership.custody_relationship (
    custody_relationship_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    vehicle_id UUID NOT NULL REFERENCES identity.vehicle_unit(entity_id),
    custodian_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    custody_type TEXT NOT NULL
        CHECK (custody_type IN ('physical_possession', 'storage', 'transport', 'service', 'other')),
    valid_during TSTZRANGE NOT NULL,
    recorded_during TSTZRANGE NOT NULL,
    CHECK (core.is_valid_tstzrange(valid_during)),
    CHECK (core.is_valid_tstzrange(recorded_during))
);

CREATE TABLE ownership.selling_authorization (
    authorization_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    vehicle_id UUID NOT NULL REFERENCES identity.vehicle_unit(entity_id),
    principal_party_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    authorized_party_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    permissions TEXT[] NOT NULL CHECK (cardinality(permissions) > 0),
    exclusive BOOLEAN NOT NULL DEFAULT FALSE,
    authorization_status TEXT NOT NULL DEFAULT 'pending_review'
        CHECK (authorization_status IN ('pending_review', 'active', 'rejected', 'revoked', 'expired')),
    valid_during TSTZRANGE NOT NULL,
    created_by UUID REFERENCES participants.participant(entity_id),
    reviewed_by UUID REFERENCES participants.participant(entity_id),
    reviewed_at TIMESTAMPTZ,
    review_note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (core.is_valid_tstzrange(valid_during)),
    CHECK (permissions <@ ARRAY['advertise', 'negotiate', 'accept_offer', 'sign_agreement', 'manage_handover']::TEXT[]),
    CHECK ((authorization_status <> 'active') OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL))
);
CREATE INDEX selling_authorization_vehicle_idx
    ON ownership.selling_authorization (vehicle_id, authorization_status);
