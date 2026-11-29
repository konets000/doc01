-- DOC01 migration 0008: small, explicitly seeded reference data for the first operating markets.
-- The schema remains jurisdiction- and currency-neutral; these are rows, not special cases.
INSERT INTO core.jurisdiction
    (country_code, subdivision_code, name, jurisdiction_type)
VALUES
    ('CL', NULL, 'Chile', 'country'),
    ('JP', NULL, 'Japan', 'country'),
    ('US', NULL, 'United States', 'country'),
    ('GB', NULL, 'United Kingdom', 'country')
ON CONFLICT DO NOTHING;

INSERT INTO core.currency
    (currency_code, display_name, minor_unit_exponent)
VALUES
    ('CLP', 'Chilean peso', 0),
    ('JPY', 'Japanese yen', 0),
    ('USD', 'United States dollar', 2),
    ('EUR', 'Euro', 2),
    ('GBP', 'Pound sterling', 2)
ON CONFLICT (currency_code) DO NOTHING;
