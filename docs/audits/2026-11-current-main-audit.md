# DOC01 current main-branch implementation audit — 2026-11-29

**Baseline commit:** `21897562fa5901ad5f10d8bb9c49ee81e5ddefd0`  
**Baseline branch:** `main`  
**Latest main CI:** [Run #29 — passed](https://github.com/konets000/doc01/actions/runs/46317648055)  
**Architecture:** Python 3.12+, FastAPI modular monolith, PostgreSQL 16, ordered SQL migrations  
**Audit type:** static repository and merged-PR review, cross-checked against the latest CI result

## Executive finding

DOC01 has moved beyond the original foundation described in the earlier audit. Four substantial foundation changes have since merged: participant and organization access governance (PR #20), current vehicle-passport access and privacy projections (PR #21), quarantine-first evidence ingestion (PR #22), and deterministic vehicle identity resolution (PR #23).

The current main branch contains 16 ordered migrations and a working API foundation. The latest main CI run passed lint, migration application and PostgreSQL integration tests.

**DOC01 is still not a usable marketplace.** There is no end-user frontend, commercial offer/listing workflow, public buyer discovery, messaging, negotiation, reservation, payment, handover or completed transaction workflow. Several remaining foundation capabilities are still partial. The next phase should complete catalog governance and inventory lifecycle while establishing release discipline—not rebuild work already merged.

This audit supersedes the earlier [pre-hardening foundation audit](2026-11-foundation-audit.md) as the current implementation baseline. The earlier document is retained as a historical record of the state before PRs #20–23.

## Scope and evidence

Reviewed the current main-branch README, system architecture, roadmap, completion plan, backlog, CI workflow, Python project configuration, application modules, route modules, passport policy, inventory route, migration tree, test tree and the merged PR descriptions for #20–23.

The audit also checked the latest main workflow run (#29): Ruff lint completed successfully, all migrations applied, and the PostgreSQL integration test step passed.

This is not a fresh local execution of the project, penetration test, production deployment test, independent code review, legal review or performance test. A green CI run verifies only the checks currently configured in that workflow.

## Current implementation inventory

| Domain | Current state | Remaining boundary |
|---|---|---|
| Runtime and database | Implemented development foundation: FastAPI, Psycopg pool, PostgreSQL, ordered migrations, Docker Compose, configuration and CI | Production deployment, recovery and broader release checks remain |
| Core registry | Initial entity registry, jurisdictions, currencies, units and append-only domain-event records | Event delivery/outbox semantics are not implemented |
| Automotive catalog | Relational hierarchy and extensible attributes are present; limited catalog API exists | Stewardship, controlled publication, provider ingestion and reconciliation remain |
| Vehicle identity | Identifier intake, normalization, explainable candidates, conservative automatic matching, review decisions, evidence-backed identifier verification and canonical redirects | Manufacturer/registry adapters, jurisdiction rules, empirical calibration, dual review and integration across future commercial domains remain |
| Participants and organizations | Person/organization participants, membership invitations and acceptance, time-bounded scoped grants, revocation and principal mandate consent | Production bootstrap/recovery, organization representative rules, invitation delivery and complete operational identity lifecycle remain |
| Passport privacy | Central access policy, active relationship checks, scoped contributor grants, allowlisted projections and access audit events | No anonymous public passport; professional resource scopes and publication-safe projections remain |
| Evidence and provenance | Assertion-bound PDF/image upload, signature-based type checks, quarantine, SHA-256, immutable artifact versions, fail-closed ClamAV scanning, restricted retrieval and clean-evidence-required verification | Local filesystem only; no production object-store adapter, third-party grants, full provider ingestion or retention/legal-hold workflows |
| Ownership and authority | Ownership/registration/custody and selling-authorization structures; mandate activation requires matching principal consent and verified evidence | Broader jurisdictional/legal processes, organization representation and operational revocation propagation remain |
| Inventory | Position creation and listing with database guard for active advertise authority | Suspend/reopen/close/dispute lifecycle, cost management, reservation lifecycle and revocation propagation remain |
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

## Engineering and release assessment

The current CI workflow runs on pushes to `main` and `build/**`, and pull requests targeting `main`. It uses Python 3.12 and PostgreSQL 16, installs the project with development dependencies, runs Ruff, applies migrations and runs Pytest.

The configured workflow does **not currently demonstrate**:
- migration upgrade tests from a previously released schema (it applies the migration set to the CI database);
- static type checking, coverage thresholds or browser end-to-end testing;
- dependency, container or secret scanning;
- API compatibility checks or generated-client drift detection;
- production deployment, backup restoration or disaster-recovery tests.

The test suite has grown to cover the newly merged access, evidence and identity paths, but CI remains one integration-oriented job. Add focused unit, domain integration, authorization, concurrency, migration-upgrade and API-contract tests as those domains mature.

## Priority gaps and recommended sequence

### Immediate — WP-00 release discipline

1. Add migration-from-empty and upgrade-from-previous-supported-schema tests.
2. Establish consistent API error envelopes, pagination, idempotency and request/audit correlation conventions.
3. Add focused tests for domain transitions, expired/revoked access, tenant boundaries and concurrent writes.
4. Add a security/dependency scanning baseline and document what CI does and does not verify.
5. Keep OpenAPI as the source for a typed frontend client; verify generated-client drift in CI.

### Next domain work — WP-05 and WP-06

**WP-05 catalog governance and ingestion**
- Restrict canonical catalog writes to catalog stewards and controlled import services.
- Define canonical names, aliases, model/generation/specification semantics and market coverage.
- Add provider adapter contracts, provenance, idempotent imports, conflict reconciliation and publication states.
- Establish source licensing and allowed-use rules before importing third-party datasets.

**WP-06 inventory lifecycle**
- Add suspend, reopen, close, dispute and withdrawal commands with actor and reason.
- Define availability transitions and the effects of expired/revoked selling authority.
- Ensure commercial eligibility and future reservations check current authority/availability synchronously; background reconciliation must not be the only safety control.
- Add temporal, invalid-transition and concurrency tests.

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

- Do not redo PR #20–23; finish their documented residuals only when needed by a concrete release gate.
- A schema, endpoint or screen does not complete a workflow.
- No listing or offer may bypass current identity, evidence, authority and inventory eligibility.
- Offers are authoritative commercial propositions; listings are channel representations of immutable offer versions.
- Estimates, seller claims, observations, verified assertions and platform assessments remain distinct.
- Hard buyer constraints are eligibility rules, not soft ranking features.
- External effects require durable idempotency, reconciliation and auditability.
- Country-specific legal and operating requirements remain in jurisdiction-specific modules.
- Do not introduce microservices or new database technologies without measured operational need.
