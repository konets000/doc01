-- DOC01 migration 0011: principal acceptance of vehicle-selling mandates.

CREATE TABLE ownership.selling_authorization_consent (
    authorization_id UUID PRIMARY KEY
        REFERENCES ownership.selling_authorization(authorization_id),
    principal_party_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    authorized_party_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    permissions TEXT[] NOT NULL,
    exclusive BOOLEAN NOT NULL,
    valid_during TSTZRANGE NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('accepted', 'rejected')),
    decision_note TEXT NOT NULL CHECK (length(trim(decision_note)) >= 12),
    responded_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    responded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (responded_by = principal_party_id),
    CHECK (core.is_valid_tstzrange(valid_during))
);

CREATE FUNCTION ownership.validate_selling_authorization_consent() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    authorization ownership.selling_authorization%ROWTYPE;
    principal_kind TEXT;
BEGIN
    SELECT * INTO authorization
      FROM ownership.selling_authorization
     WHERE authorization_id = NEW.authorization_id
     FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Selling authorization does not exist'
            USING ERRCODE = '23503';
    END IF;

    IF authorization.authorization_status <> 'pending_review' THEN
        RAISE EXCEPTION 'Only a pending selling authorization can receive principal consent'
            USING ERRCODE = '23514';
    END IF;

    IF ROW(
        NEW.principal_party_id,
        NEW.authorized_party_id,
        NEW.permissions,
        NEW.exclusive,
        NEW.valid_during
    ) IS DISTINCT FROM ROW(
        authorization.principal_party_id,
        authorization.authorized_party_id,
        authorization.permissions,
        authorization.exclusive,
        authorization.valid_during
    ) THEN
        RAISE EXCEPTION 'Principal consent must match the exact requested mandate terms'
            USING ERRCODE = '23514';
    END IF;

    SELECT participant_kind INTO principal_kind
      FROM participants.participant
     WHERE entity_id = NEW.principal_party_id;

    IF principal_kind IS DISTINCT FROM 'person' THEN
        RAISE EXCEPTION 'This consent endpoint requires a person principal; organization representation is a separate workflow'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER selling_authorization_consent_terms_check
    BEFORE INSERT ON ownership.selling_authorization_consent
    FOR EACH ROW EXECUTE FUNCTION ownership.validate_selling_authorization_consent();

CREATE TRIGGER selling_authorization_consent_immutable
    BEFORE UPDATE OR DELETE ON ownership.selling_authorization_consent
    FOR EACH ROW EXECUTE FUNCTION core.prevent_update_delete();

CREATE FUNCTION ownership.require_principal_consent_for_activation() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF OLD.authorization_status IS NOT DISTINCT FROM NEW.authorization_status THEN
            RETURN NEW;
        END IF;
    END IF;

    IF NEW.authorization_status = 'active'
       AND NOT EXISTS (
            SELECT 1
              FROM ownership.selling_authorization_consent consent
             WHERE consent.authorization_id = NEW.authorization_id
               AND consent.decision = 'accepted'
               AND consent.principal_party_id = NEW.principal_party_id
               AND consent.authorized_party_id = NEW.authorized_party_id
               AND consent.permissions = NEW.permissions
               AND consent.exclusive = NEW.exclusive
               AND consent.valid_during = NEW.valid_during
       ) THEN
        RAISE EXCEPTION 'An accepted principal consent matching the exact mandate is required before activation'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER selling_authorization_requires_principal_consent
    BEFORE INSERT OR UPDATE OF authorization_status ON ownership.selling_authorization
    FOR EACH ROW EXECUTE FUNCTION ownership.require_principal_consent_for_activation();
