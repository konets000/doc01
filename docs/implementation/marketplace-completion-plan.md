# DOC01 marketplace completion plan

**Status:** proposed execution baseline  
**Current baseline:** `main` at `fabce7defe0a9c03449b28c0476fbfc3282e8f97`  
**Architecture baseline:** modular monolith, FastAPI, PostgreSQL  
**Initial operating market:** Chile is a reasonable first deployment candidate; the canonical model remains international.

This plan turns the current foundation into an operational marketplace. It deliberately avoids estimating calendar time before the work is decomposed, staffed and measured.

## Delivery log — 29 November 2026

- **WP-00 migration-upgrade slice merged in PR #42:** `apply_migrations` can stop at an exact prior migration; isolated PostgreSQL integration coverage builds schema 0020, upgrades through 0021 and 0022, verifies lock-gate functions and the inventory cardinality index, checks idempotent reruns and rejects changed historical checksums.

- **WP-01 initial slice merged:** database-backed platform roles, organization memberships, invitations, acceptance, scoped grants and revocation; seller mandates require immutable principal consent.
- **WP-02 initial slice merged:** current relationship-based vehicle-passport policy, privacy projections, revocable contributor grants and access audit events.
- **WP-03 initial slice merged:** assertion-bound PDF/image uploads, SHA-256 and immutable version metadata, private quarantine/local storage, ClamAV scanning, restricted downloads and clean-evidence-required verification.
- **WP-04 initial slice merged in PR #23:** canonical identifier normalization, deterministic/explainable candidate matching, reviewer decisions, evidence-backed identifier verification, immutable verified-assignment provenance and one-hop canonical redirects.
- **WP-05 initial slices merged in PRs #25–27:** catalog writes restricted to stewards, core hierarchy/attribute read APIs added, and ADR-0006 established the staged provider-ingestion/reconciliation contract.
- **WP-06 initial lifecycle slice merged in PR #29:** migration 0017 adds append-only position/availability histories, explicit state-transition APIs, mandate revocation with same-transaction suspension of affected positions, and live advertising-eligibility checks.
- **WP-06 cost ledger merged in PR #31:** migration 0018 adds creator attribution, seller-scoped cost creation/history, append-only correction lineage, canonical-vehicle evidence checks and domain events.
- **WP-05 provider intake ledger implemented in PR #48 (pending merge):** migration 0023 adds provider registration, license/usage approval gates, append-only policy history, idempotent import jobs with adapter/schema/mapping and policy snapshots, immutable source-record ingestion and import history. Final PR CI run [#107](https://github.com/konets000/doc01/actions/runs/46325569350) passed lint, all 23 migrations and PostgreSQL integration tests after the final policy/idempotency hardening. External fetch adapters, payload normalization, staged candidates, field proposals, canonical matching and steward reconciliation remain follow-up work.
- **WP-06 inventory cardinality implemented in PR #45 / migration 0022:** a selling authorization may control one non-closed inventory position; suspended/disputed positions retain the slot, closure releases it, and a partial unique index enforces the invariant.
- **WP-06 exclusivity implemented in PR #34 / migration 0019, following ADR-0007 in PR #32; identity-merge enforcement added in PR #36 / migration 0020; shared/exclusive identity-mapping gate added in PR #39 / migration 0021:** overlapping active non-exclusive mandates may coexist; if either mandate is exclusive, overlapping active mandates on the same canonical vehicle conflict. Activation takes a shared mapping gate before resolving canonical identity; merges take the exclusive gate before changing the redirect graph. Per-canonical-ID locks then serialize conflicts, and the database rejects a merge that would combine conflicting mandate sets. Integration tests cover concurrent activation, blocked merge, non-exclusive merge and activation through a historical alias.

These are initial slices, not declarations that the work packages are complete. WP-01 still needs production bootstrap/recovery and organization representation; WP-02 still needs public projection rules and professional resource scopes; WP-03 still needs a distributed object-store adapter, third-party evidence grants, source-provider ingestion, retention/legal-hold workflows and production scanner operations. WP-04 still needs manufacturer/registry adapters, jurisdiction-specific identifier rules, match-score calibration, dual review for high-risk merges and canonical-ID integration across future commercial domains.


## Current execution state — baseline 29 November 2026

