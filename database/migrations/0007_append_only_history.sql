-- DOC01 migration 0007: preserve status transitions as history and protect event immutability.

CREATE TABLE evidence.assertion_status_history (
    status_history_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    assertion_id UUID NOT NULL REFERENCES evidence.assertion(assertion_id),
    previous_status TEXT,
    new_status TEXT NOT NULL,
    changed_by UUID REFERENCES participants.participant(entity_id),
    change_reason TEXT,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX assertion_status_history_time_idx
    ON evidence.assertion_status_history (assertion_id, changed_at DESC);

CREATE FUNCTION evidence.capture_assertion_status_history() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    actor_value TEXT;
    reason_value TEXT;
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.epistemic_status IS NOT DISTINCT FROM NEW.epistemic_status THEN
        RETURN NEW;
    END IF;

    actor_value := NULLIF(current_setting('doc01.actor_id', TRUE), '');
    reason_value := NULLIF(current_setting('doc01.status_reason', TRUE), '');

    INSERT INTO evidence.assertion_status_history
        (assertion_id, previous_status, new_status, changed_by, change_reason)
    VALUES (
        NEW.assertion_id,
        CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE OLD.epistemic_status END,
        NEW.epistemic_status,
        COALESCE(actor_value::UUID, NEW.created_by),
        reason_value
    );

    RETURN NEW;
END;
$$;

CREATE TRIGGER assertion_status_history_capture
    AFTER INSERT OR UPDATE OF epistemic_status ON evidence.assertion
    FOR EACH ROW EXECUTE FUNCTION evidence.capture_assertion_status_history();

CREATE TABLE ownership.selling_authorization_status_history (
    status_history_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    authorization_id UUID NOT NULL REFERENCES ownership.selling_authorization(authorization_id),
    previous_status TEXT,
    new_status TEXT NOT NULL,
    changed_by UUID REFERENCES participants.participant(entity_id),
    change_reason TEXT,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX selling_authorization_status_history_time_idx
    ON ownership.selling_authorization_status_history (authorization_id, changed_at DESC);

CREATE FUNCTION ownership.capture_authorization_status_history() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    actor_value TEXT;
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.authorization_status IS NOT DISTINCT FROM NEW.authorization_status THEN
        RETURN NEW;
    END IF;

    actor_value := NULLIF(current_setting('doc01.actor_id', TRUE), '');

    INSERT INTO ownership.selling_authorization_status_history
        (authorization_id, previous_status, new_status, changed_by, change_reason)
    VALUES (
        NEW.authorization_id,
        CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE OLD.authorization_status END,
        NEW.authorization_status,
        COALESCE(actor_value::UUID, NEW.created_by),
        COALESCE(NEW.review_note, 'Authorization state recorded')
    );

    RETURN NEW;
END;
$$;

CREATE TRIGGER selling_authorization_status_history_capture
    AFTER INSERT OR UPDATE OF authorization_status ON ownership.selling_authorization
    FOR EACH ROW EXECUTE FUNCTION ownership.capture_authorization_status_history();

CREATE FUNCTION events.prevent_event_mutation() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Domain events are append-only'
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER domain_event_immutable
    BEFORE UPDATE OR DELETE ON events.domain_event
    FOR EACH ROW EXECUTE FUNCTION events.prevent_event_mutation();
