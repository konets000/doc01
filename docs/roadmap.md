# DOC01 roadmap

**Current baseline:** `main` at `fabce7defe0a9c03449b28c0476fbfc3282e8f97` (29 November 2026).  
**Latest main CI:** [run #92 — passed](https://github.com/konets000/doc01/actions/runs/46324048149); [PR #45 CI #91 also passed](https://github.com/konets000/doc01/actions/runs/46323947085).

The current implementation assessment is [the main-branch audit](audits/2026-11-current-main-audit.md). The original [foundation audit](audits/2026-11-foundation-audit.md) is historical and predates the merged participant, privacy, evidence and identity work. The [domain map](architecture/marketplace-domain-map.md) defines ownership boundaries; the [completion plan](implementation/marketplace-completion-plan.md) defines dependencies and release gates; the [GitHub backlog](implementation/github-backlog.md) maps work packages to issues.

## Current milestone — foundation partially implemented

The repository has a working FastAPI/PostgreSQL modular-monolith foundation and 22 ordered migrations. PRs #20–23 delivered initial participant governance, passport privacy, evidence ingestion and vehicle identity resolution; PRs #25–26 delivered steward-only catalog writes and catalog read APIs; PR #27 established the catalog ingestion/reconciliation contract; PR #29 delivered the auditable inventory lifecycle and mandate-revocation controls; PR #31 added the attributable, append-only inventory cost ledger; PR #32 defined canonical-vehicle exclusivity in ADR-0007; PR #34 implemented activation-time advisory-lock serialization and database-trigger enforcement; PR #36 extended the invariant to reviewed vehicle-identity merges and historical aliases; PR #39 added a shared/exclusive identity-mapping gate to prevent stale canonical-ID races between activation and merges; PR #45 enforces one non-closed inventory position per selling authorization.

These are meaningful executable workflows, not merely schema. They are not complete work packages: production bootstrap and storage, third-party evidence access, provider integrations, country-specific identity rules, high-risk merge controls and broader operations remain.

The remaining foundation work is:
1. WP-00 — one upgrade path (0020→0022), checksum enforcement and idempotency are tested; broaden upgrade coverage across supported baselines/data states, then complete API conventions, domain-focused tests, security checks and release discipline.
2. WP-05 — licensed source integration, staged catalog ingestion, field-level reconciliation and controlled publication (write governance and core read APIs are already implemented).
3. WP-06 — add lifecycle reconciliation and implement transaction-owned reserved/sold controls (mandate exclusivity and one-live-position cardinality are database-enforced; state/mandate lifecycle and cost-ledger slices are implemented).
4. WP-07 — durable outbox/workers, production operations, storage, monitoring and recovery before public operation or external side effects.

WP-05 and WP-06 can progress in parallel when they use the existing access, evidence and identity contracts.

## Release A — Supply & Discovery, then complete exchange

The first operational milestone is **Supply & Discovery**:
- A seller can onboard an organization, submit a vehicle, establish authority, manage inventory, create an offer and publish a listing.
- A buyer can search, filter, inspect disclosures, compare available vehicles and contact the seller.
- Platform staff can review identity conflicts, evidence, catalog records and publication issues.

This milestone does not claim to complete payment, handover or legal transfer.

After that milestone:
1. WP-11 — inquiries, conversations, secure messaging and negotiation.
2. WP-12 — concurrency-safe reservations, agreements and due diligence.
3. WP-13 — payment integration, settlement reconciliation, handover and jurisdiction-specific transfer.
4. Release hardening — security, privacy, accessibility, support, performance, backup restoration and end-to-end purchase tests.

WP-08 commercial supply is the product-domain starting point. WP-09 web application journey prototypes and design-system work may begin in parallel as API contracts stabilize. WP-10 discovery depends on actual published supply and must separate hard eligibility from ranking.

## Release B — full automotive exchange

1. WP-14 — trust, fraud review and market intelligence: comparable vehicles, observed asking prices, realized transaction prices, valuation, liquidity and risk.
2. WP-15 — technical knowledge network: parts, components, compatibility, symptoms, faults, diagnostics, maintenance and repair knowledge.
3. WP-16 — international market packs, jurisdiction-specific workflows, provider coverage and advanced measured intelligence.

Release B extends the same canonical model. It must not fork vehicle identity, evidence, provenance or commercial history.

## Global release rules

- A schema, endpoint or screen does not complete a domain workflow.
- Preserve the distinctions among physical identity, catalog configuration, evidence, ownership, custody, selling authority, inventory, offer, listing and transaction.
- Every consequential command is attributable, auditable and safely retryable.
- Current authority and availability must be enforced synchronously for commercial eligibility; background jobs can reconcile consequences but cannot be the sole safety barrier.
- Hard buyer constraints are eligibility rules, not soft ranking preferences.
- Country-specific legal and operational rules belong in jurisdiction-specific workflows.
- The main branch remains CI-gated; use short-lived branches and pull requests.
