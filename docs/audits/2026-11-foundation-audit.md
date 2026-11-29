# DOC01 foundation audit — 2026-11-29

> **Historical baseline notice:** This audit describes the repository before PRs #20–23. It is retained for traceability and is superseded for current status by [the current main-branch implementation audit](2026-11-current-main-audit.md). Do not use its finding that identity resolution, evidence ingestion or participant governance are absent as a description of current `main`.


## Executive finding

**DOC01 is a working foundation milestone, not a functioning marketplace.** The default branch contains a real PostgreSQL/FastAPI application, nine ordered migrations, development authentication, catalog and vehicle-intake endpoints, evidence/authority/inventory structures, and PostgreSQL-backed integration tests. The main-branch CI run for commit `8db5dbc5a4a51ca5dc554071f217613ec3389fcc` passed lint, migrations and tests on 2026-11-29.

The repository does not contain a web frontend, commercial offers, listing publication, buyer demand/search, messaging, negotiation, reservations, payments or completed transaction workflows. The existing roadmap correctly defers most of these features, but several foundation capabilities are represented more fully in the schema than in executable application workflows.

This audit is a static repository review plus verification of the recorded GitHub Actions result. It is **not** a penetration test, production deployment test, legal review or independent execution of the test suite.

## Scope reviewed

- `README.md`, `docs/architecture/system.md`, `docs/roadmap.md`, `docs/source-traceability.md`
- `src/autotrade/` and all five registered route modules
- `database/migrations/0001` through `0009`
- `tests/conftest.py`, `tests/test_foundation_api.py`
- `.github/workflows/ci.yml`, `Dockerfile`, `compose.yaml`, `.env.example`, `Makefile`

## What is genuinely implemented

| Area | Existing implementation | Audit judgement |
|---|---|---|
| Runtime foundation | FastAPI app, Psycopg pool, settings, Docker Compose, ordered checksum-verified migrations | Implemented for local development |
| Core registry | Entity types, entity registry, jurisdictions, currencies, units, append-only domain-event table | Implemented initial model |
| Automotive catalog | Manufacturer, brand, concept, generation, market specification, powertrain and extensible attributes in SQL | Schema substantially ahead of API and data coverage |
| Physical identity | Vehicle unit, scoped identifiers, intake records, resolution cases, candidate and decision tables | Intake structures exist; resolution workflow is missing |
| Evidence | Sources, source records, artifact versions, assertions, observations, verification procedures, contradictions | Core schema exists; artifact handling and evidence workflow are incomplete |
| Participants and ownership | Person/organization participant, identity binding, ownership interest, registration, custody, selling authorization | Partial model; essential write and consent workflows are missing |
| Inventory | Positions, availability periods, inventory costs, database guard for active advertise authority | Intake/list operations exist; lifecycle and revocation handling are incomplete |
| API | Reference, catalog, vehicles, authority and inventory routers | Foundation API only |
| Verification | Two pytest test functions exercising one long foundation flow and basic health/auth/reference checks | Useful smoke/integration coverage; not comprehensive |
| Client application | No frontend or end-user application in this repository | Absent |

## Findings — release blockers and material gaps

### F-01 — Vehicle identity resolution is represented, not implemented
**Severity: P0 — foundation blocker**

Vehicle intake creates an `identity.resolution_case`, but the application does not generate candidates, score them, compare scoped identifiers, expose a review queue, record a resolution decision, merge duplicate vehicle identities or preserve redirects from merged identities. The schema contains `identity.candidate` and `identity.decision`; no corresponding routes or application service were found.

Identifier submission normalizes text and records an unverified assignment. It does not yet implement identifier-specific validation or a complete confirmation/dispute/reassignment workflow.

**Required correction:** implement a deterministic resolution pipeline with explainable candidate reasons, conservative thresholds, explicit human review for ambiguity, immutable decisions, safe merge/redirect behavior and tests for conflicting identifiers. Never silently merge physical vehicles based only on a probabilistic score.

**Acceptance gate:** repeated intake for the same physical vehicle can resolve to the existing canonical vehicle with recorded reasons; ambiguous or contradictory input is held for review; a mistaken merge can be corrected without erasing history.