The current main branch includes initial implementation slices from WP-01 through WP-06. The older work-package task descriptions below remain target contracts, but slices already delivered by PRs #20–27, #29, #31, #34, #36, #39, #42 and #45 should not be repeated; finish lifecycle reconciliation and transaction-owned state work. The [current main-branch audit](../audits/2026-11-current-main-audit.md) is the status authority for this baseline.

| Package | Delivered in main | Remaining emphasis |
|---|---|---|
| WP-00 | PR #42: CI tests migration-from-empty plus isolated upgrade 0020→0021, checksum immutability and idempotency; PR #45 extends the upgrade path through 0022 | Broader upgrade matrices/populated-data cases, API conventions, focused tests, security checks and release discipline |
| WP-01 | PR #20: memberships, invitations, scoped grants, revocation, principal mandate consent | Production bootstrap/recovery, organization representation, notification delivery, residual separation-of-duties coverage |
| WP-02 | PR #21: current relationship-based passport policy, privacy projections, contributor grants and access audit | Public listing disclosure projection, professional resource scopes and expanded policy tests |
| WP-03 | PR #22: quarantine-first assertion-bound upload, integrity, ClamAV scanning and evidence-backed verification | Production object storage, third-party grants, provider ingestion, retention/legal hold and scanner operations |
| WP-04 | PR #23: identifier intake, explainable conservative matching, reviewer decisions, evidence-backed verification and canonical redirects | Provider/jurisdiction rules, empirical calibration, dual review and canonical-ID adoption by future domains |
| WP-05 | PR #25–27: steward-controlled catalog writes/read APIs and ADR-0006; PR #48 (open): provider registry, license/usage gate, idempotent import ledger, immutable source provenance | External adapter fetch, source-specific normalization, staged candidates, field proposals, conservative matching, steward reconciliation and canonical field provenance |
| WP-06 | PR #29: audited position/availability and revocation; PR #31: attributable cost ledger; PR #32/ADR-0007 + PR #34/migration 0019: activation exclusivity; PR #36/migration 0020: merge-time conflict guard; PR #39/migration 0021: serialize activation against identity-map changes; PR #45/migration 0022: one non-closed position per mandate | Lifecycle reconciliation; transaction-owned reserved/sold transitions; expanded concurrency/upgrade tests |
| WP-07 | Append-only event records and local runtime | Transactional outbox, workers, operations, monitoring and recovery |
| WP-08–13 | Not yet implemented | Commercial supply through completed transaction |
| WP-14–16 | Not yet implemented | Market intelligence, technical knowledge and international expansion |

## Recommended immediate execution sequence

1. **WP-00:** broaden the new 0020→0022 upgrade test across supported schema baselines and representative populated data; add API conventions and focused authorization/concurrency tests. Keep this bounded; do not turn it into a tooling project.
2. **WP-05:** complete provider intake through PR #48, then implement external adapter fetch, versioned normalization, staged field proposals and steward reconciliation. Select the first source only after checking coverage, licensing and permitted use. PR #48 is a partial slice, not completion of WP-05.
3. **WP-06:** activation and identity-merge enforcement for ADR-0007 are implemented in migrations 0019–0020; migration 0021 adds a shared/exclusive identity-map gate to serialize activation and merges against each other. Next, implement lifecycle reconciliation and transaction-owned reserved/sold transitions; the one-live-position-per-mandate cardinality rule is now enforced in PR #45. The position/availability state machine, mandate-revocation propagation and append-only inventory cost ledger are already merged; commercial eligibility checks current authority synchronously.
4. **WP-07:** implement durable outbox/worker semantics and production operational controls before public traffic or external side effects.
5. **WP-08:** implement offers, immutable offer versions and listing publication.
6. **WP-09/WP-10:** build the seller/buyer/admin application and discovery. UI prototypes may begin while backend contracts stabilize, but buyer search must use actual publication and eligibility state.

WP-05 and WP-06 can proceed in parallel. WP-00 should improve delivery confidence without blocking their domain design. Residual WP-01–04 work should be pulled forward only when a concrete safety or product dependency requires it.

## 1. Product completion targets

### Release A — operational marketplace

A legitimate seller can establish a vehicle's identity and authority, create and publish a commercial offer, and manage availability. A buyer can discover suitable vehicles, compare them, contact the seller, negotiate, reserve the vehicle and complete a documented transaction through payment, due diligence, handover and jurisdiction-appropriate transfer steps.

