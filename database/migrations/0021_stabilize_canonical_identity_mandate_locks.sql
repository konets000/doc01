-- DOC01 migration 0021: stabilize canonical identity while mandates activate or identities merge.
--
-- Advisory lock (0, 20070) is a transaction-scoped identity-mapping gate:
-- activation takes it shared before canonical-ID resolution; identity merges
-- take it exclusively before resolving either side. Existing per-vehicle locks
-- remain the narrow locks used to serialize competing mandate sets.

CREATE OR REPLACE FUNCTION ownership.enforce_canonical_vehicle_mandate_exclusivity() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    canonical_vehicle_id UUID;
    conflicting_authorization UUID;
BEGIN
    IF NEW.authorization_status <> 'active' THEN
        RETURN NEW;
    END IF;

    -- Keep the redirect graph stable until this activation commits.
    PERFORM pg_advisory_xact_lock_shared(0, 20070);

    canonical_vehicle_id := identity.resolve_canonical_vehicle_id(NEW.vehicle_id);

    PERFORM pg_advisory_xact_lock(
        hashtextextended(canonical_vehicle_id::TEXT, 0)
    );

    SELECT other.authorization_id
      INTO conflicting_authorization
      FROM ownership.selling_authorization other
     WHERE other.authorization_id <> NEW.authorization_id
       AND other.authorization_status = 'active'
       AND other.valid_during && NEW.valid_during
       AND (other.exclusive OR NEW.exclusive)
       AND identity.resolve_canonical_vehicle_id(other.vehicle_id) = canonical_vehicle_id
     ORDER BY other.authorization_id
     LIMIT 1;

    IF conflicting_authorization IS NOT NULL THEN
        RAISE EXCEPTION
            'An overlapping exclusive selling authorization % already controls canonical vehicle %',
            conflicting_authorization, canonical_vehicle_id
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION identity.enforce_mandate_exclusivity_on_vehicle_redirect() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    redirected_group UUID;
    canonical_group UUID;
    lock_vehicle_id UUID;
    conflicting_authorization UUID;
BEGIN
    -- Prevent canonical mappings from changing during mandate activation.
    PERFORM pg_advisory_xact_lock(0, 20070);

    redirected_group := identity.resolve_canonical_vehicle_id(NEW.redirected_vehicle_id);
    canonical_group := identity.resolve_canonical_vehicle_id(NEW.canonical_vehicle_id);

    IF redirected_group = canonical_group THEN
        RAISE EXCEPTION 'Vehicle redirect source and target already resolve to the same canonical identity'
            USING ERRCODE = '23514';
    END IF;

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
