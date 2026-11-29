# DOC01 current main-branch implementation audit — 2026-11-29

**Baseline commit:** `fabce7defe0a9c03449b28c0476fbfc3282e8f97`  
**Baseline branch:** `main`  
**Latest main CI:** [Run #92 — passed](https://github.com/konets000/doc01/actions/runs/46324048149)  
**Architecture:** Python 3.12+, FastAPI modular monolith, PostgreSQL 16, ordered SQL migrations  
**Audit type:** static repository and merged-PR review, cross-checked against the latest CI result

## Executive finding

DOC01 has moved beyond the original foundation described in the earlier audit. Fifteen substantive implementation/design slices have since merged: participant and organization access governance (PR #20), current vehicle-passport access and privacy projections (PR #21), quarantine-first evidence ingestion (PR #22), deterministic vehicle identity resolution (PR #23), catalog write authorization (PR #25), canonical catalog read APIs (PR #26), catalog ingestion/reconciliation architecture (PR #27), inventory lifecycle and mandate revocation (PR #29), the attributable inventory-cost ledger (PR #31), canonical mandate-exclusivity policy (ADR-0007 in PR #32), and database-enforced canonical mandate activation exclusivity (PR #34), plus merge-time mandate integrity and historical-alias regression coverage (PR #36), and shared/exclusive identity-mapping serialization against activation/merge races (PR #39), plus isolated PostgreSQL migration-upgrade validation (PR #42), and one-non-closed-inventory-position-per-mandate enforcement with expanded upgrade coverage (PR #45).

The current main branch contains 22 ordered migrations and a working API foundation. Canonical catalog mutations require the database-backed catalog-admin role; query endpoints cover the core catalog hierarchy. Inventory supports audited position/availability transitions, mandate revocation with same-transaction suspension, live commercial-eligibility checks, seller-scoped cost history and append-only corrections. Exclusive mandate activation now resolves canonical vehicle identity, serializes competing activations with a transaction-scoped advisory lock, and enforces the conflict rule in PostgreSQL (migration 0019 / PR #34). Reviewed identity merges use the same canonical-ID lock boundary and are rejected when merging the identity groups would create an overlapping exclusive-mandate conflict (migration 0020 / PR #36). Migration 0021 adds a shared/exclusive identity-mapping gate: activation holds a shared lock before canonical resolution, and merges hold the exclusive lock before changing the redirect graph, preventing either operation from proceeding with a stale canonical mapping (PR #39). PR #39 CI run #79 and post-merge main CI run #80 passed lint, all 21 migrations and PostgreSQL integration tests. PR #42 CI run #84 and post-merge main CI run #85 verified the first upgrade path. PR #45 extends that test from migration 0020 through 0022 and adds inventory-position cardinality coverage; PR #45 CI run #91 and post-merge main CI run #92 passed all checks.

**DOC01 is still not a usable marketplace.** There is no end-user frontend, commercial offer/listing workflow, public buyer discovery, messaging, negotiation, reservation, payment, handover or completed transaction workflow. Several remaining foundation capabilities are still partial. The next phase should complete catalog governance and inventory lifecycle while establishing release discipline—not rebuild work already merged.

This audit supersedes the earlier [pre-hardening foundation audit](2026-11-foundation-audit.md) as the current implementation baseline. The earlier document is retained as a historical record of the state before PRs #20–23.

## Scope and evidence

Reviewed the current main-branch README, system architecture, roadmap, completion plan, backlog, CI workflow, Python project configuration, application modules, route modules, passport policy, catalog, inventory and authority routes, migration tree, test tree, ADR-0006, ADR-0007 and merged PR descriptions for #20–45.

The audit checked main workflow run #92: Ruff lint completed successfully, all 22 migrations applied, and the PostgreSQL integration test step passed. PR #45's pull-request CI (#91) passed the same checks before merge.

This is not a fresh local execution of the project, penetration test, production deployment test, independent code review, legal review or performance test. A green CI run verifies only the checks currently configured in that workflow.

## Current implementation inventory

| Domain | Current state | Remaining boundary |
|---|---|---|
| Runtime and database | Implemented development foundation: FastAPI, Psycopg pool, PostgreSQL, 22 ordered migrations, Docker Compose, configuration and CI | Production deployment, recovery and broader release checks remain |
| Core registry | Initial entity registry, jurisdictions, currencies, units and append-only domain-event records | Event delivery/outbox semantics are not implemented |
| Automotive catalog | Relational hierarchy, typed attributes, catalog-admin-only canonical creation, and read APIs for brands, aliases, generations, market specifications, powertrains and attributes (PRs #25–26) | Provider registration, licensed data ingestion, staging, field-level provenance, reconciliation and controlled publication remain |
| Vehicle identity | Identifier intake, normalization, explainable candidates, conservative automatic matching, review decisions, evidence-backed identifier verification and canonical redirects | Manufacturer/registry adapters, jurisdiction rules, empirical calibration, dual review and integration across future commercial domains remain |
| Participants and organizations | Person/organization participants, membership invitations and acceptance, time-bounded scoped grants, revocation and principal mandate consent | Production bootstrap/recovery, organization representative rules, invitation delivery and complete operational identity lifecycle remain |
| Passport privacy | Central access policy, active relationship checks, scoped contributor grants, allowlisted projections and access audit events | No anonymous public passport; professional resource scopes and publication-safe projections remain |
| Evidence and provenance | Assertion-bound PDF/image upload, signature-based type checks, quarantine, SHA-256, immutable artifact versions, fail-closed ClamAV scanning, restricted retrieval and clean-evidence-required verification | Local filesystem only; no production object-store adapter, third-party grants, full provider ingestion or retention/legal-hold workflows |
| Ownership and authority | Ownership/registration/custody and selling-authorization structures; mandate activation requires matching principal consent and verified evidence; principal/authorized party can revoke an active mandate | Broader jurisdictional/legal processes, organization representation and production revocation operations remain |
| Inventory | Position/availability lifecycle and immutable history; mandate revocation with same-transaction suspension and live eligibility (PR #29); seller-scoped append-only cost ledger (PR #31); canonical-vehicle mandate exclusivity across activation/merge (migrations 0019–0021 / PRs #34, #36 and #39); partial unique index allowing one non-closed inventory position per authorization (migration 0022 / PR #45) | Transaction-owned reserved/sold transitions; scheduled reconciliation and broader concurrency/upgrade tests remain |
| Commercial supply | Not implemented | Offers, immutable offer versions, listings and channel publication are absent |
| Buyer demand and discovery | Not implemented | Buyer intent, search, eligibility, ranking, comparison and saved searches are absent |
| Communication and negotiation | Not implemented | Inquiries, conversations, messages, proposals and counterproposals are absent |
| Transactions | Not implemented | Reservations, agreements, due diligence, payments, handover, transfer and disputes are absent |
| Client application | Not present in the repository | Seller, buyer and administration experiences are absent |
| Market and technical intelligence | Not implemented as operational domains | Valuation, fraud intelligence, technical knowledge network and advanced forecasting remain later releases |

## Merged foundation work — verified scope

### PR #20 — participant access governance

Implemented database-backed platform roles, organization membership invitations and acceptance, scoped time-valid role grants, membership revocation and immutable principal consent for selling mandates. Arbitrary JWT role strings are not accepted as sufficient platform authority.

Known residuals include controlled production bootstrap/recovery for platform roles, organization representation/consent rules and notification delivery for invitations.

### PR #21 — passport access and privacy

Implemented centralized current-relationship access checks, explicit access levels, contributor grants and revocation, restricted passport projections, masking/redaction of sensitive values and audit events for successful passport reads.

There is deliberately no anonymous public passport endpoint. Public vehicle presentation must be a separate disclosure projection tied to an authorized listing.

### PR #22 — evidence ingestion and verification

Implemented assertion-bound PDF/JPEG/PNG/WebP upload, content-signature validation, a 25 MiB default request limit, private quarantine storage, SHA-256 integrity metadata, immutable artifact versions, fail-closed ClamAV scanning and restricted downloads. Verified assertions require an available clean artifact version in the verification evidence snapshot.

The current adapter is local filesystem storage, not a distributed production object store. Third-party resource grants, source-provider ingestion, retention/legal-hold/deletion workflows and production scanner operations remain.

### PR #23 — vehicle identity resolution

Implemented identifier-based intake, versioned normalization, deterministic explainable candidate ranking, conservative automatic matching, reviewer decisions, conflict handling, evidence-backed identifier verification and one-hop canonical redirects that preserve historical IDs and records.

The scores are explicitly ranking heuristics, not calibrated probabilities. There are no manufacturer/registry lookup integrations, full country-specific plate rules or dual-review requirement for high-risk merges yet. Canonical-ID resolution must be adopted by each future domain that accepts vehicle references.

### PR #25 — catalog write authorization

All five canonical catalog creation routes now require the database-backed `platform:catalog_admin` role. Ordinary authenticated sellers are denied; catalog read routes remain available. The change reuses the existing role-grant model and adds a regression test. It does not yet govern provider imports or catalog publication.

### PR #26 — canonical catalog read APIs

Added read routes for brands/current manufacturer relationships, vehicle-concept aliases, generations, market specifications, specification powertrains, catalog attribute definitions and specification attribute values. Optional market/language filters are typed, results are bounded, and the integration suite covers filtered and unfiltered catalog hierarchy reads. No schema migration was needed.

### PR #27 — catalog ingestion architecture

[ADR-0006](../architecture/decisions/ADR-0006-catalog-ingestion-and-reconciliation.md) defines provider ingestion as a staged, immutable and source-attributed workflow. It separates provider observations, versioned mappings, field proposals, steward decisions and canonical catalog facts. It also requires source licensing review and keeps catalog facts separate from claims about physical vehicles. It is an accepted design contract, not an implemented import subsystem.

### PR #29 — inventory lifecycle and mandate revocation

Migration 0017 adds append-only position-status and availability-transition histories. Operators can transition positions among open, suspended, disputed and closed, and availability among available, temporarily unavailable and withdrawn. Reserved and sold remain outside the operator endpoint for future transaction-owned transitions. Position state propagates to availability; closing withdraws availability. A principal, authorized party or platform verifier can revoke an active selling mandate, and the database suspends associated open positions in the same transaction. Reopening or restoring availability requires a current active advertise mandate. Inventory reads calculate advertising eligibility using the live mandate status, validity interval, permission, position state and current availability. Thus elapsed mandate validity blocks eligibility without waiting for a worker; it does not by itself rewrite the stored position status. The change is covered by PostgreSQL integration tests and migration 0017.

Remaining WP-06 work includes stale-state reconciliation and the transaction-owned reservation/sold lifecycle.

### PR #31 — attributable inventory cost ledger

Migration 0018 adds creator attribution, correction lineage, a unique-successor constraint and database triggers that reject updates/deletions. Seller-scoped endpoints create cost records and read the complete position history; corrections append a replacement record with a reason rather than rewriting the original. The database verifies that attached evidence resolves to the same canonical vehicle as the inventory position. Creation and correction emit domain events. Integration tests cover seller/outsider access, creation, correction lineage, duplicate-correction rejection, creator attribution and direct database mutation attempts. The PR #31 validation was performed at the time of that change; the current main baseline is separately verified by run #92 across all 22 migrations and the PostgreSQL integration suite.

The cost ledger is an inventory accounting record, not a payment or settlement system. Payment processing remains in WP-13; cost entries can record a reported payment status but do not prove funds moved.

### PR #32 — canonical vehicle mandate exclusivity decision (ADR-0007)

ADR-0007 formalizes the existing exclusivity semantics: active non-exclusive mandates may overlap; if either of two active mandates is exclusive, overlapping validity intervals conflict for the same canonical physical vehicle. It identifies two gaps in the current activation implementation: comparison uses raw vehicle IDs, and competing activations can race because no canonical-vehicle lock serializes them. The accepted implementation uses a shared transaction-scoped identity-mapping gate plus per-canonical-vehicle advisory locks. Activation takes the shared gate before resolving canonical identity; identity merges take the exclusive gate before resolving or changing the redirect graph. PR #36 adds merge-time conflict validation and PR #39 closes the stale-canonical-ID race between activation and merge.

### PR #32 / ADR-0007 — canonical mandate exclusivity policy

Defined the rule that overlapping active non-exclusive mandates may coexist, but any overlapping pair conflicts when either mandate is exclusive. Conflict identity is the canonical physical vehicle, not the submitted vehicle ID or VIN string. Activation must serialize by canonical vehicle and enforce the same rule at the database boundary.

### PR #34 — database-enforced canonical mandate exclusivity

Migration 0019 adds a PostgreSQL trigger for active mandate inserts/updates. It resolves the canonical vehicle ID, takes a transaction-scoped advisory lock keyed by that ID, and rejects overlapping active mandates when either is exclusive. The activation route obtains the same lock before a user-friendly conflict query and translates database conflicts to HTTP 409. The PostgreSQL integration test creates two overlapping, principal-consented exclusive mandates and activates them concurrently through independent connections; exactly one activation commits. PR #34's original CI and post-merge main checks passed; the current combined implementation is verified by PR #39 CI run #79 and main CI run #80 across all 21 migrations and PostgreSQL integration tests.

Remaining WP-06 work includes stale-state reconciliation and the transaction-owned reservation/sold lifecycle.


### PR #36 — identity-merge mandate integrity

Migration 0020 adds a database guard to canonical vehicle redirects. Before the redirect is inserted, the guard resolves both pre-merge identity groups, obtains their canonical advisory locks in stable order, and rejects the merge if combining them would create an overlapping active mandate conflict where either mandate is exclusive. The identity-merge API translates the check violation into HTTP 409, leaving the decision, redirect and resolution case unchanged. Regression coverage verifies rejection while the exclusive mandate remains active, success after principal revocation, coexistence of non-exclusive mandates, and rejection of a previously consented exclusive mandate submitted against a historical vehicle ID after that ID becomes an alias.

### PR #42 — previous-schema migration upgrade validation

The migration runner now accepts an exact optional target migration filename while retaining the default apply-all behavior. A dedicated integration test creates an isolated PostgreSQL database, applies the schema through migration 0020, then invokes the normal runner to apply only migration 0021. It verifies the new shared/exclusive gate function definitions, confirms a second runner pass is a no-op, changes an already-applied migration checksum and asserts the runner rejects the mutation, and validates that unknown targets fail before connecting. PR #42 CI run #84 and main CI run #85 passed. PR #45 extends the tested upgrade path from schema 0020 through migrations 0021 and 0022, including verification of the new inventory-cardinality index. The suite still does not cover multiple earlier baselines or populated production-like data sets.

### PR #45 — one non-closed inventory position per selling authorization

Migration 0022 first takes a SHARE lock on inventory.inventory_position, preventing concurrent writes between the preflight check and index creation. It fails explicitly if existing data contains more than one open, suspended or disputed position under one authorization, then creates a partial unique index over authorization_id for those non-closed states. Closing is terminal and releases the slot; suspension and dispute retain it. The inventory-create route maps violations of this specific index to HTTP 409, while unrelated unique violations are not swallowed. Integration tests verify duplicate rejection, replacement after closure, and slot retention while suspended or disputed. PR #45 also extends the isolated previous-schema upgrade test to apply migrations 0021 and 0022 from schema 0020. PR #45 CI run #91 and post-merge main CI run #92 passed lint, all 22 migrations and PostgreSQL integration tests.

### PR #39 — serialize canonical identity changes against mandate activation

Migration 0021 adds a transaction-scoped identity-mapping gate in addition to per-canonical-vehicle conflict locks. Mandate activation takes the shared side before reading the authorization and resolving its canonical vehicle ID. Identity merges take the exclusive side before resolving either identity or locking vehicle rows; the PostgreSQL redirect trigger independently enforces the exclusive gate. This prevents a transaction from resolving an alias to one canonical ID, waiting while a merge changes the redirect graph, then proceeding with a stale conflict key. The concurrency integration test races activation through a historical alias against merging that alias, requires exactly one operation to commit, and verifies no conflicting active mandate pair remains. PR #39 CI run #79 and main CI run #80 passed lint, all 21 migrations and PostgreSQL integration tests.

## Engineering and release assessment

The current CI workflow runs on pushes to `main` and `build/**`, and pull requests targeting `main`. It uses Python 3.12 and PostgreSQL 16, installs the project with development dependencies, runs Ruff, applies migrations and runs Pytest.

The configured workflow now demonstrates migration-from-empty and one isolated previous-schema upgrade path (0020→0022), plus checksum immutability and idempotency. It does **not yet demonstrate**:
- static type checking, coverage thresholds or browser end-to-end testing;
- dependency, container or secret scanning;
- API compatibility checks or generated-client drift detection;
- production deployment, backup restoration or disaster-recovery tests.

The test suite has grown to cover access, evidence, identity concurrency and migration upgrades, but CI remains one integration-oriented job. Add focused unit, domain integration, authorization, API-contract, security and end-to-end tests as those domains mature.

## Priority gaps and recommended sequence

### Immediate — WP-00 release discipline

1. Expand migration-upgrade tests across additional supported baselines and representative populated data/constraints; preserve the tested empty/0020→0022/checksum/idempotency paths.
2. Establish consistent API error envelopes, pagination, idempotency and request/audit correlation conventions.
3. Add focused tests for domain transitions, expired/revoked access, tenant boundaries and concurrent writes.
4. Add a security/dependency scanning baseline and document what CI does and does not verify.
5. Keep OpenAPI as the source for a typed frontend client; verify generated-client drift in CI.

### Next domain work — WP-05 and WP-06

**WP-05 catalog governance and ingestion**
- Delivered: canonical writes are limited to catalog stewards (PR #25); catalog hierarchy and attribute read APIs are available (PR #26); source-attributed staged-ingestion and reconciliation rules are specified in ADR-0006 (PR #27).
- Remaining: define canonical naming/alias stewardship and publication states; review source licensing; add provider configuration, adapter/mapping versions, import jobs, immutable staged records, idempotent replay, field proposals, reconciliation cases and accepted field provenance.

**WP-06 inventory lifecycle**
- Delivered in PR #29: audited position transitions, availability transitions, append-only transition histories, mandate revocation and same-transaction suspension of affected open positions, current mandate checks on reopen/availability, and live advertising eligibility.
- Delivered in PR #31: seller-scoped cost creation/history, creator attribution, evidence-to-canonical-vehicle scope validation, append-only corrections, one-successor enforcement and domain events.
- Delivered in PR #32 / ADR-0007, PR #34 / migration 0019, PR #36 / migration 0020 and PR #39 / migration 0021: canonical-vehicle mandate exclusivity for activation and identity merges, shared/exclusive mapping-gate serialization and database-trigger enforcement; integration tests cover concurrent activation, conflicting merges, successful merges after revocation, historical-alias activation and activation/merge races.
- Remaining: define duplicate open-position behavior under one mandate; reconcile stale position/availability/authority state; connect reserved/sold transitions to WP-12; expand concurrency/property/upgrade tests.

WP-05 and WP-06 can proceed in parallel once their permission, evidence and identity contracts are respected.

### Before public operation and external side effects — WP-07

Implement transactional outbox semantics, durable worker delivery, retry/dead-letter/replay, consumer idempotency, structured logs, metrics, alerts, production secrets, private networking, persistent encrypted object storage, backup/restore drills and incident/recovery procedures.

### Then build the marketplace

1. **WP-08:** seller organizations, offers, immutable offer versions, listings and channel publication.
2. **WP-09:** responsive seller, buyer and administration web application. Journey prototypes and design-system work can begin while backend contracts stabilize.
3. **WP-10:** buyer intention, hard eligibility constraints, search, ranking, comparison and explanations.
4. **WP-11:** inquiries, conversations, secure messaging and immutable negotiation proposals.
5. **WP-12:** concurrency-safe reservations, agreements and due diligence.
6. **WP-13:** payment-provider integration, settlement reconciliation, handover and jurisdiction-specific transfer.

The first operational milestone should be **Supply & Discovery**: a legitimate seller can onboard and publish a supported offer, and a buyer can discover, compare and inquire about available vehicles. It must not be represented as a completed transaction marketplace.

## Release rules

- Do not redo the initial slices in PR #20–23, #25–26, #29, #31, #34, #36, #39 or #42; finish the documented inventory residuals only when needed by a concrete release gate.
- A schema, endpoint or screen does not complete a workflow.
- No listing or offer may bypass current identity, evidence, authority and inventory eligibility.
- Offers are authoritative commercial propositions; listings are channel representations of immutable offer versions.
- Estimates, seller claims, observations, verified assertions and platform assessments remain distinct.
- Hard buyer constraints are eligibility rules, not soft ranking features.
- External effects require durable idempotency, reconciliation and auditability.
- Country-specific legal and operating requirements remain in jurisdiction-specific modules.
- Do not introduce microservices or new database technologies without measured operational need.
