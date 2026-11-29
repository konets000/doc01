# Source traceability

The original design transcript is preserved verbatim at docs/archive/model01-source.txt. It is a chronological conversation export containing repeated assistant responses and duplicated sections. It remains historical source material rather than the engineering source of truth.

| Source material | Consolidated implementation |
|---|---|
| Parts I–II: identity resolution and evidence infrastructure | Migrations 0003 and 0004 |
| Parts III–VII: domain contracts, events and database guarantees | Event foundation, application services, migrations and integration tests |
| Parts VIII–XI: commercial state machines and workflows | Deferred to Milestones 1 and 3 |
| Parts XII–XIII: aggregate boundaries and modular architecture | Architecture decision and domain modules |
| Part XIV: canonical PostgreSQL foundation | Migrations 0001–0005 |
| Parts XV–XXXI: transaction, demand, discovery, knowledge, intelligence, integration, governance and APIs | Deferred in dependency order |
| Parts XXXII–XLVI: API contracts and transition specifications | Implement incrementally after related state is executable |
| Part XLVII: executable database architecture | Migrations 0001–0005 and migration runner |
| Part XLVIII: automotive catalog | Migration 0002 |
| Part XLIX: physical vehicle identity resolution | Migration 0003 |
| Part L: evidence and knowledge model | Migration 0004 |
| Part LI: ownership, custody and selling authority | Migration 0003 |
| Part LII: inventory and commercial control | Migration 0005 |

## Consolidations and corrections

- Duplicate transcript sections are represented once in the executable model.
- The global identity registry stays small; implementation-only rows do not automatically become global entities.
- Vehicle identifiers are scoped by type, issuer and jurisdiction. Unverified conflicting assignments can coexist; overlapping verified assignments are rejected.
- Catalog configuration is not inferred as fact about a physical vehicle.
- Evidence status belongs to an assertion or verification, not to the entire vehicle.
- Selling authorization is checked before inventory intake. Ownership, possession and authority to advertise remain separate.
- Inventory availability is temporal and independent from an inventory position's lifecycle.
- The global schema is not Chile-specific. Jurisdictions and currencies are reference records, not hard-coded branches.

This file is the concise engineering index. The historical conversation remains useful for rationale, but new decisions belong in architecture records and code.
