-- DOC01 migration 0022: one non-closed inventory position per selling authorization.
--
-- Multiple sales channels and commercial offer versions belong to the offer/listing
-- domain. A selling authorization controls at most one live operational position.
-- Suspended and disputed positions retain the slot; terminal closure releases it.

-- Freeze position writes between preflight validation and unique-index creation.
-- Without this lock, a duplicate could be inserted after the check but before
-- CREATE UNIQUE INDEX obtains its table lock.
LOCK TABLE inventory.inventory_position IN SHARE MODE;

DO $migration$
BEGIN
    IF EXISTS (
        SELECT authorization_id
          FROM inventory.inventory_position
         WHERE position_status IN ('open', 'suspended', 'disputed')
         GROUP BY authorization_id
        HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION
            'Cannot apply migration 0022: duplicate non-closed inventory positions exist for a selling authorization; reconcile them before continuing'
            USING ERRCODE = '23514';
    END IF;
END;
$migration$;

CREATE UNIQUE INDEX inventory_one_nonclosed_position_per_authorization_idx
    ON inventory.inventory_position (authorization_id)
    WHERE position_status IN ('open', 'suspended', 'disputed');

COMMENT ON INDEX inventory.inventory_one_nonclosed_position_per_authorization_idx IS
    'A selling authorization may control one non-closed inventory position. Suspended/disputed positions retain the slot; closing releases it.';
