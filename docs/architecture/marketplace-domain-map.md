# DOC01 marketplace domain map

## Purpose

This document defines the target bounded contexts for DOC01. It extends the existing modular-monolith architecture. It does not authorize microservices or duplicate ownership of the same facts.

The core design rule is:

**A canonical physical vehicle is the shared subject. Catalog description, evidence, legal relationships, inventory, offers, listings, buyer intent and transaction records are different facts about or actions involving that subject.**

A listing is not a vehicle. An offer is not inventory. Inventory is not ownership. A verified assertion is not global proof of every related assertion.

## 1. Target bounded contexts and authority

| Context | Owns authoritative records | Must not become authoritative for |
|---|---|---|
| Core registry | Stable entity IDs, jurisdictions, currencies, units, shared temporal conventions | Vehicle truth or commercial state |
| Catalog | Manufacturer/brand/model ontology, generations, market specifications, reusable component definitions | Configuration of an individual physical vehicle |
| Vehicle identity | Physical vehicle units, scoped identifiers, intake, identity-resolution candidates, merge/redirect decisions | Legal title, inventory or offer terms |
| Evidence and provenance | Sources, source records, immutable artifacts, assertions, observations, verification procedures, contradictions | Automatic business approval based on a single status flag |
| Participants and access | People, organizations, identity bindings, memberships, scoped grants, sessions and policy decisions | Ownership of vehicles or commercial authority by mere account membership |
| Ownership and authority | Ownership interests, registrations, custody, mandates, authority evidence and revocation | Inventory or listing publication |
| Inventory | Seller-controlled positions, availability periods, operational status and carrying costs | Ownership, offer price or public listing content |
| Commercial supply | Offers, immutable offer-term versions, seller disclosures, listing publications, channel state | Physical vehicle identity or inventory ownership |
| Buyer demand | Buyer profiles, intentions, constraints, preferences, saved searches and consent | A guarantee that any matching listing is suitable |
| Discovery | Search retrieval, candidate generation, hard-constraint filtering, ranking, explanations and feedback projections | Canonical vehicle facts or source evidence |
| Communication | Inquiries, conversations, messages, attachments, notification intents and delivery records | Negotiated commercial terms unless represented by a proposal |
| Negotiation | Proposals, counterproposals, acceptances, expirations and negotiation history | Payment settlement or legal transfer |
| Transactions | Transaction roots, reservations, agreements, due diligence, payment intents/reconciliation, handover and transfer workflows | External bank settlement, registry authority or legal facts not confirmed by their source |
| Market intelligence | Market observations, comparable sets, valuation snapshots, model versions and outcomes | Rewriting historical asking prices or presenting estimates as realized prices |
| Technical knowledge | Components, systems, compatibility, symptoms, faults, diagnostics, maintenance and repair knowledge | A diagnosis or repair claim for a particular vehicle without vehicle-specific evidence |
| Integrations | Provider connections, versioned contracts, ingestion jobs, mapping, retries, source attribution and reconciliation | Becoming a second canonical database |
| Governance and operations | Policy definitions, audit access, privacy requests, retention, risk cases, moderation, operational metrics and incident records | Arbitrary writes into domain-owned tables |

## 2. Relationship model

```text
CORE REGISTRY
     │ stable IDs, jurisdictions, currency and units
     ▼
┌──────────────── VEHICLE KNOWLEDGE ────────────────┐
│ Catalog ───── describes possible configurations  │
│ Vehicle Identity ── represents physical vehicle  │
│ Evidence ───── supports, disputes or qualifies    │
│ Technical Knowledge ─ describes reusable systems │
└───────────────────────────────────────────────────┘
     │
     ├──────── Participants / Access
     │              │
     │              ▼
     │       Ownership / Custody / Authority
     │              │
     │              ▼
     │           Inventory
     │              │
     │              ▼
     │       Commercial Supply
     │       Offer → Offer Version → Listing
     │              │
     ├──────────────┴──────────────┐
     ▼                             ▼
Buyer Demand                  Discovery
     │                             ▲
     └── constraints/preferences ──┘
                                   │
                                   ▼
                              Inquiry
                                   │
                              Communication
                                   │
                              Negotiation
                                   │
                              Transaction
                     ┌─────────────┼─────────────┐
                     ▼             ▼             ▼
                  Payment      Handover      Legal transfer

Market Intelligence reads historical, source-attributed projections from
supply, demand and completed transactions. Integrations feed evidence,
catalog, identity and operational domains through controlled adapters.
Governance applies policy and audit across the system without owning
the underlying domain facts.
```

This is a dependency and information-flow map, not a mandate to make every connection a synchronous API call. Cross-domain commands should use explicit application services and transactional boundaries. Derived search and analytics projections may lag canonical state and must expose their freshness.

## 3. Core entities and distinctions

### Vehicle and technical description