The platform records the full history and does not represent unsupported claims as verified facts.

### Release B — full automotive exchange

Add broad international catalog coverage, richer vehicle passports, market valuations and intelligence, the technical knowledge network, deeper provider integrations, cross-border workflows and advanced predictive systems.

Release B extends the same canonical foundations; it must not fork the data model.

## 2. Priority and sequencing

- **P0:** required to safely operate the first marketplace release.
- **P1:** major intelligence, scale and international capabilities after the core exchange is operational.
- **P2:** advanced optimization and predictive capabilities that require reliable data and measurable operational outcomes.

Work may proceed in parallel only after its API and domain contracts are stable. A screen does not count as a domain implementation; a table does not count as an executable workflow.

## 3. Work packages

### WP-00 — Repository and foundation release discipline
**Priority:** P0  
**Depends on:** current foundation

Tasks:
- Keep `main` deployable; use short-lived branches and pull requests.
- Require CI for lint, formatting/type checks as adopted, PostgreSQL migrations, tests and security checks.
- Add migration-from-empty and previous-version upgrade tests. PR #42 implemented the first real upgrade path (0020→0021); PR #45 extends it through 0022. Checksum immutability and idempotent reruns are covered; broaden this coverage across later release baselines.
- Document API versioning, error format, pagination, idempotency and audit metadata conventions.
- Add architecture decision records before changing aggregate boundaries or introducing infrastructure.
- Split the current large integration scenario into domain-focused tests without losing the existing end-to-end smoke test.

Acceptance:
- A clean clone can start the service and apply all migrations using documented commands.
- Every new migration is immutable after application and can upgrade a database from the preceding released schema. The current suite upgrades from schema 0020 through 0022; extend it whenever a new release baseline is established.
- A failed check blocks merge; CI results and test artifacts are visible.
- OpenAPI and client contracts are generated and reviewed from the actual API implementation.

### WP-01 — Participant, organization and authorization model
**Priority:** P0  
**Depends on:** WP-00

Tasks:
- Add organization membership, invitations, acceptance, role grants, scope, effective periods and revocation.
- Define person versus organization actors and acting-on-behalf-of context.
- Define a permission matrix for platform staff, catalog stewards, evidence reviewers, organization owners/admins, inventory operators, agents, buyers and support staff.
- Decide which claims are supplied by the trusted identity provider and which permissions are resolved by DOC01.
- Avoid treating arbitrary token role strings as the complete authorization policy; bind privileges to trusted issuer configuration and current platform membership/grants.
- Record actor, organization, delegated principal, reason and correlation ID on privileged actions.
- Enforce separation of duties for evidence verification and mandate activation.
- Implement principal invitation/consent and mandate acceptance/revocation flows.

Acceptance:
- Unauthenticated, unrelated, non-member, expired-member and revoked-member actors fail the relevant operations.
- A seller cannot create authority over another participant's vehicle without a verifiable principal mandate.
- A reviewer cannot approve their own high-risk evidence or mandate.
- All relevant access-control tests cover positive and negative cases, including time boundaries.

### WP-02 — Passport authorization and privacy boundaries
**Priority:** P0  
**Depends on:** WP-01

Tasks:
- Centralize resource authorization in a policy service/dependency rather than duplicating ad hoc existence checks.
- Re-evaluate passport access on every request using current relationship status, valid time, revocation, role scope and organization membership.
- Define public, authenticated, participant-only, restricted and sensitive passport projections.
- Classify identifiers, ownership details, personal data, source payloads and evidence attachments.
- Redact or omit fields by policy; do not expose full source payloads through general passport responses.
- Add access audit events for sensitive evidence/document access.

Acceptance:
- Historical, expired, revoked, suspended and closed relationships never grant current access.
- A public viewer cannot retrieve restricted evidence or personal ownership information.
- Tests cover each role, relationship, confidentiality level and expiry/revocation path.

### WP-03 — Evidence artifact and source ingestion
**Priority:** P0  
**Depends on:** WP-01, WP-02

