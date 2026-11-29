-- DOC01 migration 0020: prevent identity merges from combining conflicting exclusive mandates.

CREATE FUNCTION identity.enforce_mandate_exclusivity_on_vehicle_redirect() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    redirected_group UUID;
    canonical_group UUID;
    lock_vehicle_id UUID;
    conflicting_authorization UUID;
BEGIN
    redirected_group := identity.resolve_canonical_vehicle_id(NEW.redirected_vehicle_id);
    canonical_group := identity.resolve_canonical_vehicle_id(NEW.canonical_vehicle_id);

    IF redirected_group = canonical_group THEN
        RAISE EXCEPTION 'Vehicle redirect source and target already resolve to the same canonical identity'
            USING ERRCODE = '23514';
    END IF;

    -- Match the lock order used by mandate activation and the merge service:
    -- canonical vehicle IDs, sorted, before any vehicle row locks.
    FOR lock_vehicle_id IN
        SELECT DISTINCT candidate_id
          FROM unnest(ARRAY[redirected_group, canonical_group]) AS candidates(candidate_id)
         ORDER BY candidate_id
    LOOP
        PERFORM pg_advisory_xact_lock(
            hashtextextended(lock_vehicle_id::TEXT, 0)
        );
    END LOOP;

    SELECT first.authorization_id
      INTO conflicting_authorization
      FROM ownership.selling_authorization first
      JOIN ownership.selling_authorization second
        ON second.authorization_id <> first.authorization_id
     WHERE first.authorization_status = 'active'
       AND second.authorization_status = 'active'
       AND first.valid_during && second.valid_during
       AND (first.exclusive OR second.exclusive)
       AND (
           (
               identity.resolve_canonical_vehicle_id(first.vehicle_id) = redirected_group
               AND identity.resolve_canonical_vehicle_id(second.vehicle_id) = canonical_group
           )
           OR
           (
               identity.resolve_canonical_vehicle_id(first.vehicle_id) = canonical_group
               AND identity.resolve_canonical_vehicle_id(second.vehicle_id) = redirected_group
           )
       )
     ORDER BY first.authorization_id
     LIMIT 1;

    IF conflicting_authorization IS NOT NULL THEN
        RAISE EXCEPTION
            'Vehicle merge would combine overlapping exclusive selling mandates; conflicting authorization %',
            conflicting_authorization
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

-- Trigger names determine order in PostgreSQL. Run this guard before the
-- existing redirect validator takes vehicle row locks.
CREATE TRIGGER vehicle_redirect_canonical_mandate_exclusivity
    BEFORE INSERT ON identity.vehicle_redirect
    FOR EACH ROW
    EXECUTE FUNCTION identity.enforce_mandate_exclusivity_on_vehicle_redirect();
