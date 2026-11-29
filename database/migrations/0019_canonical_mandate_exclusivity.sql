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
