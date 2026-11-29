-- DOC01 migration 0014: map canonical text predicates to JSONB string values.

CREATE OR REPLACE FUNCTION evidence.validate_assertion_value() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    expected_type TEXT;
    expected_dimension TEXT;
    requires_unit BOOLEAN;
    actual_type TEXT;
    expected_json_type TEXT;
BEGIN
    SELECT value_type, unit_dimension, unit_required
      INTO expected_type, expected_dimension, requires_unit
      FROM evidence.predicate
     WHERE predicate_code = NEW.predicate_code;

    IF expected_type = 'entity' THEN
        IF NEW.object_entity_id IS NULL OR NEW.value_json IS NOT NULL THEN
            RAISE EXCEPTION 'Predicate % requires an entity reference', NEW.predicate_code
                USING ERRCODE = '23514';
        END IF;
        IF NEW.unit_code IS NOT NULL THEN
            RAISE EXCEPTION 'Entity-valued predicate % cannot have a unit', NEW.predicate_code
                USING ERRCODE = '23514';
        END IF;
    ELSE
        actual_type := jsonb_typeof(NEW.value_json);
        IF expected_type = 'date' THEN
            IF actual_type <> 'string'
               OR (NEW.value_json #>> '{}') !~ '^\d{4}-\d{2}-\d{2}$' THEN
                RAISE EXCEPTION 'Predicate % requires an ISO date string', NEW.predicate_code
                    USING ERRCODE = '23514';
            END IF;
        ELSE
            -- The canonical ontology calls this scalar type "text";
            -- JSONB calls the corresponding value type "string".
            expected_json_type := CASE expected_type
                WHEN 'text' THEN 'string'
                ELSE expected_type
            END;

            IF actual_type IS DISTINCT FROM expected_json_type THEN
                RAISE EXCEPTION 'Predicate % requires JSON type %, received %',
                    NEW.predicate_code, expected_json_type, actual_type
                    USING ERRCODE = '23514';
            END IF;
        END IF;

        IF NEW.object_entity_id IS NOT NULL THEN
            RAISE EXCEPTION 'Literal predicate % cannot contain an entity reference',
                NEW.predicate_code USING ERRCODE = '23514';
        END IF;
    END IF;

    IF requires_unit AND NEW.unit_code IS NULL THEN
        RAISE EXCEPTION 'Predicate % requires a measurement unit', NEW.predicate_code
            USING ERRCODE = '23514';
    END IF;

    IF NEW.unit_code IS NOT NULL AND expected_dimension IS NOT NULL
       AND NOT EXISTS (
           SELECT 1
             FROM core.measurement_unit
            WHERE unit_code = NEW.unit_code
              AND dimension_code = expected_dimension
       ) THEN
        RAISE EXCEPTION 'Unit % is incompatible with predicate %',
            NEW.unit_code, NEW.predicate_code USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;
