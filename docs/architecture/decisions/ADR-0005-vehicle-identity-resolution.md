# ADR-0005: Deterministic vehicle identity resolution and controlled merges

- **Status:** Accepted for the initial DOC01 vehicle identity-resolution workflow
- **Date:** 2026-11-29
- **Scope:** Physical vehicle intake, identifier matching, human review, verification and canonical redirects

## Context

DOC01's first intake route created a new physical-vehicle record for every submission. The database already had resolution cases, candidates and decisions, but the API did not use them. This allowed duplicate physical identities to accumulate and made it difficult to reconcile multiple identifiers or contradictory submissions.

A vehicle identity must remain stable while identifiers, ownership, custody, configuration and commercial relationships change over time. An identifier string is evidence about a vehicle, not the vehicle's primary key.

## Decision

### 1. Keep a stable vehicle identity and treat identifiers as scoped assignments

A physical vehicle remains an `identity.vehicle_unit`. A submitted identifier is normalized and resolved within its identifier type, issuing authority and (where applicable) jurisdiction.

Normalization version 1:
- applies Unicode NFKC normalization;
- normalizes issuing-authority labels to trimmed case-folded text;
- removes formatting separators from VIN, chassis, registration-plate and engine-number strings;
- uppercases the normalized identifier value;
- requires a registration plate to specify a jurisdiction;
- validates VIN syntax as 17 ASCII characters from the VIN alphabet, excluding I, O and Q.

This is syntax validation, not a manufacturer VIN decoder, check-digit verifier or registry lookup. Country-specific registration normalization and authority aliases require explicit jurisdiction/provider rules rather than global string guessing.

Submitted identifiers are preserved in `identity.input_identifier` with their original and normalized forms and a normalization version. The source input record and raw payload remain traceable under the existing source-retention policy. Canonical identifier values are stored separately from their time-bounded vehicle assignments.

### 2. Candidate matching is deterministic and explainable

The initial matcher searches only recorded identifier assignments whose valid-time and recorded-time ranges include the current instant. It canonicalizes old vehicle IDs through redirects before grouping candidates.

Every match reason records:
- the submitted input identifier;
- the existing identifier-assignment reference;
- type, issuer and jurisdiction;
- verification state;
- exact-normalized-identifier match method;
- the ranking score used by this matching version.

The initial ranking weights are heuristic ordering values, not calibrated probabilities or statements of statistical confidence:
- VIN: 0.99
- chassis number: 0.97
- provider ID: 0.90
- registration plate: 0.86
- engine number: 0.72
- other: 0.55

Unverified matches are down-weighted; disputed matches are down-weighted further. A small bounded corroboration bonus is applied for independent submitted identifiers. These values are useful for deterministic candidate ordering only. They must not be exposed as a probability that two vehicles are the same.

### 3. Automatic matching is deliberately conservative

A case can automatically match an existing canonical vehicle only when:
- there is exactly one current verified target;
- that target is supported by at least one verified VIN or chassis-number assignment;
- every other current verified identifier match agrees with the same canonical target;
- there is no other candidate target indicated by an exact submitted identifier.

Any unverified, weaker or ambiguous candidate that could affect the decision sends the case to human review. An exact unverified match is not sufficient to merge identities.

If current verified identifiers point to different canonical vehicles, the case becomes a conflict. The service records the target IDs, stores candidates as needing review and does not select a winner automatically.

No-match intake creates a new provisional vehicle identity and records an explicit automatic `created_new` decision. The compatibility `POST /vehicles` endpoint remains available for direct creation; it now records its explicit create-new decision too. New integrations should use `POST /vehicle-intakes` and supply normalized identifiers so duplicate resolution can occur at intake.

### 4. Verified identifiers require evidence-backed review

An identifier assignment can become verified only through the reviewer-only identifier-verification endpoint. The reviewer must reference an assertion that:
- is already verified through the WP-03 evidence workflow;
- has the predicate corresponding to the identifier type;
- belongs to the same canonical physical vehicle;
- contains a string whose normalized value exactly matches the identifier assignment.

For the initial supported types, predicates are:
- `vin` -> `vehicle.vin`
- `chassis_number` -> `vehicle.chassis_number`
- `registration_plate` -> `vehicle.registration_number`
- `engine_number` -> `vehicle.engine_number`

