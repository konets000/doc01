-- DOC01 migration 0012: explicit, revocable and time-bounded access to vehicle intake records.

CREATE TABLE identity.vehicle_access_grant (
    access_grant_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    vehicle_id UUID NOT NULL REFERENCES identity.vehicle_unit(entity_id),
    participant_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    access_level TEXT NOT NULL CHECK (access_level IN ('contributor')),
    access_status TEXT NOT NULL DEFAULT 'active'
        CHECK (access_status IN ('active', 'revoked')),
    valid_during TSTZRANGE NOT NULL,
    granted_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    revoked_at TIMESTAMPTZ,
    revoked_by UUID REFERENCES participants.participant(entity_id),
    revocation_reason TEXT,
    CHECK (core.is_valid_tstzrange(valid_during)),
    CHECK (
        (access_status = 'active' AND revoked_at IS NULL AND revoked_by IS NULL
            AND revocation_reason IS NULL)
        OR (access_status = 'revoked' AND revoked_at IS NOT NULL
            AND revoked_by IS NOT NULL AND revocation_reason IS NOT NULL
            AND length(trim(revocation_reason)) >= 12)
    )
);

CREATE UNIQUE INDEX vehicle_access_grant_one_active_scope_idx
    ON identity.vehicle_access_grant (vehicle_id, participant_id, access_level)
    WHERE access_status = 'active';
CREATE INDEX vehicle_access_grant_participant_current_idx
    ON identity.vehicle_access_grant (participant_id, vehicle_id, valid_during)
    WHERE access_status = 'active';

CREATE FUNCTION identity.capture_vehicle_access_grant_event() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO events.domain_event
            (event_type, aggregate_type, aggregate_id, actor_entity_id, payload)
        VALUES (
            'identity.vehicle_access_grant.created',
            'vehicle_unit',
            NEW.vehicle_id,
            NEW.granted_by,
            jsonb_build_object(
                'access_grant_id', NEW.access_grant_id,
                'participant_id', NEW.participant_id,
                'access_level', NEW.access_level,
                'valid_during', NEW.valid_during::text
            )
        );
    ELSIF OLD.access_status = 'active' AND NEW.access_status = 'revoked' THEN
        INSERT INTO events.domain_event
            (event_type, aggregate_type, aggregate_id, actor_entity_id, payload)
        VALUES (
            'identity.vehicle_access_grant.revoked',
            'vehicle_unit',
            NEW.vehicle_id,
            NEW.revoked_by,
            jsonb_build_object(
                'access_grant_id', NEW.access_grant_id,
                'participant_id', NEW.participant_id,
                'access_level', NEW.access_level,
                'revocation_reason', NEW.revocation_reason,
                'revoked_at', NEW.revoked_at
            )
        );
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER vehicle_access_grant_event_capture
    AFTER INSERT OR UPDATE OF access_status ON identity.vehicle_access_grant
    FOR EACH ROW EXECUTE FUNCTION identity.capture_vehicle_access_grant_event();


CREATE FUNCTION identity.prevent_vehicle_access_grant_rewrite() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(
        NEW.vehicle_id,
        NEW.participant_id,
        NEW.access_level,
        NEW.valid_during,
        NEW.granted_by,
        NEW.created_at
    ) IS DISTINCT FROM ROW(
        OLD.vehicle_id,
        OLD.participant_id,
        OLD.access_level,
        OLD.valid_during,
        OLD.granted_by,
        OLD.created_at
    ) THEN
        RAISE EXCEPTION 'Vehicle access grant scope and provenance are immutable'
            USING ERRCODE = '55000';
    END IF;

    IF OLD.access_status <> 'active' OR NEW.access_status <> 'revoked' THEN
        RAISE EXCEPTION 'A vehicle access grant can only transition once from active to revoked'
            USING ERRCODE = '55000';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER vehicle_access_grant_revoke_only
    BEFORE UPDATE ON identity.vehicle_access_grant
    FOR EACH ROW EXECUTE FUNCTION identity.prevent_vehicle_access_grant_rewrite();
