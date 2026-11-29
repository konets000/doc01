# DOC01 system architecture

## Product definition

DOC01 is a marketplace and information system that progressively reduces uncertainty around automotive assets and their exchange. Its canonical record is not the advertisement. It is the physical vehicle and the independently sourced information, relationships and commercial operations attached to it.

The system must answer different questions without conflating them:

- What physical object are we discussing?
- What model and configuration might it be?
- What is claimed about it, by whom, and on what evidence?
- Who owns it, possesses it, controls its inventory, or may legally act for its owner?
- What is being offered, to whom, on what terms, and through which channel?
- What happened in negotiations and the transaction, including failed or disputed steps?
- What did the platform know at a particular historical moment?

## Domain ownership

| Domain | Owns authoritative records | Must not claim authority over |
|---|---|---|
| Core | Global entity IDs, jurisdictions, currencies and units | Domain-specific facts |
| Catalog | Manufacturer, brand, model, generation, specification and component ontology | Actual configuration of a physical vehicle |
| Identity | Physical vehicle unit, identifiers, identity cases and decisions | Legal ownership or listing state |
| Evidence | Sources, artifacts, assertions, observations, verifications and contradictions | Business decision that consumes a claim |
| Participants | Person/organization participant and external identity binding | Legal ownership of a vehicle |
| Ownership | Ownership interests, registration, custody and selling authority | Inventory publication or vehicle identity |
| Inventory | Commercial inventory positions, availability periods and inventory costs | Vehicle identity, ownership or offer terms |
| Events | Append-only record of domain changes | Replacement for authoritative domain state |

A domain may reference another domain's IDs through explicit foreign keys. It may not directly mutate another domain's authoritative tables. Cross-domain operations use application services and durable events.

## The key model

```text
Manufacturer → Brand → Vehicle concept → Generation → Market specification
                                                        │
                                                        │ describes
                                                        ▼
                                                   Vehicle unit
                                                        │
                       ┌────────────────────────────────┼────────────────────────────┐
                       ▼                                ▼                            ▼
                 Identifiers                        Assertions                  Configuration
                       │                                │                            │
                       └──────────── provenance / evidence / verification ──────────┘
                                                        │
                                                        ▼
                                                 Ownership / custody
                                                        │
                                                        ▼
                                             Selling authorization
                                                        │
                                                        ▼
                                               Inventory position
                                                        │
                                                        ▼
                                           Availability (time-bounded)
```

An arrow means a typed relationship, not equivalence. A vehicle's specification association can be uncertain or disputed. A seller's mileage claim is not a platform-verified mileage. A participant's inventory position does not establish title.

## Temporal model

Important facts preserve two time dimensions:

- valid_during: the interval in the real world to which the fact applies.
- recorded_during: the interval during which the platform treated that version as current.

Ranges are half-open [start, end); the lower bound is finite. Corrections close the old recorded-time interval and append a corrected version. They do not rewrite what the platform previously knew.

Not every operational row is bitemporal. Stable reference data, temporary job state and delivery attempts do not need this overhead automatically.

## Architecture choice

Use one modular monolith and one PostgreSQL database initially.

- PostgreSQL owns canonical transactional state and enforces structural invariants.
- FastAPI exposes business-oriented commands and queries.
- SQL migrations are the schema source of truth.
- Domain modules own their own mutations.
- An append-only event table records selected domain changes; it is not yet a transactional outbox or durable integration-delivery system.
- Search indexes, analytics and recommendations are derived projections, never the authoritative source of vehicle facts.

Do not introduce microservices, event sourcing for every table, a graph database, a distributed transaction coordinator or a custom payment/escrow system in the first release. There is no current scale or workflow evidence that justifies their operational cost.

## Trust and authority

The database keeps these statuses separate:

- Identity status: provisional, confirmed, disputed, merged, retired.
- Assertion status: claimed, observed, supported, verified, disputed, retracted, superseded.
- Authorization status: pending review, active, rejected, revoked, expired.
- Inventory position status: open, suspended, closed, disputed.
- Availability status: available, temporarily unavailable, reserved, sold, withdrawn.

A single verified flag on a vehicle is forbidden. Verification is about a specific assertion or process with a defined scope, method, actor and time.

Inventory creation and reopening are rejected unless the participant has a current active authorization for that exact physical vehicle and the authorization grants advertise permission. The database enforces this boundary, not only the HTTP handler. Position transitions are explicit and audited; closing or suspending a position updates its current availability state. Revoking/rejecting/explicitly expiring a mandate suspends its affected open positions in the same database transaction. Every inventory read computes advertising eligibility against the current position, availability and mandate state/validity, so expiry blocks eligibility even before a reconciliation process updates stored display state.

For selling mandates, overlapping active non-exclusive mandates may coexist. If either of two overlapping active mandates is exclusive, they conflict when they resolve to the same canonical physical vehicle. Mandate activation takes a shared transaction-scoped identity-mapping gate before resolving the canonical ID, then takes the per-vehicle advisory lock; the PostgreSQL trigger independently enforces the same rule, including writes that bypass HTTP routes. A vehicle-identity merge takes the exclusive side of the mapping gate before resolving either identity or locking vehicle rows, then locks both participating canonical IDs in stable order. The redirect trigger rejects a merge that would create an overlapping exclusive conflict and the API returns HTTP 409 without rewriting either mandate. The database enforces at most one non-closed inventory position per selling authorization: open, suspended and disputed positions retain the slot; terminal closure releases it. Multiple offers, offer versions and channel publications must attach to that position rather than creating duplicate stock records. Different non-exclusive mandates remain independent. Reservation and sold outcomes remain owned by the future transaction domain.

## Security boundary

Production authentication uses OIDC-issued JWTs verified against a configured JWKS endpoint, issuer and audience. The token issuer/subject pair must be mapped to a DOC01 participant. Development HS256 tokens are explicitly disabled in production.

The current main branch implements initial participant and organization membership governance, database-backed scoped grants, selling-mandate principal consent, current relationship-based passport access, privacy projections and quarantine-first malware-scanned evidence ingestion. These are initial slices, not complete production capabilities. Production identity bootstrap/recovery, full consent/retention lifecycle, production object storage, third-party evidence grants and public listing-disclosure projections remain unfinished. Restricted evidence artifacts must not be exposed publicly until the relevant production controls and disclosure policy are complete.

## Explicit non-goals for this milestone

- A public searchable classifieds UI.
- Offer and listing publication lifecycles.
- Buyer demand matching or recommendations.
- Chat, negotiation, reservations, payment collection or legal transfer automation.
- Market valuation and price prediction.
- A technical forum or repair marketplace.
- AI-generated vehicle truth.

Those features are intentionally downstream of the identity, evidence and authority foundations.