Tasks:
- Choose an object-storage interface and implement local/test and production-compatible adapters.
- Use quarantine-first uploads with size limits, allowed media types, content sniffing, malware scanning and safe filename handling.
- Implement upload initiation, completion, checksum verification, immutable artifact versions and short-lived access URLs.
- Link artifacts and artifact versions to assertions with typed relationships (supports, contradicts, contextualizes, derived from).
- Implement source records for participant statements, registries, manufacturers, inspection providers and dealer feeds.
- Add versioned verification procedures; record method, scope, reviewer, evidence set, outcome, effective period and expiry.
- Make claim submission, observation, verification and platform assessment distinct operations.
- Add retention, deletion/legal hold and access policies for sensitive evidence.

Acceptance:
- Artifact bytes and metadata are integrity-checked and immutable after acceptance.
- Restricted files are only accessible to authorized actors and access is auditable.
- A verification can be reconstructed from the artifact versions, source records, procedure version, reviewer, scope, date and outcome.
- An assertion cannot become verified through a notes-only action without satisfying its verification contract.

### WP-04 — Vehicle identity resolution and lifecycle
**Priority:** P0  
**Depends on:** WP-01, WP-03

Tasks:
- Define canonical identifier normalization and validation by type, authority and jurisdiction.
- Build deterministic candidate generation using exact verified identifiers and other strong signals.
- Add explainable match reasons, confidence/calibration and conflict flags.
- Provide a review queue for ambiguous or contradictory cases.
- Implement explicit decisions: match existing, create new, unresolved, conflict, reject.
- Implement safe canonical merge/redirect semantics, preserving all references and historical identity decisions.
- Define identifier reassignment, reuse and time-bound uniqueness rules.
- Add intake adapters for manual submissions and provider feeds.
- Preserve raw intake payloads and source traceability under retention policy.

Acceptance:
- Duplicate vehicle intake can match an existing canonical vehicle with explainable evidence.
- Ambiguous cases are not silently merged.
- Conflicting verified identifiers are blocked or escalated according to explicit rules.
- Merge/redirect leaves old IDs resolvable and historical records unchanged.
- Negative and concurrency cases are covered by PostgreSQL tests.

### WP-05 — Catalog stewardship and external data ingestion
**Priority:** P0  
**Depends on:** WP-01, WP-03

Tasks:
- Restrict catalog writes to scoped catalog stewards and controlled import services.
- Define canonical manufacturer/brand/model/generation/specification and alias rules.
- Add provider adapter contracts, source record retention, import job state, retries and replay.
- Map external fields to canonical attributes with unit and market normalization.
- Implement duplicate detection and human reconciliation for conflicts.
- Record source, retrieval time, provider version, mapping version and field-level provenance.
- Establish an approved catalog publishing state and correction workflow.
- Add useful read APIs for generations, market specifications, attributes, powertrains and compatibility.

Acceptance:
- Unprivileged sellers cannot create or mutate canonical catalog entities.
- An import can be replayed idempotently.
- Conflicting provider facts remain attributable and reviewable; imports do not silently overwrite canonical assertions.
- Catalog coverage and gaps are measurable by market and provider.

### WP-06 — Inventory and availability lifecycle
**Priority:** P0  
**Depends on:** WP-01, WP-02, WP-04

Tasks:
- Implement suspend, reopen, close, dispute and withdrawal commands with reason and actor.
- Implement availability transitions with explicit effective times.
- Define how expired, revoked or rejected selling authority affects open inventory.
- Propagate invalid authority/availability to offers and listings; block new reservations immediately.
- Add inventory cost create/read/correct workflows with currency and evidence references.
- Add reconciliation for stuck or inconsistent inventory state.
- Prevent overlapping active availability/reservation windows where exclusivity applies.

Acceptance:
- Every state transition has valid and invalid transition tests.
- Revoked/expired authority suspends publication eligibility and blocks new commercial commitments.
- Two concurrent operations cannot produce contradictory availability.
- Historical availability and cost records remain traceable.

### WP-07 — Reliable events, integrations and production operations
**Priority:** P0 before external side effects or public operation  
**Depends on:** WP-00; domain-specific event producers depend on their owning work packages