The API and PostgreSQL independently enforce the assertion and vehicle relationship. Direct insertion of an already-verified assignment is prohibited. Existing databases containing verified identifier assignments without matching verified evidence fail migration 0016 and require explicit remediation, rather than having their historical status silently trusted.

After verification, the identifier assignment's identity, vehicle scope, valid/recorded periods and evidence/reviewer provenance are immutable. It may remain verified or move to disputed/superseded through a status transition; it cannot be silently rewritten or returned to unverified. Status history is append-only.

### 5. Serialize matching and verification on the same identifier key

Intake submissions acquire transaction-scoped advisory locks for all normalized identifier keys in stable sorted order. Reviewer verification acquires the same lock for the assignment's normalized key. This prevents a concurrent intake from deciding on a stale view while the assignment transitions into or out of verified status.

The existing verified-identifier exclusion constraint remains a final database guard against overlapping verified assignments of the same canonical identifier value.

### 6. Use explicit reviewer decisions and preserve old identities

A reviewer may:
- match an existing candidate;
- create a new provisional identity when no currently verified identifier still belongs to another vehicle;
- leave a case unresolved;
- mark a conflict;
- reject and close the case.

Every decision is a separate immutable row with its source, actor, rationale and decision metadata. Case lifecycle events are stored in an append-only case-event table. Vehicle-level events remain in the global domain-event stream because its aggregate IDs must refer to core entities.

A merge creates an explicit one-hop `identity.vehicle_redirect` from a redirected vehicle ID to a canonical vehicle ID. It requires a matched-existing decision selecting the canonical identity and both IDs as candidates in the same case. Redirect chains and cycles are prohibited. Multiple historical IDs may point directly to one canonical identity.

The redirected vehicle is marked `merged`; this state cannot be assigned directly at creation or reopened. Historical identifiers, assertions, evidence, ownership and other records are not rewritten. The canonical-ID and alias-ID functions allow the passport and identity read paths to resolve historical IDs to the canonical vehicle without destroying provenance.

### 7. Enforce access on intake-adjacent writes

Authenticated participants may submit new vehicle-intake cases. Adding an identifier or a claim to an already existing vehicle requires a current passport-access relationship. The new identity endpoints require the platform verification role for review decisions, verification of identifiers and merges.

## Consequences

Positive:
- Duplicate intake can resolve to an existing canonical identity when there is a unique, strong, verified match.
- Ambiguous and contradictory signals remain explicit review work rather than silent merges.
- Match results can be explained from stored reasons and versioned normalization.
- Verified identifiers are connected to a reviewed evidence assertion.
- Old vehicle IDs and historical records remain resolvable after a controlled merge.
- Identifier matching and reviewer verification serialize on the same lock key.

Costs and remaining work:
- There is no manufacturer, government registry or commercial provider VIN lookup/decoder yet.
- The score weights are not empirically calibrated, and there is no probabilistic model or measured false-match rate.
- Country-specific registration-plate normalization and provider-authority alias management remain to be implemented.
- The initial canonical-redirect read support covers the identity and passport paths. Every future offer, inventory, listing, transaction and external-provider read/write must resolve canonical IDs as its domain integration is implemented.
- High-risk merges do not yet require dual review or a second-person approval.
- Reconciliation of disagreements between verified ownership, registration and custody is still a separate legal/authority workflow; vehicle identity alone does not settle ownership.
- The legacy direct vehicle-create endpoint remains for compatibility and always means create-new; it does not perform duplicate matching.

## Required tests

- A new intake with no candidates creates one provisional vehicle and an automatic create-new decision.
- A unique current verified VIN or chassis assignment can auto-match, with reason records.
- An unverified or weak match never auto-merges and enters the review queue.
- Conflicting verified identifiers create a conflict and block a direct selected-vehicle decision until reconciled.
- Reviewers can decide a match or create-new only within the verified-identifier constraints.
- A merge creates a one-hop immutable redirect and old vehicle IDs resolve to the same canonical passport.
- Verified identifier insertion or provenance rewriting is rejected by PostgreSQL.
- An identifier cannot be verified using a claim with the wrong type, value or vehicle.
- Unrelated authenticated actors cannot add identifiers or claims to a vehicle they cannot currently access.
- Concurrent intake and identifier verification serialize on the same normalized identifier key.
