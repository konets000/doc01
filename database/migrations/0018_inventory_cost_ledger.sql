-- DOC01 migration 0018: attributable, append-only inventory cost records.

ALTER TABLE inventory.inventory_cost
    ADD COLUMN created_by UUID REFERENCES participants.participant(entity_id),
    ADD COLUMN supersedes_inventory_cost_id UUID
        REFERENCES inventory.inventory_cost(inventory_cost_id),
    ADD COLUMN correction_reason TEXT,
    ADD CONSTRAINT inventory_cost_correction_metadata_check CHECK (
        (supersedes_inventory_cost_id IS NULL AND correction_reason IS NULL)
        OR (
            supersedes_inventory_cost_id IS NOT NULL
            AND correction_reason IS NOT NULL
            AND length(trim(correction_reason)) >= 12
        )
    ),
    ADD CONSTRAINT inventory_cost_no_self_correction CHECK (
        supersedes_inventory_cost_id IS NULL
        OR supersedes_inventory_cost_id <> inventory_cost_id
    );

CREATE UNIQUE INDEX inventory_cost_single_successor_idx
    ON inventory.inventory_cost (supersedes_inventory_cost_id)
    WHERE supersedes_inventory_cost_id IS NOT NULL;
CREATE INDEX inventory_cost_position_history_idx
    ON inventory.inventory_cost (inventory_position_id, created_at, inventory_cost_id);

CREATE FUNCTION inventory.validate_inventory_cost_insert() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    predecessor_position_id UUID;
BEGIN
    IF NEW.created_by IS NULL THEN
        RAISE EXCEPTION 'Inventory costs require an attributable creator'
            USING ERRCODE = '23514';
    END IF;

    IF NEW.supersedes_inventory_cost_id IS NOT NULL THEN
        SELECT inventory_position_id
          INTO predecessor_position_id
          FROM inventory.inventory_cost
         WHERE inventory_cost_id = NEW.supersedes_inventory_cost_id
         FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'The cost record being corrected does not exist'
                USING ERRCODE = '23503';
        END IF;
        IF predecessor_position_id IS DISTINCT FROM NEW.inventory_position_id THEN
            RAISE EXCEPTION 'A cost correction must remain within the same inventory position'
                USING ERRCODE = '23514';
        END IF;
        IF EXISTS (
            SELECT 1
              FROM inventory.inventory_cost successor
             WHERE successor.supersedes_inventory_cost_id = NEW.supersedes_inventory_cost_id
        ) THEN
            RAISE EXCEPTION 'Only the current cost record can receive a correction'
                USING ERRCODE = '23514';
        END IF;
    END IF;

    IF NEW.evidence_assertion_id IS NOT NULL
       AND NOT EXISTS (
            SELECT 1
              FROM evidence.assertion assertion
              JOIN inventory.inventory_position position
                ON position.entity_id = NEW.inventory_position_id
             WHERE assertion.assertion_id = NEW.evidence_assertion_id
               AND identity.resolve_canonical_vehicle_id(assertion.subject_entity_id)
                   = identity.resolve_canonical_vehicle_id(position.vehicle_id)
       ) THEN
        RAISE EXCEPTION 'Cost evidence must refer to the same canonical vehicle as the inventory position'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER inventory_cost_validate_insert
    BEFORE INSERT ON inventory.inventory_cost
    FOR EACH ROW EXECUTE FUNCTION inventory.validate_inventory_cost_insert();

CREATE FUNCTION inventory.prevent_inventory_cost_mutation() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Inventory cost records are append-only; create a correction record instead'
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER inventory_cost_append_only
    BEFORE UPDATE OR DELETE ON inventory.inventory_cost
    FOR EACH ROW EXECUTE FUNCTION inventory.prevent_inventory_cost_mutation();