Tasks:
- Define event envelope: event ID, type/version, aggregate, occurred/recorded time, actor, organization, correlation and causation IDs, payload schema.
- Add transactional outbox records for events requiring delivery; do not rely on an after-the-fact in-memory publish.
- Add worker/consumer registry, delivery attempts, retries, dead-letter/replay and idempotent inbox.
- Define provider rate limits, credential storage, signature verification and webhook replay protection.
- Add structured logs, metrics, traces, alerting and operational dashboards.
- Add managed secrets, TLS, private database networking, non-root containers and production configuration.
- Add backup/restore automation and recovery drills; document RPO/RTO only after a real deployment design.
- Add dependency and container scanning, patch cadence and security incident procedures.

Acceptance:
- Domain state and required outbox record commit atomically.
- Duplicate event delivery does not repeat side effects.
- Failed integrations can be retried/reconciled without losing or duplicating domain state.
- Production-like deployment uses no development credentials and passes a tested restore procedure.

### WP-08 — Seller organizations and commercial supply
**Priority:** P0  
**Depends on:** WP-01, WP-04, WP-05, WP-06

Tasks:
- Implement dealership/organization profiles, branches, team membership and seller settings.
- Create `Offer` as the commercial proposition attached to a vehicle and authorized seller.
- Create immutable `OfferVersion` records for price, currency, terms, warranty, condition, disclosures, validity and seller attribution.
- Define price representation in integer minor units plus ISO currency; never use floating-point currency.
- Create `Listing` as a channel-specific representation of an offer version.
- Implement publication, edit, pause, resume, withdraw, expire, reject and channel-sync states.
- Support listing media associations, ordering, captions, moderation and derived renditions.
- Detect duplicate and conflicting listings across seller accounts and channels.
- Implement seller inventory/offer/listing dashboards and bulk operations.
- Define seller disclosure requirements and enforcement by launch jurisdiction.

Acceptance:
- Only a seller with current authority and available inventory can publish an eligible offer.
- Updating price/terms creates a new offer version; an existing accepted proposal still references its original version.
- Listing publication state is traceable independently from inventory and offer state.
- Duplicate publication and channel failures are visible and recoverable.

### WP-09 — Web application and account experiences
**Priority:** P0  
**Depends on:** stable contracts from WP-01, WP-02, WP-08; implementation can proceed in parallel with backend work

Tasks:
- Create a responsive TypeScript web application with generated/typed API client.
- Implement authentication, account, organization and membership experiences.
- Build seller inventory, vehicle intake, evidence upload, offer editor and listing management.
- Build buyer-facing vehicle pages and public/private passport projections.
- Implement accessible forms, validation, loading/empty/error states and responsive layouts.
- Add basic administration/review queues for catalog, evidence, identity and authorization.
- Establish visual design tokens and a consistent component system rather than isolated screens.

Acceptance:
- A seller can complete the WP-08 flow through the web UI without manually calling APIs.
- Buyer/public views never expose restricted fields.
- Core journeys pass browser end-to-end tests at desktop and mobile breakpoints.
- Frontend errors, loading, retries and stale data are handled explicitly.

### WP-10 — Buyer demand, search and discovery
**Priority:** P0  
**Depends on:** WP-08, WP-09

Tasks:
- Model buyer profiles and explicit purchase intentions with hard constraints, soft preferences, budget, geography, time horizon and consent.
- Implement exact filters and canonical attribute filtering first.
- Use PostgreSQL full-text/trigram or other justified search capability for initial retrieval; adopt a dedicated search engine only when scale and relevance tests warrant it.
- Separate candidate generation, hard-constraint eligibility, ranking and explanation.
- Explain match reasons, compromises, uncertainty and missing listing data.
- Add comparison, saved searches, alerts, feedback and recommendation preferences.
- Add anti-manipulation controls for sponsored/paid ranking, if commercial promotion is introduced.
- Record ranking/model version and features available at recommendation time.

Acceptance:
- Hard buyer constraints are never silently traded away by ranking.
- A result explains why it matches and which information is missing.
- Search is tested for correctness, latency, pagination, filter combinations and stale listing removal.
- Recommendations do not present unsupported claims as verified vehicle facts.

### WP-11 — Inquiries, communication and negotiation
**Priority:** P0  
**Depends on:** WP-08, WP-09, WP-10