### F-02 — Evidence artifacts have no secure ingestion path
**Severity: P0 — trust and privacy blocker**

The database models artifacts, versions, hashes, confidentiality and storage keys. The API does not implement upload initiation/completion, object-storage access, signed download URLs, media validation, malware scanning, retention or artifact-to-assertion attachment. `evidence.source_record` is also not exposed through an ingestion workflow.

The vehicle-claim endpoint currently creates a participant-statement source and a typed assertion. That is a useful claim record, but it is not equivalent to attaching and validating the underlying document, inspection or registry evidence.

The manual verification endpoint records a verification and changes assertion status, but does not require a linked evidence artifact or a verification procedure whose inputs and reviewer independence are checked.

**Required correction:** implement a quarantine-first object-storage pipeline, immutable artifact versions, content hashes, metadata extraction, MIME/size checks, malware scanning, access-controlled retrieval and explicit evidence links. Separate a submitted claim, an observed fact, a verified assertion and a platform assessment. Require a documented verification basis for statuses that imply independent confirmation.

**Acceptance gate:** restricted evidence cannot be fetched anonymously or by unrelated participants; each verification can be reconstructed from the evidence, procedure version, reviewer, scope, timestamp and outcome.

### F-03 — Authorization and participant governance are incomplete
**Severity: P0 — security and fraud blocker**

The participant model supports person/organization records and external identity bindings, but there is no organization membership, invitation, role-grant or revocation workflow. In the current authentication dependency, the application reads role strings from JWT claims; it does not resolve a participant's current organization membership and effective permissions from a DOC01 policy model.

The selling-authorization request endpoint accepts a `principal_party_id` supplied by the authenticated requester. The code does not establish that the principal initiated or consented to the mandate. The reviewer endpoint also does not enforce segregation of duties between claimant, evidence submitter and reviewer.

**Required correction:** define participant accounts, organization membership, scoped roles, delegated authority, consent/acceptance, revocation and reviewer independence. Establish exactly which claims may come from the trusted identity provider and which permissions must be decided by DOC01. Prevent self-approval for high-risk verification and authorization actions.

**Acceptance gate:** an agent cannot grant themselves authority on behalf of a principal without independently verifiable principal authorization; revoked membership and grants stop working; privileged actions are attributable and tested.

### F-04 — Vehicle-passport access can outlive the relationship that granted it
**Severity: P0 — privacy blocker**

The passport route grants access if the actor created the vehicle, has any ownership-interest row, appears on a selling-authorization row, or has any inventory-position row. The queries do not consistently require that these relationships are current, active, non-revoked and valid at the time of access. The route returns a collection of claims and ownership information, so stale access can expose sensitive vehicle and participant information.

**Required correction:** centralize resource authorization and evaluate active state, valid-time interval, revocation, organization scope and data confidentiality for every request. Define separate public, participant-only, restricted and sensitive passport projections. Avoid treating the existence of a historical relationship as current permission.

**Acceptance gate:** expired, revoked, suspended and closed relationships do not grant access; the response exposes only fields the requesting role is permitted to see; tests cover access before, during and after each relationship interval.

### F-05 — Catalog governance and ingestion are incomplete
**Severity: P0 — data-quality blocker**

The SQL model contains a promising catalog hierarchy and extensible attributes. The API provides a limited set of create/list operations. There are no external catalog import adapters, versioned provider contracts, reconciliation jobs, source-priority rules, entity-deduplication workflow or controlled catalog publication process. Authenticated participants can create manufacturer, brand and model-concept records; the routes do not require a catalog-administrator permission.

**Required correction:** establish catalog stewardship permissions, canonical naming and alias policies, external-provider ingestion, source attribution, field-level reconciliation, duplicate review and versioned import jobs. Keep the global ontology separate from market-specific specifications and from assertions about individual vehicles.

**Acceptance gate:** an authorized catalog steward can import, reconcile, approve and trace provider data without overwriting conflicting source facts or creating uncontrolled duplicates.

### F-06 — Inventory lifecycle is incomplete
**Severity: P0 — commercial-integrity blocker**

