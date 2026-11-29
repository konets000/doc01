# GitHub implementation backlog

This issue index tracks the work packages in [the marketplace completion plan](marketplace-completion-plan.md). Issue descriptions contain scope, dependencies and acceptance criteria.

## P0 — Release A

| Work package | Issue | Purpose |
|---|---|---|
| WP-00 | [#18 — CI-gated engineering and release discipline](https://github.com/konets000/doc01/issues/18) | Keep main reproducible and releases testable |
| WP-01 | [#2 — Participant, organization and scoped authorization](https://github.com/konets000/doc01/issues/2) | Membership, roles, mandate consent and reviewer separation |
| WP-02 | [#3 — Passport access and privacy](https://github.com/konets000/doc01/issues/3) | Current authorization and safe data projections |
| WP-03 | [#4 — Evidence ingestion and verification](https://github.com/konets000/doc01/issues/4) | Secure artifacts, source provenance and evidence-backed verification |
| WP-04 | [#5 — Vehicle identity resolution](https://github.com/konets000/doc01/issues/5) | Candidate matching, human review and safe merge |
| WP-05 | [#6 — Catalog stewardship and provider ingestion](https://github.com/konets000/doc01/issues/6) | Governed global catalog and reconciliation |
| WP-06 | [#7 — Inventory lifecycle](https://github.com/konets000/doc01/issues/7) | Availability, close/suspend and authority-revocation propagation |
| WP-07 | [#8 — Outbox, integrations and production operations](https://github.com/konets000/doc01/issues/8) | Reliable event delivery, workers and operational readiness |
| WP-08 | [#9 — Seller supply, offers and listings](https://github.com/konets000/doc01/issues/9) | Commercial supply and publication |
| WP-09 | [#10 — Buyer, seller and administration web application](https://github.com/konets000/doc01/issues/10) | Responsive user-facing product |
| WP-10 | [#11 — Buyer intent and discovery](https://github.com/konets000/doc01/issues/11) | Search, matching and explanation |
| WP-11 | [#12 — Messaging and negotiation](https://github.com/konets000/doc01/issues/12) | Inquiries, secure communication and proposals |
| WP-12 | [#13 — Reservations and transaction orchestration](https://github.com/konets000/doc01/issues/13) | Concurrency-safe holds, agreements and due diligence |
| WP-13 | [#14 — Payments, handover and transfer](https://github.com/konets000/doc01/issues/14) | Complete the purchase journey |

## P1/P2 — Release B

| Work package | Issue | Purpose |
|---|---|---|
| WP-14 | [#15 — Trust, fraud and market intelligence](https://github.com/konets000/doc01/issues/15) | Risk review, valuations and market history |
| WP-15 | [#16 — Technical knowledge network](https://github.com/konets000/doc01/issues/16) | Components, compatibility, diagnostics and repair knowledge |
| WP-16 | [#17 — International market packs and advanced intelligence](https://github.com/konets000/doc01/issues/17) | Jurisdiction expansion and predictive capabilities |

## Execution notes

- Start with WP-00 through WP-04. These establish the release discipline, access policy, evidence and identity contracts that the remaining marketplace depends on.
- WP-05 and WP-06 follow the permission and evidence contracts; WP-07 must be in place before public operation and external side effects.
- WP-08 starts the commercial marketplace. WP-09 can proceed once backend contracts for the relevant screens stabilize.
- WP-10 through WP-13 form the buyer-to-completion journey.
- WP-14 through WP-16 are not prerequisites for the initial functional marketplace, but they are required to realize the broader automotive-exchange vision.

Do not close an issue merely because tables, endpoints or screens exist. Use its acceptance criteria and the definition of done in the completion plan.