Tasks:
- Create inquiry and lead records tied to buyer, seller, vehicle, offer and listing version.
- Implement authorized buyer/seller conversations and message history.
- Add attachments through the evidence pipeline, notification preferences and delivery tracking.
- Add abuse reporting, blocking, rate limits, spam prevention and moderation.
- Implement immutable proposal/counterproposal terms, expiration, acceptance and withdrawal.
- Ensure only participants with active authority can make or accept seller-side commitments.
- Create audit records for all material negotiation outcomes.

Acceptance:
- A buyer can inquire and exchange messages with an authorized seller.
- Proposal versions remain immutable and attributable.
- An expired, withdrawn or superseded proposal cannot be accepted.
- Unauthorized parties cannot view or participate in a conversation.

### WP-12 — Reservations and transaction orchestration
**Priority:** P0  
**Depends on:** WP-06, WP-08, WP-11

Tasks:
- Define transaction aggregate and party roles.
- Implement reservation eligibility, atomic exclusivity, hold expiry, extension and release.
- Use database constraints/locking and idempotency keys to prevent double reservation.
- Create immutable agreements and acceptance/signature records.
- Implement due-diligence cases, required evidence, inspections, conditions and findings.
- Implement cancellation, failure, refund coordination, dispute and compensation paths.
- Keep payment, inspection, handover and legal transfer as distinct state machines.
- Add a transaction timeline and participant-facing status views.

Acceptance:
- Two concurrent buyers cannot reserve the same exclusive inventory.
- Reservation expiry releases availability safely and consistently.
- A transaction can be reconstructed end-to-end, including failed/cancelled steps and corrective actions.
- All commands are idempotent or explicitly reject unsafe retries.

### WP-13 — Payment, handover and local transfer integrations
**Priority:** P0 for the complete transaction journey  
**Depends on:** WP-07, WP-12

Tasks:
- Select an external payment provider for the first market and document the boundary.
- Store provider references and payment intents/attempts; never store raw card data.
- Verify webhook signatures, timestamps and replay protection.
- Reconcile asynchronous settlement, failure, cancellation and refund outcomes.
- Implement handover scheduling, vehicle/document checklist, identity checks and acceptance evidence.
- Implement a jurisdiction-specific transfer case and provider/government integration where legally and technically available.
- Clearly distinguish platform-confirmed status from participant-reported completion.
- Define dispute and support escalation paths.

Acceptance:
- Payment state is based on verified provider events and reconciled records, not browser redirects.
- Duplicate webhooks cannot duplicate financial effects.
- Handover has attributable evidence and party acceptance.
- Legal transfer is marked complete only on the basis of the defined authoritative source or explicitly labeled evidence standard.
- No platform copy promises escrow or legal guarantees unless those services are actually licensed and implemented.

### WP-14 — Trust, fraud and market intelligence
**Priority:** P1  
**Depends on:** WP-03, WP-07, WP-08, WP-10, WP-12

Tasks:
- Add fraud/risk case management, anomalous listing and account signals, duplicate identity patterns and suspicious transaction review.
- Introduce inspection-provider and available public-record integrations under documented licenses and privacy rules.
- Build valuation snapshots with transparent comparable sets, market/jurisdiction, currency and timestamp.
- Separate asking, offered, accepted and realized transaction prices.
- Model price history, liquidity, days-to-sale, price changes and carrying costs.
- Add total-cost-of-ownership estimates with explicit assumptions.
- Preserve prediction-time features and eventual outcomes to prevent hindsight leakage.
- Evaluate models by market, segment, time horizon and calibration; show uncertainty.

Acceptance:
- A user can distinguish source facts, seller claims, platform verification and model estimates.
- Valuations are reproducible from their comparable set and model version.
- No future information leaks into historical model evaluation.
- Risk automation has review, appeal and false-positive handling.

### WP-15 — Technical knowledge network
**Priority:** P1  
**Depends on:** WP-03, WP-05

Tasks:
- Model systems, components, subcomponents, powertrain families and typed compatibility.
- Model symptoms, fault modes, causes, diagnostic methods, repair and maintenance procedures.
- Attach sources and evidence to technical assertions and version procedures.
- Link general technical knowledge to a vehicle only through an applicability assessment.
- Add contribution provenance, review, versioning and corrections.
- Make compatibility market-, generation-, variant- and time-aware where necessary.

