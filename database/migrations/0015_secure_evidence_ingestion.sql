-- DOC01 migration 0015: quarantine-first evidence ingestion and proof-linked verification.

ALTER TABLE evidence.evidence_artifact
    ADD COLUMN subject_entity_id UUID REFERENCES core.entity(entity_id),
    ADD COLUMN original_filename TEXT,
    ADD COLUMN lifecycle_status TEXT NOT NULL DEFAULT 'quarantined'
        CHECK (lifecycle_status IN ('quarantined', 'available', 'rejected'));

CREATE INDEX evidence_artifact_subject_status_idx
    ON evidence.evidence_artifact (subject_entity_id, lifecycle_status, created_at DESC);

ALTER TABLE evidence.artifact_version
    ADD CONSTRAINT artifact_version_storage_key_format
        CHECK (storage_object_key ~ '^[a-f0-9]{32}
CREATE TABLE evidence.artifact_review (
    artifact_review_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    artifact_id UUID NOT NULL REFERENCES evidence.evidence_artifact(artifact_id),
    version_number INTEGER NOT NULL,
    review_type TEXT NOT NULL CHECK (review_type = 'malware_scan'),
    outcome TEXT NOT NULL CHECK (outcome IN ('clean', 'infected', 'inconclusive')),
    scanner_name TEXT NOT NULL,
    scanner_version TEXT,
    reviewer_id UUID REFERENCES participants.participant(entity_id),
    review_note TEXT,
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (artifact_id, version_number)
        REFERENCES evidence.artifact_version(artifact_id, version_number)
);
CREATE INDEX artifact_review_latest_idx
    ON evidence.artifact_review (artifact_id, version_number, reviewed_at DESC);

CREATE TABLE evidence.verification_evidence (
    verification_id UUID NOT NULL REFERENCES evidence.verification(verification_id),
    assertion_id UUID NOT NULL REFERENCES evidence.assertion(assertion_id),
    artifact_id UUID NOT NULL,
    artifact_version_number INTEGER NOT NULL,
    relationship_type TEXT NOT NULL DEFAULT 'supports'
        CHECK (relationship_type IN ('supports', 'contradicts', 'contextualizes', 'derived_from')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (verification_id, artifact_id, artifact_version_number),
    FOREIGN KEY (artifact_id, artifact_version_number)
        REFERENCES evidence.artifact_version(artifact_id, version_number),
    FOREIGN KEY (assertion_id, artifact_id, artifact_version_number)
        REFERENCES evidence.assertion_evidence(
            assertion_id, artifact_id, artifact_version_number
        )
);

CREATE FUNCTION evidence.enforce_artifact_lifecycle() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.lifecycle_status <> 'quarantined' THEN
            RAISE EXCEPTION 'Evidence artifacts must enter quarantine before release'
                USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    IF ROW(
        NEW.title,
        NEW.artifact_type,
        NEW.confidentiality,
        NEW.created_by,
        NEW.created_at,
        NEW.subject_entity_id,
        NEW.original_filename
    ) IS DISTINCT FROM ROW(
        OLD.title,
        OLD.artifact_type,
        OLD.confidentiality,
        OLD.created_by,
        OLD.created_at,
        OLD.subject_entity_id,
        OLD.original_filename
    ) THEN
        RAISE EXCEPTION 'Evidence artifact metadata and provenance are immutable'
            USING ERRCODE = '55000';
    END IF;

    IF OLD.lifecycle_status <> 'quarantined'
       OR NEW.lifecycle_status NOT IN ('available', 'rejected') THEN
        RAISE EXCEPTION 'An evidence artifact can only transition once from quarantine to available or rejected'
            USING ERRCODE = '55000';
    END IF;

    IF NEW.lifecycle_status = 'available' AND NOT EXISTS (
        SELECT 1
          FROM evidence.artifact_review review
         WHERE review.artifact_id = NEW.artifact_id
           AND review.version_number = 1
           AND review.review_type = 'malware_scan'
           AND review.outcome = 'clean'
    ) THEN
        RAISE EXCEPTION 'Only a clean malware scan can release an artifact from quarantine'
            USING ERRCODE = '23514';
    END IF;

    IF NEW.lifecycle_status = 'rejected' AND NOT EXISTS (
        SELECT 1
          FROM evidence.artifact_review review
         WHERE review.artifact_id = NEW.artifact_id
           AND review.version_number = 1
           AND review.review_type = 'malware_scan'
           AND review.outcome = 'infected'
    ) THEN
        RAISE EXCEPTION 'An artifact can only be rejected after an infected scan result'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER evidence_artifact_lifecycle_guard
    BEFORE INSERT OR UPDATE ON evidence.evidence_artifact
    FOR EACH ROW EXECUTE FUNCTION evidence.enforce_artifact_lifecycle();

CREATE TRIGGER evidence_artifact_metadata_immutable
    BEFORE DELETE ON evidence.evidence_artifact
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();

CREATE TRIGGER artifact_review_immutable
    BEFORE UPDATE OR DELETE ON evidence.artifact_review
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();

CREATE TRIGGER verification_evidence_immutable
    BEFORE UPDATE OR DELETE ON evidence.verification_evidence
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();

DO $
BEGIN
    IF EXISTS (
        SELECT 1
          FROM evidence.assertion assertion
         WHERE assertion.epistemic_status = 'verified'
           AND NOT EXISTS (
               SELECT 1
                 FROM evidence.assertion_evidence link
                 JOIN evidence.evidence_artifact artifact
                   ON artifact.artifact_id = link.artifact_id
                 JOIN evidence.artifact_review review
                   ON review.artifact_id = link.artifact_id
                  AND review.version_number = link.artifact_version_number
                WHERE link.assertion_id = assertion.assertion_id
                  AND link.relationship_type IN ('supports', 'derived_from')
                  AND artifact.lifecycle_status = 'available'
                  AND review.review_type = 'malware_scan'
                  AND review.outcome = 'clean'
           )
    ) THEN
        RAISE EXCEPTION
            'Existing verified assertions without clean attached evidence require manual remediation before migration 0015'
            USING ERRCODE = '23514';
    END IF;
END;
$;

CREATE FUNCTION evidence.require_clean_evidence_for_verified_assertion() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    must_validate BOOLEAN;
BEGIN
    IF TG_OP = 'INSERT' THEN
        must_validate := NEW.epistemic_status = 'verified';
    ELSE
        must_validate := NEW.epistemic_status = 'verified'
            AND OLD.epistemic_status IS DISTINCT FROM NEW.epistemic_status;
    END IF;

    IF must_validate AND NOT EXISTS (
           SELECT 1
             FROM evidence.assertion_evidence link
             JOIN evidence.evidence_artifact artifact
               ON artifact.artifact_id = link.artifact_id
             JOIN evidence.artifact_review review
               ON review.artifact_id = link.artifact_id
              AND review.version_number = link.artifact_version_number
            WHERE link.assertion_id = NEW.assertion_id
              AND link.relationship_type IN ('supports', 'derived_from')
              AND artifact.lifecycle_status = 'available'
              AND review.review_type = 'malware_scan'
              AND review.outcome = 'clean'
       ) THEN
        RAISE EXCEPTION 'An assertion cannot be verified without attached evidence that passed malware scanning'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER assertion_requires_clean_evidence
    BEFORE INSERT OR UPDATE OF epistemic_status ON evidence.assertion
    FOR EACH ROW EXECUTE FUNCTION evidence.require_clean_evidence_for_verified_assertion();

CREATE FUNCTION evidence.validate_assertion_evidence_subject() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    assertion_subject UUID;
    artifact_subject UUID;
BEGIN
    SELECT subject_entity_id INTO assertion_subject
      FROM evidence.assertion
     WHERE assertion_id = NEW.assertion_id;

    SELECT subject_entity_id INTO artifact_subject
      FROM evidence.evidence_artifact
     WHERE artifact_id = NEW.artifact_id;

    IF assertion_subject IS DISTINCT FROM artifact_subject THEN
        RAISE EXCEPTION 'Evidence and assertion must belong to the same subject entity'
            USING ERRCODE = '23514';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM evidence.evidence_artifact
         WHERE artifact_id = NEW.artifact_id
           AND lifecycle_status <> 'rejected'
    ) THEN
        RAISE EXCEPTION 'Rejected evidence cannot be attached to an assertion'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER assertion_evidence_subject_match
    BEFORE INSERT ON evidence.assertion_evidence
    FOR EACH ROW EXECUTE FUNCTION evidence.validate_assertion_evidence_subject();
),
    ADD CONSTRAINT artifact_version_media_type_allowlist
        CHECK (media_type IN ('application/pdf', 'image/jpeg', 'image/png', 'image/webp'));

