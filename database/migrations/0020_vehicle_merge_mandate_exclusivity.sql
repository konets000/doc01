-- DOC01 migration 0020: preserve mandate exclusivity when physical identities merge.
--
-- Two vehicles may legitimately have separate active mandates while their
-- identities are unresolved. A reviewed merge changes their canonical
-- identity; reject the merge if it would make those mandates mutually
-- exclusive under ADR-0007.

CREATE FUNCTION ownership.prevent_mandate_conflict_on_vehicle_merge() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    lock_vehicle_id UUID;
    conflicting_authorization UUID;
BEGIN
    -- The activation API and migration 0019 trigger use this exact lock key.
    -- Acquire both canonical IDs in stable order to avoid merge/merge deadlocks.
    FOR lock_vehicle_id IN
        SELECT vehicle_id
          FROM unnest(ARRAY[NEW.redirected_vehicle_id, NEW.canonical_vehicle_id])
               AS ids(vehicle_id)
         ORDER BY vehicle_id
    LOOP
        PERFORM pg_advisory_xact_lock(
            hashtextextended(lock_vehicle_id::TEXT, 0)
        );
    END LOOP;

    -- The earlier redirect-validation trigger disallows redirect chains and
    -- redirecting an identity that already has aliases. The destination may
    -- already have aliases, which are resolved to its canonical ID here.
    SELECT left_auth.authorization_id
      INTO conflicting_authorization
      FROM ownership.selling_authorization left_auth
      JOIN ownership.selling_authorization right_auth
        ON left_auth.authorization_id < right_auth.authorization_id
     WHERE left_auth.authorization_status = 'active'
       AND right_auth.authorization_status = 'active'
       AND left_auth.valid_during && right_auth.valid_during
       AND (left_auth.exclusive OR right_auth.exclusive)
       AND (
            (
                identity.resolve_canonical_vehicle_id(left_auth.vehicle_id)
                    = NEW.redirected_vehicle_id
                AND identity.resolve_canonical_vehicle_id(right_auth.vehicle_id)
                    = NEW.canonical_vehicle_id
            )
            OR
            (
                identity.resolve_canonical_vehicle_id(right_auth.vehicle_id)
                    = NEW.redirected_vehicle_id
                AND identity.resolve_canonical_vehicle_id(left_auth.vehicle_id)
                    = NEW.canonical_vehicle_id
            )
       )
     ORDER BY left_auth.authorization_id, right_auth.authorization_id
     LIMIT 1;

    IF conflicting_authorization IS NOT NULL THEN
        RAISE EXCEPTION
            'Vehicle merge would combine overlapping exclusive selling authorizations; conflicting authorization %',
            conflicting_authorization
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

-- Fires after vehicle_redirect_validation (trigger names are alphabetical).
CREATE TRIGGER zz_vehicle_redirect_mandate_exclusivity_guard
    BEFORE INSERT ON identity.vehicle_redirect
    FOR EACH ROW
    EXECUTE FUNCTION ownership.prevent_mandate_conflict_on_vehicle_merge();
