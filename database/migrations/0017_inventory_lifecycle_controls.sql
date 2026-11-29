-- DOC01 migration 0017: auditable inventory lifecycle and mandate-revocation effects.

ALTER TABLE inventory.availability_period
    ADD COLUMN created_by UUID REFERENCES participants.participant(entity_id),
    ADD COLUMN transition_reason TEXT,
    ADD COLUMN superseded_at TIMESTAMPTZ,
    ADD COLUMN closed_by UUID REFERENCES participants.participant(entity_id),
    ADD COLUMN close_reason TEXT,
    ADD CONSTRAINT availability_period_close_metadata_check CHECK (
        (superseded_at IS NULL AND closed_by IS NULL AND close_reason IS NULL)
        OR (superseded_at IS NOT NULL AND closed_by IS NOT NULL
            AND close_reason IS NOT NULL AND length(trim(close_reason)) >= 12)
    );

CREATE TABLE inventory.position_status_history (
    transition_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    inventory_position_id UUID NOT NULL REFERENCES inventory.inventory_position(entity_id),
    previous_status TEXT NOT NULL CHECK (previous_status IN ('open', 'suspended', 'closed', 'disputed')),
    new_status TEXT NOT NULL CHECK (new_status IN ('open', 'suspended', 'closed', 'disputed')),
    changed_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    change_reason TEXT NOT NULL CHECK (length(trim(change_reason)) >= 12),
    effective_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (previous_status <> new_status)
);
CREATE INDEX inventory_position_status_history_idx
    ON inventory.position_status_history (inventory_position_id, recorded_at DESC);

CREATE TABLE inventory.availability_transition_history (
    transition_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    inventory_position_id UUID NOT NULL REFERENCES inventory.inventory_position(entity_id),
    previous_status TEXT NOT NULL CHECK (previous_status IN ('available', 'temporarily_unavailable', 'reserved', 'sold', 'withdrawn')),
    new_status TEXT NOT NULL CHECK (new_status IN ('available', 'temporarily_unavailable', 'reserved', 'sold', 'withdrawn')),
    changed_by UUID NOT NULL REFERENCES participants.participant(entity_id),
    change_reason TEXT NOT NULL CHECK (length(trim(change_reason)) >= 12),
    effective_at TIMESTAMPTZ NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (previous_status <> new_status)
);
CREATE INDEX inventory_availability_history_idx
    ON inventory.availability_transition_history (inventory_position_id, recorded_at DESC);

CREATE FUNCTION inventory.prevent_history_mutation() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = '55000';
END;
$$;
CREATE TRIGGER inventory_position_status_history_immutable
    BEFORE UPDATE OR DELETE ON inventory.position_status_history
    FOR EACH ROW EXECUTE FUNCTION inventory.prevent_history_mutation();
CREATE TRIGGER inventory_availability_transition_history_immutable
    BEFORE UPDATE OR DELETE ON inventory.availability_transition_history
    FOR EACH ROW EXECUTE FUNCTION inventory.prevent_history_mutation();

CREATE OR REPLACE FUNCTION inventory.enforce_selling_authorization() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.position_status <> 'open' THEN
        RETURN NEW;
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM ownership.selling_authorization authz
         WHERE authz.authorization_id = NEW.authorization_id
           AND authz.vehicle_id = NEW.vehicle_id
           AND authz.authorized_party_id = NEW.participant_id
           AND authz.authorization_status = 'active'
           AND authz.permissions @> ARRAY['advertise']::TEXT[]
           AND authz.valid_during @> clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'An active advertise authorization for this vehicle and participant is required'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER inventory_requires_authority ON inventory.inventory_position;
CREATE TRIGGER inventory_requires_authority
    BEFORE INSERT OR UPDATE OF vehicle_id, participant_id, authorization_id, position_status
    ON inventory.inventory_position
    FOR EACH ROW EXECUTE FUNCTION inventory.enforce_selling_authorization();

CREATE FUNCTION inventory.advance_availability_period(
    p_inventory_position_id UUID,
    p_new_status TEXT,
    p_actor_id UUID,
    p_reason TEXT,
    p_effective_at TIMESTAMPTZ
) RETURNS VOID
LANGUAGE plpgsql AS $$
DECLARE
    current_period inventory.availability_period%ROWTYPE;
    effective_time TIMESTAMPTZ;
