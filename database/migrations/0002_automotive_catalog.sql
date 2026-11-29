-- DOC01 migration 0002: reusable automotive ontology and market-specific specifications.
CREATE SCHEMA IF NOT EXISTS catalog;

CREATE TABLE catalog.manufacturer (
    entity_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    legal_name TEXT NOT NULL,
    country_of_origin CHAR(2),
    website_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TRIGGER manufacturer_entity_type_check
    BEFORE INSERT OR UPDATE ON catalog.manufacturer
    FOR EACH ROW EXECUTE FUNCTION core.require_entity_type('manufacturer');
CREATE UNIQUE INDEX manufacturer_legal_name_ci_idx
    ON catalog.manufacturer (lower(legal_name));

CREATE TABLE catalog.brand (
    entity_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    brand_name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TRIGGER brand_entity_type_check
    BEFORE INSERT OR UPDATE ON catalog.brand
    FOR EACH ROW EXECUTE FUNCTION core.require_entity_type('brand');
CREATE UNIQUE INDEX brand_name_ci_idx ON catalog.brand (lower(brand_name));

CREATE TABLE catalog.brand_manufacturer_relationship (
    relationship_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id UUID NOT NULL REFERENCES catalog.brand(entity_id),
    manufacturer_id UUID NOT NULL REFERENCES catalog.manufacturer(entity_id),
    relationship_type TEXT NOT NULL
        CHECK (relationship_type IN ('owned_by', 'manufactured_by', 'licensed_to', 'distributed_by')),
    valid_during TSTZRANGE NOT NULL,
    CHECK (core.is_valid_tstzrange(valid_during)),
    CHECK (brand_id <> manufacturer_id)
);
CREATE INDEX brand_manufacturer_lookup_idx
    ON catalog.brand_manufacturer_relationship (brand_id, manufacturer_id);

CREATE TABLE catalog.vehicle_concept (
    entity_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    brand_id UUID NOT NULL REFERENCES catalog.brand(entity_id),
    concept_name TEXT NOT NULL,
    vehicle_category TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TRIGGER vehicle_concept_entity_type_check
    BEFORE INSERT OR UPDATE ON catalog.vehicle_concept
    FOR EACH ROW EXECUTE FUNCTION core.require_entity_type('vehicle_concept');
CREATE UNIQUE INDEX vehicle_concept_brand_name_ci_idx
    ON catalog.vehicle_concept (brand_id, lower(concept_name));

CREATE TABLE catalog.vehicle_concept_alias (
    alias_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    vehicle_concept_id UUID NOT NULL REFERENCES catalog.vehicle_concept(entity_id),
    alias TEXT NOT NULL,
    jurisdiction_id UUID REFERENCES core.jurisdiction(jurisdiction_id),
    language_tag TEXT,
    source_note TEXT,
    UNIQUE (vehicle_concept_id, alias, jurisdiction_id)
);

CREATE TABLE catalog.vehicle_generation (
    entity_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    vehicle_concept_id UUID NOT NULL REFERENCES catalog.vehicle_concept(entity_id),
    generation_code TEXT NOT NULL,
    generation_name TEXT,
    first_model_year SMALLINT,
    last_model_year SMALLINT,
    CHECK (first_model_year IS NULL OR first_model_year BETWEEN 1886 AND 2200),
    CHECK (last_model_year IS NULL OR last_model_year BETWEEN 1886 AND 2200),
    CHECK (first_model_year IS NULL OR last_model_year IS NULL OR first_model_year <= last_model_year),
    UNIQUE (vehicle_concept_id, generation_code)
);
CREATE TRIGGER vehicle_generation_entity_type_check
    BEFORE INSERT OR UPDATE ON catalog.vehicle_generation
    FOR EACH ROW EXECUTE FUNCTION core.require_entity_type('vehicle_generation');

CREATE TABLE catalog.generation_market_period (
    market_period_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    generation_id UUID NOT NULL REFERENCES catalog.vehicle_generation(entity_id),
    jurisdiction_id UUID NOT NULL REFERENCES core.jurisdiction(jurisdiction_id),
    production_during TSTZRANGE,
    first_model_year SMALLINT,
    last_model_year SMALLINT,
    CHECK (production_during IS NULL OR core.is_valid_tstzrange(production_during)),
    CHECK (first_model_year IS NULL OR first_model_year BETWEEN 1886 AND 2200),
    CHECK (last_model_year IS NULL OR last_model_year BETWEEN 1886 AND 2200),
    CHECK (first_model_year IS NULL OR last_model_year IS NULL OR first_model_year <= last_model_year)
);

CREATE TABLE catalog.vehicle_specification (
    entity_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    generation_id UUID NOT NULL REFERENCES catalog.vehicle_generation(entity_id),
    jurisdiction_id UUID NOT NULL REFERENCES core.jurisdiction(jurisdiction_id),
    model_year SMALLINT NOT NULL CHECK (model_year BETWEEN 1886 AND 2200),
    variant_code TEXT NOT NULL DEFAULT 'standard',
    display_name TEXT NOT NULL,
    production_during TSTZRANGE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (production_during IS NULL OR core.is_valid_tstzrange(production_during)),
    UNIQUE (generation_id, jurisdiction_id, model_year, variant_code)
);
CREATE TRIGGER vehicle_specification_entity_type_check
    BEFORE INSERT OR UPDATE ON catalog.vehicle_specification
    FOR EACH ROW EXECUTE FUNCTION core.require_entity_type('vehicle_specification');

CREATE TABLE catalog.engine_family (
    entity_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    manufacturer_id UUID NOT NULL REFERENCES catalog.manufacturer(entity_id),
    family_code TEXT NOT NULL,
    display_name TEXT NOT NULL,
    UNIQUE (manufacturer_id, family_code)
);
CREATE TRIGGER engine_family_entity_type_check
    BEFORE INSERT OR UPDATE ON catalog.engine_family
    FOR EACH ROW EXECUTE FUNCTION core.require_entity_type('engine_family');

CREATE TABLE catalog.engine_variant (
    engine_variant_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    engine_family_id UUID NOT NULL REFERENCES catalog.engine_family(entity_id),
    variant_code TEXT NOT NULL,
    displacement_cc INTEGER CHECK (displacement_cc IS NULL OR displacement_cc > 0),
    cylinder_count SMALLINT CHECK (cylinder_count IS NULL OR cylinder_count > 0),
    induction_type TEXT,
    UNIQUE (engine_family_id, variant_code)
);

CREATE TABLE catalog.transmission_family (
    entity_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    manufacturer_id UUID REFERENCES catalog.manufacturer(entity_id),
    family_code TEXT NOT NULL,
    display_name TEXT NOT NULL,
    UNIQUE NULLS NOT DISTINCT (manufacturer_id, family_code)
);
CREATE TRIGGER transmission_family_entity_type_check
    BEFORE INSERT OR UPDATE ON catalog.transmission_family
    FOR EACH ROW EXECUTE FUNCTION core.require_entity_type('transmission_family');

CREATE TABLE catalog.transmission_variant (
    transmission_variant_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    transmission_family_id UUID NOT NULL REFERENCES catalog.transmission_family(entity_id),
    variant_code TEXT NOT NULL,
    transmission_type TEXT NOT NULL,
    forward_gear_count SMALLINT CHECK (forward_gear_count IS NULL OR forward_gear_count > 0),
    UNIQUE (transmission_family_id, variant_code)
);

CREATE TABLE catalog.powertrain_configuration (
    entity_id UUID PRIMARY KEY REFERENCES core.entity(entity_id),
    engine_variant_id UUID REFERENCES catalog.engine_variant(engine_variant_id),
    transmission_variant_id UUID REFERENCES catalog.transmission_variant(transmission_variant_id),
    drivetrain_type TEXT,
    primary_energy_source TEXT NOT NULL,
    hybrid_type TEXT,
    maximum_power_kw NUMERIC(9,2) CHECK (maximum_power_kw IS NULL OR maximum_power_kw > 0),
    CHECK (engine_variant_id IS NOT NULL OR primary_energy_source IN ('electric', 'hydrogen'))
);
CREATE TRIGGER powertrain_configuration_entity_type_check
    BEFORE INSERT OR UPDATE ON catalog.powertrain_configuration
    FOR EACH ROW EXECUTE FUNCTION core.require_entity_type('powertrain_configuration');

CREATE TABLE catalog.specification_powertrain (
    specification_id UUID NOT NULL REFERENCES catalog.vehicle_specification(entity_id),
    powertrain_configuration_id UUID NOT NULL REFERENCES catalog.powertrain_configuration(entity_id),
    applicability_during TSTZRANGE,
    PRIMARY KEY (specification_id, powertrain_configuration_id),
    CHECK (applicability_during IS NULL OR core.is_valid_tstzrange(applicability_during))
);

CREATE TABLE catalog.attribute_definition (
    attribute_code TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    value_type TEXT NOT NULL
        CHECK (value_type IN ('text', 'number', 'boolean', 'date', 'object', 'array')),
    unit_dimension TEXT,
    unit_required BOOLEAN NOT NULL DEFAULT FALSE,
    description TEXT
);

CREATE TABLE catalog.attribute_allowed_unit (
    attribute_code TEXT NOT NULL REFERENCES catalog.attribute_definition(attribute_code),
    unit_code TEXT NOT NULL REFERENCES core.measurement_unit(unit_code),
    PRIMARY KEY (attribute_code, unit_code)
);

CREATE TABLE catalog.specification_attribute_value (
    specification_id UUID NOT NULL REFERENCES catalog.vehicle_specification(entity_id),
    attribute_code TEXT NOT NULL REFERENCES catalog.attribute_definition(attribute_code),
    value_json JSONB NOT NULL,
    unit_code TEXT REFERENCES core.measurement_unit(unit_code),
    source_note TEXT,
    PRIMARY KEY (specification_id, attribute_code)
);

CREATE FUNCTION catalog.validate_specification_attribute() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    expected_type TEXT;
    unit_required_value BOOLEAN;
    expected_dimension TEXT;
    actual_type TEXT;
BEGIN
    SELECT value_type, unit_required, unit_dimension
      INTO expected_type, unit_required_value, expected_dimension
      FROM catalog.attribute_definition
     WHERE attribute_code = NEW.attribute_code;

    actual_type := jsonb_typeof(NEW.value_json);

    IF expected_type = 'date' THEN
        IF actual_type <> 'string' OR (NEW.value_json #>> '{}') !~ '^\d{4}-\d{2}-\d{2}$' THEN
            RAISE EXCEPTION 'Attribute % requires an ISO date string', NEW.attribute_code
                USING ERRCODE = '23514';
        END IF;
    ELSIF actual_type IS DISTINCT FROM expected_type THEN
        RAISE EXCEPTION 'Attribute % requires JSON type %, received %',
            NEW.attribute_code, expected_type, actual_type
            USING ERRCODE = '23514';
    END IF;

    IF unit_required_value AND NEW.unit_code IS NULL THEN
        RAISE EXCEPTION 'Attribute % requires a measurement unit', NEW.attribute_code
            USING ERRCODE = '23514';
    END IF;

    IF NEW.unit_code IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM catalog.attribute_allowed_unit
         WHERE attribute_code = NEW.attribute_code AND unit_code = NEW.unit_code
    ) THEN
        RAISE EXCEPTION 'Unit % is not permitted for attribute %',
            NEW.unit_code, NEW.attribute_code USING ERRCODE = '23514';
    END IF;

    IF NEW.unit_code IS NOT NULL AND expected_dimension IS NOT NULL
       AND NOT EXISTS (
           SELECT 1 FROM core.measurement_unit
            WHERE unit_code = NEW.unit_code AND dimension_code = expected_dimension
       ) THEN
        RAISE EXCEPTION 'Unit % has the wrong dimension for attribute %',
            NEW.unit_code, NEW.attribute_code USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER specification_attribute_validation
    BEFORE INSERT OR UPDATE ON catalog.specification_attribute_value
    FOR EACH ROW EXECUTE FUNCTION catalog.validate_specification_attribute();

INSERT INTO catalog.attribute_definition
    (attribute_code, display_name, value_type, unit_dimension, unit_required)
VALUES
    ('engine.displacement', 'Engine displacement', 'number', 'volume', TRUE),
    ('vehicle.length', 'Overall length', 'number', 'length', TRUE),
    ('vehicle.mass', 'Curb mass', 'number', 'mass', TRUE),
    ('power.maximum', 'Maximum power', 'number', 'power', TRUE),
    ('body.doors', 'Number of doors', 'number', NULL, FALSE),
    ('vehicle.market_name', 'Market display name', 'text', NULL, FALSE)
ON CONFLICT (attribute_code) DO NOTHING;

INSERT INTO catalog.attribute_allowed_unit (attribute_code, unit_code) VALUES
    ('engine.displacement', 'cc'),
    ('vehicle.length', 'mm'),
    ('vehicle.mass', 'kg'),
    ('power.maximum', 'kW')
ON CONFLICT DO NOTHING;

CREATE INDEX vehicle_concept_name_search_idx
    ON catalog.vehicle_concept USING gin (to_tsvector('simple', concept_name));
CREATE INDEX specification_generation_market_idx
    ON catalog.vehicle_specification (generation_id, jurisdiction_id, model_year);