- `VehicleUnit`: one physical automobile; stable canonical identity.
- `VehicleIdentifier`: an identifier value scoped by identifier type, issuing authority and jurisdiction.
- `IdentifierAssignment`: a time-bounded claim that an identifier belongs to a vehicle, with verification status and history.
- `VehicleConcept`: a marketed model/concept.
- `VehicleGeneration`: a generation of a concept.
- `VehicleSpecification`: market- and model-year-specific expected configuration.
- `VehicleConfigurationAssessment`: evidence-backed assessment that a particular physical vehicle matches a specification or attribute.

A VIN is not the primary key of a vehicle. Catalog compatibility is not proof that a specific vehicle has that configuration.

### Participants, authority and inventory

- `Participant`: a person or organization.
- `OrganizationMembership`: a person's scoped relationship to an organization, with role, validity and revocation.
- `OwnershipInterest`: a claimed or verified legal/beneficial interest in a vehicle.
- `RegistrationRecord`: registration evidence for a jurisdiction and period.
- `CustodyRelationship`: physical possession, storage, transport or service relationship.
- `SellingAuthorization`: a mandate with principal, agent, permissions, exclusivity, evidence, acceptance and validity.
- `InventoryPosition`: the seller's commercial control/stock record for the vehicle.
- `AvailabilityPeriod`: the time-bounded availability of the inventory position.

Ownership, registration, custody, authority and inventory are independent relationships.

### Commercial offer and publication

- `Offer`: the seller's commercial proposition for a vehicle.
- `OfferVersion`: immutable terms as they existed at a point in time, including price, currency, conditions, warranty and disclosures.
- `Listing`: a channel-facing representation that references an offer and a particular offer version.
- `ListingPublication`: a publication attempt/result for a marketplace or external channel.
- `ListingStatusHistory`: attributable publication-state transitions.

The offer is the commercial source of truth. A listing is a projection optimized for a channel. Editing listing text must not silently rewrite a previously accepted offer.

### Buyer demand and discovery

- `BuyerProfile`: consented buyer identity/preferences.
- `BuyerIntent`: a time-bounded expression of need, hard constraints and preferences.
- `SavedSearch`: explicit reusable search criteria.
- `SearchSession`: a retrieval request and its context.
- `MatchCandidate`: a candidate offer plus eligibility results.
- `Recommendation`: an ordered suggestion with reason codes, uncertainty, model/version and feedback.

Hard requirements must be evaluated separately from soft preference ranking. A recommendation must not hide why a vehicle was included or which required data was missing.

### Communication, negotiation and transactions

- `Inquiry`: a buyer's expression of interest in a vehicle/offer.
- `Conversation` and `Message`: communication between authorized participants, attached to the commercial context.
- `Proposal`: an immutable price/term proposal with expiry and status.
- `Reservation`: a time-limited hold on an inventory/offer combination with concurrency protection.
- `Transaction`: the root record connecting parties, vehicle, accepted commercial terms and all downstream workflow steps.
- `Agreement`: an immutable versioned agreement and its signatures/acceptances.
- `DueDiligenceCase`: required checks, evidence, findings and unresolved conditions.
- `PaymentIntent` / `PaymentAttempt` / `SettlementRecord`: platform/provider references, idempotency keys, verified webhooks and reconciliation.
- `Handover`: delivery appointment, parties, checklist, evidence and acceptance.
- `LegalTransferCase`: jurisdiction-specific transfer steps, required documents, source confirmation and completion state.
- `DisputeCase`: contested facts or transaction steps, resolution and appeal history.

Payment, physical handover and legal ownership transfer are separate outcomes. A successful payment does not prove the vehicle was delivered or title transferred.

## 4. Non-negotiable domain invariants

1. **Physical identity:** one canonical vehicle identity may have multiple identifiers and multiple historical/contested assignments. Never treat a raw VIN string as the vehicle record.
2. **Conservative resolution:** uncertain candidate matching is reviewable; no silent destructive merge. Merge decisions preserve aliases/redirects and all previous references.
3. **Epistemic separation:** claims, observations, source artifacts, verification outcomes and platform assessments remain separate. A verified status applies only to a defined assertion, procedure, scope and time.
4. **Evidence provenance:** every imported or submitted fact preserves source, retrieval/observation time, recorded time, jurisdiction/market where relevant, version and hash where an artifact exists.
5. **Independent relationships:** legal ownership, registration, possession, selling authority, inventory and publication are not interchangeable.
6. **Mandate consent:** an agent cannot establish their own authority merely by creating a request with another participant as principal. Principal authorization and reviewer independence must be demonstrated.
7. **Current access:** a historic relationship does not grant current access. Authorization checks evaluate active status, valid time, revocation, scope and confidentiality.
8. **Inventory control:** a position requires active authority for the same vehicle and participant. Authority revocation/expiry must suspend downstream advertising and prevent new reservations.
9. **Inventory-position cardinality:** each selling authorization may control at most one non-closed position. Open, suspended and disputed positions occupy the slot; closing releases it. Offer versions and listing channels attach to the position rather than duplicating inventory.
10. **Availability:** reservation and sale transitions are concurrency-safe and time-bounded. Two buyers cannot hold the same exclusive inventory simultaneously.
11. **Commercial versioning:** accepted offer terms are immutable. Changes create a new version; a listing references the version it publishes.
12. **Price semantics:** values retain currency, precision, source, observed time and type. Asking prices, offers, accepted prices and realized transaction prices are distinct.
13. **Transaction decomposition:** agreement, payment, inspection, handover and legal transfer are independent steps with explicit prerequisites and failure/compensation paths.
14. **Internationality:** country-specific rules are configuration/workflow modules, not global hard-coded assumptions.
15. **AI boundaries:** models may identify candidates, estimate values or recommend actions, but cannot convert an unsupported assertion into verified truth or silently perform legally consequential decisions.
16. **Historical integrity:** corrections preserve what the platform knew at the time. Model evaluation uses only information available at prediction time.

