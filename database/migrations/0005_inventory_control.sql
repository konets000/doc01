-- DOC01 migration 0005: inventory is commercial control, not ownership or vehicle identity.
CREATE SCHEMA IF NOT EXISTS inventory;

CREATE TABLE inventory.inventory_position (
    entity_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    vehicle_id UUID NOT NULL REFERENCES identity.vehicle_unit(entity_id),
    participant_id UUID NOT NULL REFERENCES participants.participant(entity_id),
    authorization_id UUID NOT NULL REFERENCES ownership.selling_authorization(authorization_id),
    position_type TEXT NOT NULL
        CHECK (position_type IN ('dealer_stock', 'consignment', 'brokerage', 'private_sale', 'wholesale')),
    position_status TEXT NOT NULL DEFAULT 'open'
        CHECK (position_status IN ('open', 'suspended', 'closed', 'disputed')),
    opened_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    closed_at TIMESTAMPTZ,
    created_by UUID REFERENCES participants.participant(entity_id),
    CHECK ((position_status <> 'closed') OR closed_at IS NOT NULL)
);
CREATE TRIGGER inventory_position_entity_type_check
    BEFORE INSERT OR UPDATE ON inventory.inventory_position
    FOR EACH ROW EXECUTE FUNCTION core.require_entity_type('inventory_position');

CREATE FUNCTION inventory.enforce_selling_authorization() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
          FROM ownership.selling_authorization authorization
         WHERE authorization.authorization_id = NEW.authorization_id
           AND authorization.vehicle_id = NEW.vehicle_id
           AND authorization.authorized_party_id = NEW.participant_id
           AND authorization.authorization_status = 'active'
           AND authorization.permissions @> ARRAY['advertise']::TEXT[]
           AND authorization.valid_during @> clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'An active advertise authorization for this vehicle and participant is required'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER inventory_requires_authority
    BEFORE INSERT OR UPDATE OF vehicle_id, participant_id, authorization_id
    ON inventory.inventory_position
    FOR EACH ROW EXECUTE FUNCTION inventory.enforce_selling_authorization();

CREATE TABLE inventory.availability_period (
    availability_period_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    inventory_position_id UUID NOT NULL REFERENCES inventory.inventory_position(entity_id),
    availability_status TEXT NOT NULL
        CHECK (availability_status IN ('available', 'temporarily_unavailable', 'reserved', 'sold', 'withdrawn')),
    valid_during TSTZRANGE NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (core.is_valid_tstzrange(valid_during)),
    EXCLUDE USING gist (inventory_position_id WITH =, valid_during WITH &&)
);
CREATE INDEX inventory_availability_status_idx
    ON inventory.availability_period (availability_status);

CREATE TABLE inventory.inventory_cost (
    inventory_cost_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    inventory_position_id UUID NOT NULL REFERENCES inventory.inventory_position(entity_id),
    cost_category TEXT NOT NULL
        CHECK (cost_category IN ('acquisition', 'transport', 'inspection', 'repair', 'preparation',
            'storage', 'financing', 'insurance', 'marketing', 'commission', 'other')),
    amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0),
    currency_code CHAR(3) NOT NULL REFERENCES core.currency(currency_code),
    incurred_at TIMESTAMPTZ NOT NULL,
    paid_by UUID REFERENCES participants.participant(entity_id),
    payment_status TEXT NOT NULL DEFAULT 'unknown'
        CHECK (payment_status IN ('unknown', 'unpaid', 'partially_paid', 'paid', 'disputed')),
    evidence_assertion_id UUID REFERENCES evidence.assertion(assertion_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX inventory_cost_position_idx
    ON inventory.inventory_cost (inventory_position_id, incurred_at);