CREATE TABLE evidence.artifact_review (
    artifact_review_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    artifact_id UUID NOT NULL REFERENCES evidence.evidence_artifact(artifact_id),
    version_number INTEGER NOT NULL,
    review_type TEXT NOT NULL CHECK (review_type = 'malware_scan'),
    outcome TEXT NOT NULL CHECK (outcome IN ('clean', 'infected', 'inconclusive')),
    scanner_name TEXT NOT NULL,
    scanner_version TEXT,
    reviewer_id UUID REFERENCES participants.participant(entity_id),
    review_note TEXT,
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (artifact_id, version_number)
        REFERENCES evidence.artifact_version(artifact_id, version_number)
);
CREATE INDEX artifact_review_latest_idx
    ON evidence.artifact_review (artifact_id, version_number, reviewed_at DESC);

CREATE TABLE evidence.verification_evidence (
    verification_id UUID NOT NULL REFERENCES evidence.verification(verification_id),
    artifact_id UUID NOT NULL,
    artifact_version_number INTEGER NOT NULL,
    relationship_type TEXT NOT NULL DEFAULT 'supports'
        CHECK (relationship_type IN ('supports', 'contradicts', 'contextualizes', 'derived_from')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (verification_id, artifact_id, artifact_version_number),
    FOREIGN KEY (artifact_id, artifact_version_number)
        REFERENCES evidence.artifact_version(artifact_id, version_number)
);

CREATE FUNCTION evidence.enforce_artifact_lifecycle() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.lifecycle_status <> 'quarantined' THEN
            RAISE EXCEPTION 'Evidence artifacts must enter quarantine before release'
                USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    IF ROW(
        NEW.title,
        NEW.artifact_type,
        NEW.confidentiality,
        NEW.created_by,
        NEW.created_at,
        NEW.subject_entity_id,
        NEW.original_filename
    ) IS DISTINCT FROM ROW(
        OLD.title,
        OLD.artifact_type,
        OLD.confidentiality,
        OLD.created_by,
        OLD.created_at,
        OLD.subject_entity_id,
        OLD.original_filename
    ) THEN
        RAISE EXCEPTION 'Evidence artifact metadata and provenance are immutable'
            USING ERRCODE = '55000';
    END IF;

    IF OLD.lifecycle_status <> 'quarantined'
       OR NEW.lifecycle_status NOT IN ('available', 'rejected') THEN
        RAISE EXCEPTION 'An evidence artifact can only transition once from quarantine to available or rejected'
            USING ERRCODE = '55000';
    END IF;

    IF NEW.lifecycle_status = 'available' AND NOT EXISTS (
        SELECT 1
          FROM evidence.artifact_review review
         WHERE review.artifact_id = NEW.artifact_id
           AND review.version_number = 1
           AND review.review_type = 'malware_scan'
           AND review.outcome = 'clean'
    ) THEN
        RAISE EXCEPTION 'Only a clean malware scan can release an artifact from quarantine'
            USING ERRCODE = '23514';
    END IF;

    IF NEW.lifecycle_status = 'rejected' AND NOT EXISTS (
        SELECT 1
          FROM evidence.artifact_review review
         WHERE review.artifact_id = NEW.artifact_id
           AND review.version_number = 1
           AND review.review_type = 'malware_scan'
           AND review.outcome = 'infected'
    ) THEN
        RAISE EXCEPTION 'An artifact can only be rejected after an infected scan result'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER evidence_artifact_lifecycle_guard
    BEFORE INSERT OR UPDATE ON evidence.evidence_artifact
    FOR EACH ROW EXECUTE FUNCTION evidence.enforce_artifact_lifecycle();

CREATE TRIGGER evidence_artifact_metadata_immutable
    BEFORE DELETE ON evidence.evidence_artifact
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();

CREATE TRIGGER artifact_review_immutable
    BEFORE UPDATE OR DELETE ON evidence.artifact_review
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();

CREATE TRIGGER verification_evidence_immutable
    BEFORE UPDATE OR DELETE ON evidence.verification_evidence
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();

CREATE FUNCTION evidence.require_clean_evidence_for_verified_assertion() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    must_validate BOOLEAN;
BEGIN
    IF TG_OP = 'INSERT' THEN
        must_validate := NEW.epistemic_status = 'verified';
    ELSE
        must_validate := NEW.epistemic_status = 'verified'
            AND OLD.epistemic_status IS DISTINCT FROM NEW.epistemic_status;
    END IF;

    IF must_validate AND NOT EXISTS (
           SELECT 1
             FROM evidence.assertion_evidence link
             JOIN evidence.evidence_artifact artifact
               ON artifact.artifact_id = link.artifact_id
             JOIN evidence.artifact_review review
               ON review.artifact_id = link.artifact_id
              AND review.version_number = link.artifact_version_number
            WHERE link.assertion_id = NEW.assertion_id
              AND link.relationship_type IN ('supports', 'derived_from')
              AND artifact.lifecycle_status = 'available'
              AND review.review_type = 'malware_scan'
              AND review.outcome = 'clean'
       ) THEN
        RAISE EXCEPTION 'An assertion cannot be verified without attached evidence that passed malware scanning'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER assertion_requires_clean_evidence
    BEFORE INSERT OR UPDATE OF epistemic_status ON evidence.assertion
    FOR EACH ROW EXECUTE FUNCTION evidence.require_clean_evidence_for_verified_assertion();

CREATE FUNCTION evidence.validate_assertion_evidence_subject() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    assertion_subject UUID;
    artifact_subject UUID;
BEGIN
    SELECT subject_entity_id INTO assertion_subject
      FROM evidence.assertion
     WHERE assertion_id = NEW.assertion_id;

    SELECT subject_entity_id INTO artifact_subject
      FROM evidence.evidence_artifact
     WHERE artifact_id = NEW.artifact_id;

    IF assertion_subject IS DISTINCT FROM artifact_subject THEN
        RAISE EXCEPTION 'Evidence and assertion must belong to the same subject entity'
            USING ERRCODE = '23514';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM evidence.evidence_artifact
         WHERE artifact_id = NEW.artifact_id
           AND lifecycle_status <> 'rejected'
    ) THEN
        RAISE EXCEPTION 'Rejected evidence cannot be attached to an assertion'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER assertion_evidence_subject_match
    BEFORE INSERT ON evidence.assertion_evidence
    FOR EACH ROW EXECUTE FUNCTION evidence.validate_assertion_evidence_subject();
