# Roadmap

## Milestone 0 — Canonical foundation (this build)

- [x] Modular monolith decision and domain boundaries.
- [x] PostgreSQL core registry, reference data and event foundation.
- [x] Automotive catalog and market-specific specifications.
- [x] Physical vehicle identity, identifiers and resolution intake.
- [x] Evidence sources, assertions, artifacts, verification and contradictions.
- [x] Participants, identity bindings, ownership, custody and selling authorization.
- [x] Inventory position, availability periods and attributable costs.
- [x] HTTP API, local development authentication and PostgreSQL integration tests.
- [ ] External catalog data import and quality reconciliation.
- [ ] Production identity-provider integration and organization membership administration.
- [ ] Object-storage implementation and upload security pipeline.

## Milestone 1 — Commercial supply

Implement independently versioned objects and state machines for offers, immutable offer-term versions, listing publications, channel status, availability/reservation interaction, duplicate publication detection, conflicting exclusive authority and disclosure obligations.

A listing is a channel representation of an offer; it is not the offer itself. An offer is not an inventory position.

## Milestone 2 — Demand and discovery

- Buyer demand intentions, required constraints and preferences.
- Search as retrieval; matching as a separate ranking and explanation process.
- Candidate generation and explicit hard-constraint filtering.
- Recommendations with reason codes, uncertainty and user feedback.
- No opaque single relevance score as the only explanation.

## Milestone 3 — Communication and transaction

- Inquiries, conversations and communication records.
- Negotiations and immutable proposals.
- Reservation lifecycle with concurrency protection.
- Agreements and multi-party, multi-item transaction roots.
- Separate due diligence, payment, handover and legal-transfer workflows.
- Saga-style coordination, idempotent commands, reconciliation and compensation.
- Integrate external payment providers; do not custody funds or implement escrow initially.

## Milestone 4 — Market intelligence

- Market observations with source, observation time, market and currency.
- Asking price kept distinct from realized transaction price.
- Valuation snapshots with explicit comparable sets and model versions.
- Liquidity, days-to-sale and price-change histories.
- Total-cost-of-ownership and inventory carrying economics.
- Historical reconstruction that prevents future information rewriting past model evaluations.

## Milestone 5 — Technical knowledge network

- Components, systems, symptoms, faults, diagnostic methods and repair procedures.
- Typed, recursive compatibility relationships.
- Vehicle-specific maintenance records kept separate from general technical knowledge.
- Professional profiles, evidence-supported contributions and reputation.

## Milestone 6 — Intelligence and governance

- Models, predictions, experiments and interventions.
- Prediction records with creation time, target, horizon, features available at prediction time and eventual outcome.
- Model evaluation without hindsight leakage.
- Permission policies, audit, data retention and privacy workflows.
- Provider integrations and versioned import contracts.

## Release gates

No milestone is complete because tables or screens exist. Each requires domain contracts, transition and invalid-transition tests, database constraints, authorization and privacy tests, event/reconciliation behavior for cross-domain operations, API contract tests, migration-from-empty validation and operational recovery notes.
