# ADR-0007: Canonical-vehicle exclusivity for selling mandates

- **Status:** Accepted; activation and identity-merge enforcement implemented in migrations 0019–0020; shared/exclusive identity-mapping gate implemented in migration 0021
- **Date:** 2026-11-29
- **Scope:** Overlapping active selling mandates and their effect on inventory eligibility

## Context

`ownership.selling_authorization` already records an `exclusive` flag and a half-open, time-bounded `valid_during` range. The current activation route rejects an overlapping active authorization when either the existing or incoming mandate is exclusive.

The current check has two material weaknesses:
1. Concurrent activation of two different mandate rows can race: each transaction can observe the other as pending and both can activate.
2. The check compares raw `vehicle_id` values. After a reviewed vehicle merge, one authorization may reference a historical alias while another references the canonical vehicle. Those rows refer to the same physical vehicle but can evade a raw-ID equality test.

Exclusivity is a property of the legal/commercial mandate over a physical vehicle, not a property of an inventory-position row or a public listing.

## Decision

### 1. Define the exclusivity rule

For one canonical physical vehicle:

- Multiple active non-exclusive mandates may overlap.
- If either an existing mandate or a proposed activation is exclusive, no other active mandate may overlap its validity interval.
- The overlap test uses half-open time ranges and only active mandates. Pending/rejected/revoked/expired mandates do not reserve exclusivity.
- Exclusivity applies across different principals and authorized parties. Duplicating a mandate to the same party is not an exception.
- A mandate with `exclusive=false` may coexist with another non-exclusive mandate, subject to ordinary permission and authority rules.

Formally, two different mandates (A) and (B) conflict when:

```text
canonical_vehicle(A) = canonical_vehicle(B)
AND A.valid_during overlaps B.valid_during
AND (A.exclusive OR B.exclusive)
AND A.status = active
AND B.status = active
```

For activation, the prospective mandate is evaluated as active in the same predicate.

### 2. Use canonical physical identity

The conflict key is `identity.resolve_canonical_vehicle_id(vehicle_id)`, not the submitted vehicle ID and not a VIN string.

This ensures that an authorization referencing a historical redirected ID conflicts with one referencing the canonical vehicle. Vehicle-specific legal facts remain attached to their historical subjects; only the conflict comparison resolves the canonical identity.

### 3. Serialize competing activations

Acquire a transaction-scoped PostgreSQL advisory lock derived from the canonical vehicle ID before checking for overlapping active mandates.

The application activation command obtains the lock before its friendly conflict query. A database trigger obtains the same lock whenever a row is inserted or moved into active status, or when active exclusivity terms are changed through a permitted pre-consent path.

Under READ COMMITTED, the conflict query runs after the lock acquisition and sees a committed competing activation. Two concurrent requests for the same canonical vehicle therefore serialize: one may activate; the next rechecks and is rejected.

The advisory lock is scoped to the transaction and released automatically on commit/rollback. It is not a substitute for the conflict predicate; both are required.

### 4. Enforce the rule at the database boundary

A database trigger must:
- resolve the canonical vehicle ID;
- acquire the canonical-vehicle advisory lock;
- test for a conflicting active mandate with overlapping validity;
- reject the write with a check-violation SQLSTATE when a conflict exists.

The existing consent/term-immutability triggers remain authoritative. A mandate cannot change principal, authorized party, permissions, exclusivity or validity after principal response. A new mandate is required for changed terms.

The application route should retain an early, user-friendly conflict response, use the same lock key and translate a database conflict into HTTP 409. Direct SQL or a future integration must not bypass exclusivity.

### 5. Revocation and elapsed validity

Revocation, rejection and explicit expiration release the mandate's active exclusivity because its status is no longer active. Natural validity expiry releases the time-range conflict automatically; no background job is required for correctness.

Inventory eligibility must still check the mandate's current status and validity synchronously. A reconciliation worker may update projections and surface stale operational positions, but it must not be the only guard against an expired mandate.

### 6. Inventory is a consequence, not the exclusivity authority

Inventory positions and offers must use current mandate eligibility. They do not independently redefine legal exclusivity.

A suspended or temporarily unavailable position does not release an active exclusive mandate. Closing or deleting an inventory position also does not revoke a separate legal mandate. Only mandate state and validity determine the exclusivity interval.

A future offer/listing and reservation command must call the same current-authority eligibility policy before publication or commitment.

### 7. Identity merges must preserve the invariant

A reviewed identity merge changes the canonical key of every mandate attached to the redirected vehicle. It must not create a conflict that could not have been activated against one canonical vehicle.

Mandate activation and identity merge use a transaction-scoped identity-mapping gate in addition to the per-canonical-vehicle conflict locks:

- Activation acquires the shared side of the gate before resolving the canonical vehicle ID. The API and database trigger then acquire the per-canonical-vehicle advisory lock and evaluate the exclusivity predicate.
- A vehicle merge acquires the exclusive side before resolving either identity or taking vehicle-row locks. A database redirect trigger also takes this exclusive gate before resolving canonical groups and checking mandate conflicts.
- The merge trigger locks both participating canonical vehicle IDs in stable order, compares active mandates on both sides using canonical identity resolution and half-open validity ranges, and rejects the redirect if any overlapping pair includes an exclusive mandate.
- A waiting transaction cannot continue using a canonical ID resolved before another transaction changes the redirect graph.

The identity-merge API translates a database conflict into HTTP 409. The redirect, identity decision and resolution-case changes share one transaction, so a rejected merge leaves all three unchanged. The platform must not automatically revoke, rewrite or select a legally superior mandate. The relevant parties and reviewer must resolve the authority conflict before the merge can proceed.

## Consequences

Positive:
- Concurrent activation cannot create overlapping exclusive mandates for the same physical vehicle.
- Historical aliases cannot evade exclusivity after vehicle identity merge.
- Non-exclusive mandates remain possible.
- Exclusivity is enforced regardless of API path.
- Inventory, offer and listing domains consume one consistent mandate rule.

Costs and remaining work:
- The trigger and activation route must use the same canonical-key derivation and lock strategy.
- Existing historical conflicts, if any, require a one-time review before enabling enforcement on a populated production database.
- Existing historical overlapping active mandates, if any, require a one-time review before enabling the constraint.
- There is no automatic choice of which competing mandate is legitimate. Conflicts require platform review; the system must not silently revoke or rewrite either party's mandate.

## Required tests

- Two overlapping active non-exclusive mandates may coexist.
- An exclusive mandate conflicts with an overlapping non-exclusive mandate in either activation order.
- Two overlapping exclusive mandates cannot both activate.
- Adjacent half-open periods do not conflict.
- Non-overlapping periods do not conflict.
- Revoked/rejected/expired mandates do not block a later valid mandate.
- An expired validity interval does not block a later non-overlapping mandate.
- A historical vehicle alias and its canonical ID resolve to one conflict key.
- A merge is rejected if it would combine overlapping active mandates where either is exclusive.
- A merge may proceed when all overlapping mandates on the two identities are non-exclusive.
- After a merge, activating an exclusive mandate through a historical vehicle alias still conflicts with an active non-exclusive mandate on the canonical vehicle.
- Concurrent activations for the same canonical vehicle serialize and exactly one conflicting activation commits.
- Direct database activation cannot bypass the rule.
- Accepted principal-consented terms remain immutable.