The API creates and lists inventory positions. It does not expose complete suspend, reopen, close, dispute or availability-transition commands, nor inventory-cost management. The database trigger checks that an authorization is active when a position is inserted or its controlled fields change. There is no demonstrated workflow that suspends or closes affected inventory when the authorization is revoked or expires.

**Required correction:** implement explicit inventory state transitions and a policy for authority revocation/expiry. Define how an inventory position, offer and listing respond to an unavailable, reserved, sold or withdrawn vehicle. Make all time transitions deterministic and auditable.

**Acceptance gate:** no listing remains purchasable after the underlying authority or availability becomes invalid; concurrent state changes produce one consistent outcome.

### F-07 — Domain events are an audit log, not yet a reliable integration/outbox system
**Severity: P1 — cross-domain reliability gap**

The database has an append-only event table and the application records events for selected commands. There is no event-dispatch worker, consumer registry, delivery state, retry/dead-letter policy, consumer idempotency or end-to-end correlation/idempotency contract. Events are not emitted consistently for every state-changing domain operation.

**Required correction:** define event envelopes, transactional outbox semantics, stable event IDs, aggregate ordering, request correlation, consumer deduplication, retries and operational replay. Keep authoritative domain tables as the source of truth; do not turn every table into event sourcing without a concrete requirement.

**Acceptance gate:** a committed domain change cannot lose its event; consumers can retry safely; duplicate delivery does not duplicate commercial effects.

### F-08 — API and automated tests do not yet enforce the full domain contracts
**Severity: P0 for affected domains; overall quality gap**

The existing integration suite covers a valuable happy-path chain and basic authentication/reference endpoints. It does not yet demonstrate comprehensive transition matrices, reviewer separation, access expiry/revocation, duplicate/ambiguous identity resolution, evidence access controls, concurrency, payment idempotency, integration retries, migration upgrades from prior versions or realistic load behavior.

**Required correction:** add focused unit, PostgreSQL integration, API contract, security, concurrency and end-to-end tests per domain. Every milestone must specify invalid transitions as well as successful ones.

**Acceptance gate:** every domain release gate below is supported by automated tests; migration-from-empty and upgrade tests run in CI.

### F-09 — Commercial marketplace and end-user application are absent
**Severity: P0 — product completeness blocker**

No offer, offer-version, listing, publication-channel, buyer-intent, search, matching, inquiry, conversation, negotiation, reservation, agreement, payment, handover or legal-transfer API was found. No frontend is present. These are explicitly deferred by the existing system architecture and roadmap, not hidden functionality.

**Required correction:** implement the commercial domains in dependency order and build a web application against stable, versioned API contracts. Do not model an advertisement as the vehicle or make a listing the authoritative offer.

**Acceptance gate:** the complete basic buyer/seller journey described in the implementation plan passes as an end-to-end test.

### F-10 — Local development setup must not be mistaken for production operations
**Severity: P0 before public deployment**

The Compose configuration is a local development environment with development-oriented default credentials and exposed service ports. The Docker image runs the application as the default container user. There is no production deployment profile, secrets lifecycle, backup/restore evidence, object storage, search/worker operations, monitoring/alerting, incident procedure or disaster-recovery test in the repository.

**Required correction:** create a separate production deployment design with non-root runtime, managed secrets, private database networking, TLS termination, backups and restore drills, health/readiness monitoring, structured logs, metrics, alerting, migration release procedure and rollback/recovery notes.

**Acceptance gate:** a clean production-like deployment can be provisioned and recovered from a tested backup without using development secrets or exposing the database publicly.

## Required sequence

1. Fix access-control, identity, evidence and authorization semantics before real customer or document data is introduced.
2. Complete catalog governance/ingestion and inventory lifecycle.
3. Establish reliable domain events and production operations.
4. Implement commercial supply: seller organizations, offers, offer versions and listing publication.
5. Implement buyer discovery and the web client.
6. Implement communication and negotiation.
7. Implement reservations and the complete transaction lifecycle, then integrate payment providers and local transfer processes.
8. Add market intelligence, the technical knowledge network and further international integrations.

See `docs/architecture/marketplace-domain-map.md` for ownership boundaries and `docs/implementation/marketplace-completion-plan.md` for dependency-ordered work packages and release gates.