BEGIN
    IF p_actor_id IS NULL OR p_reason IS NULL OR length(trim(p_reason)) < 12 THEN
        RAISE EXCEPTION 'Availability transitions require an actor and a reason of at least 12 characters'
            USING ERRCODE = '23514';
    END IF;

    SELECT * INTO current_period
      FROM inventory.availability_period
     WHERE inventory_position_id = p_inventory_position_id
       AND upper_inf(valid_during)
     ORDER BY lower(valid_during) DESC
     LIMIT 1
     FOR UPDATE;

    IF NOT FOUND OR current_period.availability_status = p_new_status THEN
        RETURN;
    END IF;

    -- Reserved and terminal outcomes are transaction-controlled, not operator CRUD.
    IF current_period.availability_status IN ('reserved', 'sold', 'withdrawn') THEN
        RETURN;
    END IF;

    IF current_period.availability_status = 'available'
       AND p_new_status NOT IN ('temporarily_unavailable', 'withdrawn') THEN
        RAISE EXCEPTION 'Invalid availability transition from % to %',
            current_period.availability_status, p_new_status USING ERRCODE = '23514';
    END IF;
    IF current_period.availability_status = 'temporarily_unavailable'
       AND p_new_status NOT IN ('available', 'withdrawn') THEN
        RAISE EXCEPTION 'Invalid availability transition from % to %',
            current_period.availability_status, p_new_status USING ERRCODE = '23514';
    END IF;

    effective_time := GREATEST(p_effective_at, lower(current_period.valid_during));
    IF effective_time > lower(current_period.valid_during) THEN
        UPDATE inventory.availability_period
           SET valid_during = tstzrange(lower(valid_during), effective_time, '[)'),
               superseded_at = clock_timestamp(),
               closed_by = p_actor_id,
               close_reason = p_reason
         WHERE availability_period_id = current_period.availability_period_id;

        INSERT INTO inventory.availability_period
            (inventory_position_id, availability_status, valid_during, created_by, transition_reason)
        VALUES
            (p_inventory_position_id, p_new_status,
             tstzrange(effective_time, NULL, '[)'), p_actor_id, p_reason);
    ELSE
        UPDATE inventory.availability_period
           SET availability_status = p_new_status,
               created_by = p_actor_id,
               transition_reason = p_reason,
               recorded_at = clock_timestamp()
         WHERE availability_period_id = current_period.availability_period_id;
    END IF;

    INSERT INTO inventory.availability_transition_history
        (inventory_position_id, previous_status, new_status, changed_by, change_reason, effective_at)
    VALUES
        (p_inventory_position_id, current_period.availability_status, p_new_status,
         p_actor_id, p_reason, effective_time);
END;
$$;

CREATE FUNCTION inventory.validate_position_status_transition() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    actor_text TEXT;
    reason_text TEXT;
BEGIN
    IF OLD.position_status IS NOT DISTINCT FROM NEW.position_status THEN
        RETURN NEW;
    END IF;

    IF NOT (
        (OLD.position_status = 'open' AND NEW.position_status IN ('suspended', 'disputed', 'closed'))
        OR (OLD.position_status = 'suspended' AND NEW.position_status IN ('open', 'disputed', 'closed'))
        OR (OLD.position_status = 'disputed' AND NEW.position_status IN ('suspended', 'closed'))
    ) THEN
        RAISE EXCEPTION 'Invalid inventory position transition from % to %',
            OLD.position_status, NEW.position_status USING ERRCODE = '23514';
    END IF;

    actor_text := NULLIF(current_setting('doc01.actor_id', TRUE), '');
    reason_text := NULLIF(current_setting('doc01.status_reason', TRUE), '');
    IF actor_text IS NULL OR reason_text IS NULL OR length(trim(reason_text)) < 12 THEN
        RAISE EXCEPTION 'Inventory position transitions require an audited actor and reason'
            USING ERRCODE = '23514';
    END IF;

    IF NEW.position_status = 'closed' AND NEW.closed_at IS NULL THEN
        NEW.closed_at := clock_timestamp();
    END IF;

    INSERT INTO inventory.position_status_history
        (inventory_position_id, previous_status, new_status, changed_by, change_reason)
    VALUES
        (NEW.entity_id, OLD.position_status, NEW.position_status, actor_text::UUID, reason_text);
    RETURN NEW;
END;
$$;
CREATE TRIGGER inventory_position_status_transition_guard
    BEFORE UPDATE OF position_status ON inventory.inventory_position
    FOR EACH ROW EXECUTE FUNCTION inventory.validate_position_status_transition();

CREATE FUNCTION inventory.apply_position_status_to_availability() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    target_status TEXT;
    actor_text TEXT;
    reason_text TEXT;
BEGIN
    IF OLD.position_status IS NOT DISTINCT FROM NEW.position_status THEN
        RETURN NEW;
    END IF;
    target_status := CASE
        WHEN NEW.position_status IN ('suspended', 'disputed') THEN 'temporarily_unavailable'
        WHEN NEW.position_status = 'closed' THEN 'withdrawn'
        ELSE NULL
    END;
    IF target_status IS NULL THEN
        RETURN NEW;
    END IF;

    actor_text := NULLIF(current_setting('doc01.actor_id', TRUE), '');
    reason_text := NULLIF(current_setting('doc01.status_reason', TRUE), '');
    IF actor_text IS NULL OR reason_text IS NULL THEN
        RAISE EXCEPTION 'Inventory availability propagation requires an audited actor and reason'
            USING ERRCODE = '23514';
    END IF;

    PERFORM inventory.advance_availability_period(
        NEW.entity_id, target_status, actor_text::UUID, reason_text, clock_timestamp()
    );
    RETURN NEW;
END;
$$;
CREATE TRIGGER inventory_position_status_availability
    AFTER UPDATE OF position_status ON inventory.inventory_position
    FOR EACH ROW EXECUTE FUNCTION inventory.apply_position_status_to_availability();

CREATE FUNCTION inventory.suspend_positions_for_authority_change() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.authorization_status IS NOT DISTINCT FROM NEW.authorization_status THEN
        RETURN NEW;
    END IF;
    IF NEW.authorization_status IN ('revoked', 'rejected', 'expired') THEN
        UPDATE inventory.inventory_position
           SET position_status = 'suspended'
         WHERE authorization_id = NEW.authorization_id
           AND position_status = 'open';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER selling_authorization_suspends_inventory
    AFTER UPDATE OF authorization_status ON ownership.selling_authorization
    FOR EACH ROW EXECUTE FUNCTION inventory.suspend_positions_for_authority_change();
