# GitHub implementation backlog

This is the work-package index. The current baseline and delivered slices are documented in [the main-branch audit](../audits/2026-11-current-main-audit.md). Work-package definitions and acceptance criteria remain in the [completion plan](marketplace-completion-plan.md).

## P0 — foundation and Release A

| Work package | Issue | Current interpretation |
|---|---|---|
| WP-00 | [#18 — CI-gated engineering and release discipline](https://github.com/konets000/doc01/issues/18) | PR #42 added the isolated 0020→0021 upgrade, and PR #45 extends it through 0022; checksum/idempotency are tested; remaining: broader upgrade coverage, API conventions, domain tests, security checks and release gates |
| WP-01 | [#2 — Participant, organization and scoped authorization](https://github.com/konets000/doc01/issues/2) | Initial slice merged in PR #20; track production bootstrap/recovery, organization representation, invitation delivery and remaining permission tests |
| WP-02 | [#3 — Passport access and privacy](https://github.com/konets000/doc01/issues/3) | Initial slice merged in PR #21; track public listing disclosure projections and professional resource scopes |
| WP-03 | [#4 — Evidence ingestion and verification](https://github.com/konets000/doc01/issues/4) | Initial slice merged in PR #22; track production object storage, third-party grants, provider ingestion, retention/legal hold and scanner operations |
| WP-04 | [#5 — Vehicle identity resolution](https://github.com/konets000/doc01/issues/5) | Initial slice merged in PR #23; track registry/manufacturer adapters, jurisdiction rules, empirical calibration, dual review and canonical-ID adoption |
| WP-05 | [#6 — Catalog stewardship and provider ingestion](https://github.com/konets000/doc01/issues/6) | PR #25–27: steward-controlled writes/read APIs and ADR-0006; PR #48 (open, final CI #107 passed): provider registry, usage-policy gate, idempotent import jobs and immutable raw source ledger. Remaining: external adapter, normalization, staged field proposals, matching, steward decisions and canonical field provenance |
| WP-06 | [#7 — Inventory lifecycle](https://github.com/konets000/doc01/issues/7) | PR #29 lifecycle; PR #31 cost ledger; PR #32 ADR-0007; PR #34/migration 0019 activation exclusivity; PR #36/migration 0020 rejects conflicting identity merges and tests historical-alias activation; PR #39/migration 0021 serializes mandate activation against identity-map changes; PR #45/migration 0022 enforces one non-closed position per mandate. Remaining: reconciliation and transaction-owned reserved/sold states |
| WP-07 | [#8 — Outbox, integrations and production operations](https://github.com/konets000/doc01/issues/8) | Required before public operation and external side effects |
| WP-08 | [#9 — Seller supply, offers and listings](https://github.com/konets000/doc01/issues/9) | Commercial supply: offer versions and channel publication |
| WP-09 | [#10 — Buyer, seller and administration web application](https://github.com/konets000/doc01/issues/10) | Responsive product; journey prototypes can start as contracts stabilize |
| WP-10 | [#11 — Buyer intent and discovery](https://github.com/konets000/doc01/issues/11) | Buyer constraints, search eligibility, ranking and explanation |
| WP-11 | [#12 — Messaging and negotiation](https://github.com/konets000/doc01/issues/12) | Inquiries, conversations, proposals and counterproposals |
| WP-12 | [#13 — Reservations and transaction orchestration](https://github.com/konets000/doc01/issues/13) | Atomic holds, agreements and due diligence |
| WP-13 | [#14 — Payments, handover and transfer](https://github.com/konets000/doc01/issues/14) | Provider integration and completion of the purchase journey |

## P1/P2 — Release B

| Work package | Issue | Purpose |
|---|---|---|
| WP-14 | [#15 — Trust, fraud and market intelligence](https://github.com/konets000/doc01/issues/15) | Risk review, valuations and market history |
| WP-15 | [#16 — Technical knowledge network](https://github.com/konets000/doc01/issues/16) | Components, compatibility, diagnostics and repair knowledge |
| WP-16 | [#17 — International market packs and advanced intelligence](https://github.com/konets000/doc01/issues/17) | Jurisdiction expansion and measured predictive capabilities |

## Execution rules

- Do not repeat the initial implementation delivered by PRs #20–23. Keep issues #2–5 open only for the residual scopes described above.
- WP-00 starts immediately. WP-05 and the remaining WP-06 controls are the next domain implementations and can proceed in parallel after respecting existing permission/evidence/identity contracts.
- WP-07 is required before public operation and external side effects.
- WP-08 establishes commercial supply. WP-09 can build the product shell and seller journey as API contracts stabilize.
- WP-10 through WP-13 complete the buyer-to-transaction journey.
- WP-14 through WP-16 deepen the exchange after operational marketplace data exists.

Do not close an issue because tables, endpoints or screens exist. Use its acceptance criteria and the definition of done in the completion plan.
