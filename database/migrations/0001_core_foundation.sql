-- DOC01 migration 0001: shared identity, reference data, temporal rules and event log.
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS events;

CREATE TABLE core.entity_type (
    entity_type_code TEXT PRIMARY KEY,
    description TEXT NOT NULL
);

INSERT INTO core.entity_type (entity_type_code, description) VALUES
    ('manufacturer', 'Automotive manufacturer'),
    ('brand', 'Commercial vehicle brand'),
    ('vehicle_concept', 'Marketed vehicle model or concept'),
    ('vehicle_generation', 'Generation of a vehicle concept'),
    ('vehicle_specification', 'Market-specific technical specification'),
    ('engine_family', 'Reusable engine family'),
    ('transmission_family', 'Reusable transmission family'),
    ('powertrain_configuration', 'Reusable powertrain composition'),
    ('participant', 'Person or organization participating in the marketplace'),
    ('vehicle_unit', 'One physical automobile'),
    ('source', 'Origin of an information record'),
    ('evidence_artifact', 'Evidence document or media object'),
    ('assertion', 'A provenance-linked claim about an entity'),
    ('inventory_position', 'A participant''s commercial control of a vehicle')
ON CONFLICT (entity_type_code) DO NOTHING;

CREATE TABLE core.entity (
    entity_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_type_code TEXT NOT NULL REFERENCES core.entity_type(entity_type_code),
    lifecycle_status TEXT NOT NULL DEFAULT 'active'
        CHECK (lifecycle_status IN ('active', 'retired', 'merged', 'disputed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (entity_id, entity_type_code)
);

CREATE FUNCTION core.require_entity_type() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    actual_type TEXT;
BEGIN
    SELECT entity_type_code INTO actual_type
    FROM core.entity
    WHERE entity_id = NEW.entity_id;

    IF actual_type IS DISTINCT FROM TG_ARGV[0] THEN
        RAISE EXCEPTION 'Entity % must have type %, found %',
            NEW.entity_id, TG_ARGV[0], actual_type
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE FUNCTION core.is_valid_tstzrange(value TSTZRANGE) RETURNS BOOLEAN
LANGUAGE SQL IMMUTABLE PARALLEL SAFE AS $$
    SELECT value IS NOT NULL
       AND NOT isempty(value)
       AND NOT lower_inf(value)
       AND lower_inc(value)
       AND NOT upper_inc(value);
$$;

CREATE TABLE core.jurisdiction (
    jurisdiction_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    country_code CHAR(2) NOT NULL CHECK (country_code ~ '^[A-Z]{2}$'),
    subdivision_code TEXT,
    name TEXT NOT NULL,
    jurisdiction_type TEXT NOT NULL DEFAULT 'country'
        CHECK (jurisdiction_type IN ('country', 'subdivision', 'municipality', 'other')),
    UNIQUE NULLS NOT DISTINCT (country_code, subdivision_code)
);

CREATE TABLE core.currency (
    currency_code CHAR(3) PRIMARY KEY CHECK (currency_code ~ '^[A-Z]{3}$'),
    display_name TEXT NOT NULL,
    minor_unit_exponent SMALLINT NOT NULL CHECK (minor_unit_exponent BETWEEN 0 AND 4),
    active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE core.measurement_unit (
    unit_code TEXT PRIMARY KEY,
    dimension_code TEXT NOT NULL,
    symbol TEXT NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE
);

INSERT INTO core.measurement_unit (unit_code, dimension_code, symbol) VALUES
    ('km', 'distance', 'km'),
    ('mi', 'distance', 'mi'),
    ('cc', 'volume', 'cm³'),
    ('L', 'volume', 'L'),
    ('kW', 'power', 'kW'),
    ('hp', 'power', 'hp'),
    ('Nm', 'torque', 'N·m'),
    ('kg', 'mass', 'kg'),
    ('kWh', 'energy', 'kWh'),
    ('mm', 'length', 'mm')
ON CONFLICT (unit_code) DO NOTHING;

CREATE TABLE events.domain_event (
    event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_type TEXT NOT NULL,
    aggregate_type TEXT NOT NULL,
    aggregate_id UUID NOT NULL REFERENCES core.entity(entity_id),
    actor_entity_id UUID REFERENCES core.entity(entity_id),
    correlation_id UUID NOT NULL DEFAULT gen_random_uuid(),
    payload JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(payload) = 'object'),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX domain_event_aggregate_time_idx
    ON events.domain_event (aggregate_type, aggregate_id, occurred_at DESC);
CREATE INDEX domain_event_type_time_idx
    ON events.domain_event (event_type, occurred_at DESC);
