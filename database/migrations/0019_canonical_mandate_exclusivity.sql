-- DOC01 migration 0019: serialize exclusive selling mandates by canonical physical vehicle.

CREATE FUNCTION ownership.enforce_canonical_vehicle_mandate_exclusivity() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    canonical_vehicle_id UUID;
    conflicting_authorization UUID;
BEGIN
    IF NEW.authorization_status <> 'active' THEN
        RETURN NEW;
    END IF;

    canonical_vehicle_id := identity.resolve_canonical_vehicle_id(NEW.vehicle_id);

    -- Serialize all activations for the same canonical physical vehicle.
    -- Hash collisions only cause harmless extra serialization.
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

CREATE TRIGGER selling_authorization_canonical_exclusivity_guard
    BEFORE INSERT OR UPDATE OF authorization_status, vehicle_id, valid_during, exclusive
    ON ownership.selling_authorization
    FOR EACH ROW
    EXECUTE FUNCTION ownership.enforce_canonical_vehicle_mandate_exclusivity();

-- A vehicle merge changes the canonical identity used by every mandate.
-- Lock both identity keys and reject a merge that would create a cross-identity
-- exclusivity conflict. Existing aliases of the destination resolve to its ID.
CREATE FUNCTION ownership.prevent_mandate_conflict_on_vehicle_merge() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    lock_vehicle_id UUID;
    conflicting_authorization UUID;
BEGIN
    -- Match the advisory-lock key used by mandate activation. Lock in a stable
    -- order so two attempted merges cannot deadlock by acquiring opposite keys.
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

-- PostgreSQL fires same-kind triggers alphabetically. The zz_ prefix ensures
-- the existing redirect validator has first rejected alias/chain targets.
CREATE TRIGGER zz_vehicle_redirect_mandate_exclusivity_guard
    BEFORE INSERT ON identity.vehicle_redirect
    FOR EACH ROW
    EXECUTE FUNCTION ownership.prevent_mandate_conflict_on_vehicle_merge();
