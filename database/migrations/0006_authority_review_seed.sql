-- DOC01 migration 0006: explicit, reviewable evidence contract for selling authority.
INSERT INTO evidence.predicate
    (predicate_code, display_name, value_type, unit_dimension, unit_required, description)
VALUES
    ('ownership.selling_authority', 'Authority to sell or advertise', 'object', NULL, FALSE,
     'Names the principal, authorized participant, permitted actions and any exclusivity')
ON CONFLICT (predicate_code) DO NOTHING;

INSERT INTO evidence.verification_procedure (procedure_code, display_name, description)
VALUES
    ('manual_evidence_review', 'Manual evidence review',
     'A designated reviewer evaluates the assertion and the underlying evidence within its stated scope.')
ON CONFLICT (procedure_code) DO NOTHING;

INSERT INTO evidence.verification_procedure_version
    (procedure_id, version_number, procedure_definition, effective_at)
SELECT procedure_id, 1,
       '{"method":"human_review","scope":"one_assertion","records_reviewer_and_notes":true}'::jsonb,
       clock_timestamp()
  FROM evidence.verification_procedure
 WHERE procedure_code = 'manual_evidence_review'
ON CONFLICT (procedure_id, version_number) DO NOTHING;