Acceptance:
- A technical relationship has a type, applicability scope, source and version.
- General failure knowledge is not automatically asserted as a defect in an individual vehicle.
- Incompatible or unsupported configurations are not returned as confirmed matches.

### WP-16 — International expansion and advanced intelligence
**Priority:** P1/P2  
**Depends on:** stable Release A and WP-14/WP-15

Tasks:
- Add jurisdiction packs for disclosures, registration, transfer, taxes, consumer rights and transaction requirements.
- Add currency conversion as timestamped market data, not as destructive rewriting of original prices.
- Add localized language, units, geography and vehicle terminology.
- Add international catalog and registry providers with license and coverage tracking.
- Implement cross-border logistics and transaction constraints where justified.
- Add advanced buyer/seller analytics, supply-demand forecasts and controlled experiments.
- Maintain data residency, privacy, retention and deletion controls per applicable jurisdiction.

Acceptance:
- A new market can be configured without hard-coded country branches throughout unrelated domains.
- Each local workflow has an owner, source, legal review, tests and operational support.
- Advanced models have measurable benefits, monitoring and rollback controls.

## 4. Recommended first implementation sprint

This section is retained as a record of the original pre-PR #20–23 sprint proposal. It has been superseded by **Current execution state — baseline 29 November 2026** near the beginning of this document. Do not restart WP-01–04 from scratch; execute their residual scope and prioritize WP-00, WP-05 and WP-06.

## 5. Global API and data conventions

All new domain APIs should follow these conventions:

- Explicit versioned API namespace and stable resource IDs.
- Request validation and a consistent machine-readable error envelope.
- Cursor pagination for potentially large collections.
- Server-derived actor identity; never trust a client-supplied actor ID.
- Explicit organization/delegation context for acting on behalf of another participant.
- Idempotency keys on retryable commands with documented conflict semantics.
- UTC timestamps with explicit offsets at API boundaries and well-defined valid-time intervals.
- Integer minor-unit monetary amounts and ISO currency codes.
- Immutable versions for commercial terms and source artifacts.
- State transitions through commands, not arbitrary status patching.
- Audit actor, reason, correlation and causation metadata on consequential actions.
- No route returns raw evidence payloads or sensitive fields without a policy decision.
- Provider-originated facts preserve provider, source key, retrieval time, mapping version and license/retention metadata.

## 6. Definition of done for every work package

A work package is not complete until all applicable items are true:

- Domain ownership and invariants are documented.
- API/schema contracts are reviewed and versioned.
- Database constraints enforce important invariants where possible.
- Valid and invalid state transitions are tested.
- Authorization, privacy and tenant-isolation tests pass.
- PostgreSQL integration tests pass on a clean database.
- Upgrade migrations pass from the prior supported schema.
- Idempotency, concurrency and retry behavior are tested where relevant.
- Observability, support and recovery behavior are documented.
- User-visible workflows pass end-to-end tests.
- No unresolved critical/high-severity security issue remains in the shipped path.

## 7. First-release acceptance scenario

The Release A end-to-end test must execute this scenario using realistic test fixtures:

1. A person creates an account, creates or joins a dealership and receives an explicit scoped membership.
2. The dealership submits a vehicle; the platform creates an intake record and resolves it to the correct canonical vehicle or routes it to human review.
3. The seller uploads evidence; files are quarantined, validated, hashed and stored with access controls.
4. A principal grants an agent a scoped selling mandate; consent and independent review are recorded.
5. An authorized inventory operator opens an inventory position and marks valid availability.
6. An authorized seller creates an offer version and publishes a listing.
7. A buyer searches with hard constraints and sees eligible, explainable results.
8. The buyer compares vehicles, sends an inquiry and exchanges messages with the seller.
9. The parties exchange immutable proposals and accept one set of terms.
10. One buyer reserves the vehicle; concurrent attempts by another buyer are rejected safely.
11. The agreement, due diligence, inspection and payment workflow progresses with verified records and failure handling.
12. The parties complete handover and the applicable transfer case.
13. Inventory, listing and offer state are reconciled to the final outcome.
14. The platform can reconstruct the full event history and show which information was known at every relevant time.
15. An unrelated participant cannot access private messages, restricted evidence or sensitive passport data.

A passing scenario proves that the marketplace's core domains work together. It does not replace load, security, accessibility, legal or operational readiness reviews.
