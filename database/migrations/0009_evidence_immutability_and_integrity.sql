-- DOC01 migration 0009: immutable evidence payloads and mandatory evidence on active mandates.
ALTER TABLE ownership.selling_authorization
    ADD CONSTRAINT active_authorization_requires_evidence
    CHECK (
        authorization_status <> 'active'
        OR evidence_assertion_id IS NOT NULL
    );

CREATE FUNCTION core.prevent_update_delete() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable; create a new version or corrective record', TG_TABLE_NAME
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER source_record_immutable
    BEFORE UPDATE OR DELETE ON evidence.source_record
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();

CREATE TRIGGER artifact_version_immutable
    BEFORE UPDATE OR DELETE ON evidence.artifact_version
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();

CREATE TRIGGER assertion_evidence_immutable
    BEFORE UPDATE OR DELETE ON evidence.assertion_evidence
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();

CREATE TRIGGER verification_immutable
    BEFORE UPDATE OR DELETE ON evidence.verification
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();

CREATE FUNCTION evidence.prevent_assertion_content_rewrite() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(
        NEW.subject_entity_id,
        NEW.predicate_code,
        NEW.object_entity_id,
        NEW.value_json,
        NEW.unit_code,
        NEW.source_id,
        NEW.valid_during,
        NEW.recorded_during,
        NEW.created_by,
        NEW.created_at
    ) IS DISTINCT FROM ROW(
        OLD.subject_entity_id,
        OLD.predicate_code,
        OLD.object_entity_id,
        OLD.value_json,
        OLD.unit_code,
        OLD.source_id,
        OLD.valid_during,
        OLD.recorded_during,
        OLD.created_by,
        OLD.created_at
    ) THEN
        RAISE EXCEPTION 'Assertion content and provenance are immutable; submit a replacement assertion'
            USING ERRCODE = '55000';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER assertion_content_immutable
    BEFORE UPDATE ON evidence.assertion
    FOR EACH ROW EXECUTE FUNCTION evidence.prevent_assertion_content_rewrite();
