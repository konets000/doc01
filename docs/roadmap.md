# DOC01 roadmap

This file is the short roadmap index. The authoritative dependency graph, work packages, implementation tasks and acceptance criteria are maintained in:

- [Foundation implementation audit](audits/2026-11-foundation-audit.md)
- [Marketplace domain map](architecture/marketplace-domain-map.md)
- [Marketplace completion plan](implementation/marketplace-completion-plan.md)
- [GitHub work-package backlog](implementation/github-backlog.md)

## Current milestone — foundation exists; foundation hardening remains

The repository has a real modular-monolith foundation: PostgreSQL core/catalog/identity/evidence/participant/ownership/inventory schemas, a FastAPI API, local development authentication, ordered migrations, Docker Compose and PostgreSQL integration tests. Main-branch CI passed on the audit baseline.

The distinction between a schema and an executable workflow matters. The following are **not complete** merely because related tables exist:

- Vehicle identity resolution, candidate review and safe vehicle merge/redirect.
- Evidence artifact upload, secure object storage, artifact-to-assertion linkage and evidence-backed verification.
- Organization membership, scoped permission administration, principal consent and reviewer separation.
- Current-state passport authorization and privacy projections.
- Catalog stewardship, external provider ingestion and reconciliation.
- Inventory suspension/closure, authority revocation propagation and full availability transitions.
- Reliable event delivery/outbox, integrations and production operations.

These are P0 foundation gaps and must be closed before operating with real customer data.

## Release A — operational marketplace (P0)

1. Foundation hardening: identity, evidence, participants/access, catalog, inventory, tests and production operations.
2. Commercial supply: seller organizations, offers, immutable offer versions, listings and publication channels.
3. Web application: seller dashboard, buyer-facing vehicle pages and administrative/review workflows.
4. Buyer demand and discovery: intentions, hard constraints, search, matching, explanations and saved searches.
5. Engagement: inquiries, conversations, messages, proposals and negotiation.
6. Transactions: concurrency-safe reservations, agreements, due diligence, payment-provider integration, handover, legal-transfer cases and disputes.
7. Release hardening: privacy, security, accessibility, operations, recovery and end-to-end purchase journey.

Release A is complete only when the end-to-end acceptance scenario in the completion plan passes.

## Release B — full automotive exchange (P1/P2)

8. Trust and market intelligence: richer passports, inspections, comparable vehicles, valuations, liquidity, realized-price histories and fraud/risk workflows.
9. Technical knowledge network: components, compatibility, symptoms, diagnostics, maintenance and repair knowledge.
10. International expansion: jurisdiction-specific workflows, catalog and registry providers, cross-border constraints and localization.
11. Advanced intelligence: measured recommendation improvements, forecasts and prediction evaluation without hindsight leakage.

## Global release rules

- A table or screen does not complete a domain. Domain behavior, authorization, invalid transitions and cross-domain effects must be tested.
- Each consequential command is attributable, auditable and safely retryable.
- Claims, evidence, verification and platform assessments remain distinct.
- Ownership, custody, selling authority, inventory, offer, listing, payment, handover and legal transfer remain separate concepts.
- Country-specific rules are isolated in jurisdiction-specific workflows.
- The main branch remains deployable; feature work proceeds through CI-gated pull requests.