## 5. Cross-domain command and event rules

- A domain owns its authoritative writes. Other domains may reference stable IDs but do not update its tables directly.
- A user action that must atomically change multiple tables in one domain uses a domain service and one database transaction.
- Cross-domain workflows use explicit application services. Where eventual delivery is needed, write the state change and outbox event in the same transaction.
- Event consumers are idempotent. A retried event cannot create a second payment, reservation, message or publication.
- Every command that can be retried has a defined idempotency policy and stable request correlation.
- Events record facts that happened; they do not replace current authoritative state.
- Search, recommendations and analytics are projections with source versions and freshness metadata.
- External provider payloads are retained as source records where legally permitted, mapped into canonical records, and never treated as trusted truth merely because an adapter received them.

## 6. Dependency order

```text
Foundation hardening
  ├─ identity resolution
  ├─ evidence artifact pipeline
  ├─ participant / access / mandate governance
  ├─ catalog stewardship and ingestion
  ├─ inventory lifecycle
  └─ operations and reliable events
          │
          ▼
Commercial supply
  ├─ organization / seller management
  ├─ offer + immutable offer versions
  └─ listing + publication lifecycle
          │
          ▼
Buyer marketplace
  ├─ buyer intent and saved search
  ├─ retrieval / filtering / ranking
  └─ web buyer and seller experiences
          │
          ▼
Engagement
  ├─ inquiry / communication
  └─ proposals / negotiation
          │
          ▼
Transactions
  ├─ reservation
  ├─ agreement / due diligence
  ├─ payment integration
  └─ handover / legal transfer / dispute
          │
          ├─────────────► Market intelligence
          ├─────────────► Technical knowledge network
          └─────────────► International expansion
```

Market intelligence can begin collecting properly attributed market observations before all transaction features ship, but realized-price models require trustworthy completed transaction records. Technical knowledge can grow independently after component and vehicle ontology contracts stabilize.

## 7. Schema and service placement guidance

Keep the existing PostgreSQL schema ownership pattern. Add schemas only for bounded contexts with clear authoritative records. Do not create a schema for every feature or table.

Suggested future schemas (names are provisional and require ADRs before implementation):

- `supply`: offers, offer versions, listings and publication history.
- `demand`: buyer profiles, intentions and saved searches.
- `discovery`: query records, candidate/match projections and recommendation feedback.
- `communication`: inquiries, conversations, messages and notification delivery.
- `negotiation`: proposals, counterproposals and acceptance records.
- `transactions`: reservations, agreements, due diligence, payment references, handovers, transfer cases and disputes.
- `market`: observations, comparables and valuation snapshots.
- `knowledge`: technical ontology and evidence-supported procedures.
- `integrations`: providers, import contracts, jobs, mapping results and delivery attempts.
- `governance`: privacy requests, moderation/risk cases and policy audit, where not owned by a more specific domain.

Participants/access policy can remain in the existing `participants` schema initially. Object storage metadata stays in `evidence`; binary objects do not.

Do not add a graph database, search cluster, distributed microservices or custom payment custody solely because these appear in a target diagram. Add infrastructure only when a tested requirement and operating model justify it.

## 8. Decisions still requiring an ADR

Before the corresponding implementation starts, record decisions for:

- canonical vehicle merge and identifier reuse rules;
- evidence verification standards and reviewer separation;
- participant/organization permission model and external identity-provider claim mapping;
- seller-of-record and multi-party mandate semantics by jurisdiction;
- offer/listing/channel versioning;
- reservation exclusivity, hold expiry and compensation;
- provider/payment integration boundaries and reconciliation;
- public versus restricted vehicle-passport data;
- country-specific legal-transfer adapters;
- data licensing, retention and deletion constraints.

The implementation plan stages these decisions before the features that depend on them.
