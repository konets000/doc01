-- DOC01 migration 0013: freeze selling-mandate terms after principal consent.

CREATE FUNCTION ownership.prevent_consented_selling_authorization_rewrite() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1
          FROM ownership.selling_authorization_consent consent
         WHERE consent.authorization_id = OLD.authorization_id
    ) AND ROW(
        NEW.principal_party_id,
        NEW.authorized_party_id,
        NEW.permissions,
        NEW.exclusive,
        NEW.valid_during
    ) IS DISTINCT FROM ROW(
        OLD.principal_party_id,
        OLD.authorized_party_id,
        OLD.permissions,
        OLD.exclusive,
        OLD.valid_during
    ) THEN
        RAISE EXCEPTION 'Selling authorization terms are immutable after principal response; request a new mandate'
            USING ERRCODE = '55000';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER selling_authorization_terms_immutable_after_consent
    BEFORE UPDATE OF principal_party_id, authorized_party_id, permissions, exclusive, valid_during
    ON ownership.selling_authorization
    FOR EACH ROW EXECUTE FUNCTION ownership.prevent_consented_selling_authorization_rewrite();
