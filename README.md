# DOC01 — Automotive Exchange

DOC01 is the canonical data and workflow foundation for an international automotive marketplace. It models the physical automobile, the information held about it, the people and organizations connected to it, and the commercial control and exchange of it as distinct records.

The initial implementation is a modular monolith backed by PostgreSQL. Domain boundaries are represented in code and PostgreSQL schemas; the project does not introduce distributed services before there is an operational need.

## Current implementation status

The main branch contains the foundation API, 22 ordered PostgreSQL migrations, local development authentication, participant/organization governance, scoped vehicle-passport privacy, quarantine-first evidence ingestion and deterministic vehicle identity resolution. Canonical catalog writes are steward-restricted, and read APIs expose the catalog hierarchy and attributes. Inventory supports audited position/availability transitions, mandate revocation and suspension, live advertising eligibility, append-only seller cost corrections, and database-enforced exclusive mandate conflicts keyed by canonical vehicle identity, including the shared/exclusive identity-mapping gate that serializes activation against identity changes (PRs #29, #31, #34, #36 and #39), and at most one non-closed inventory position per selling authorization (PR #45). Provider ingestion and catalog reconciliation are designed but not yet implemented.

**This is not yet a usable marketplace.** There is no frontend, public listing publication, buyer discovery, messaging, negotiation, reservation, payment or completed transaction workflow. Some foundation capabilities are represented in the schema but do not yet have complete application workflows. This remains a technical foundation rather than a marketplace.

PR #45 added the single-live-position-per-mandate invariant and extended the isolated PostgreSQL upgrade test from migration 0020 through 0022. PR #45's CI ([#91](https://github.com/konets000/doc01/actions/runs/46323947085)) and post-merge main CI ([#92](https://github.com/konets000/doc01/actions/runs/46324048149)) passed lint, all 22 migrations and PostgreSQL integration tests. The workflow still does not establish production readiness.

Read the current assessment and execution baseline:
- [Current main-branch implementation audit](docs/audits/2026-11-current-main-audit.md)
- [Historical pre-hardening foundation audit](docs/audits/2026-11-foundation-audit.md)
- [Marketplace domain map and invariants](docs/architecture/marketplace-domain-map.md)
- [Dependency-ordered completion plan](docs/implementation/marketplace-completion-plan.md)
- [System architecture](docs/architecture/system.md)
- [Historical design traceability](docs/source-traceability.md)
- [Catalog ingestion and reconciliation decision](docs/architecture/decisions/ADR-0006-catalog-ingestion-and-reconciliation.md)
- [Canonical vehicle mandate exclusivity decision](docs/architecture/decisions/ADR-0007-exclusive-selling-mandate-concurrency.md)
- [One non-closed inventory position per mandate decision](docs/architecture/decisions/ADR-0008-one-inventory-position-per-mandate.md)
- [Original design transcript](docs/archive/model01-source.txt)

## Architectural principles

- A physical vehicle is not its VIN. Identifiers are scoped, time-bounded claims assigned to a stable vehicle identity.
- A catalog specification describes a possible configuration; it does not prove an individual vehicle's configuration.
- Claims, observations, artifacts, verifications and assessments are separate records.
- Assertions retain source, epistemic status, valid time and recorded time.
- Ownership, registration, custody, selling authority, inventory, offers and listings are independent relationships and records.
- An offer is the commercial source of truth; a listing is a channel-facing representation of an offer version.
- Availability is time-bounded and reservations must be concurrency-safe.
- Asking prices, proposals, accepted prices and realized transaction prices are distinct.
- The canonical model is international. Country-specific operating rules belong in jurisdiction-specific workflows and configuration.
- AI can assist with retrieval, matching and estimation; it cannot turn unsupported information into verified truth.

## Vehicle identity resolution

New submissions with identifiers should use `POST /api/v1/vehicle-intakes` rather than the compatibility `POST /api/v1/vehicles` endpoint. The resolution service stores the original and normalized identifier values, creates explainable candidates, and either creates a provisional identity, matches an existing identity under the conservative verified-VIN/chassis rule, or sends an ambiguous/conflicting case to the platform review queue.

Platform reviewers can use:
- `GET /api/v1/vehicle-resolution-cases` and `GET /api/v1/vehicle-resolution-cases/{id}` for the review queue and candidate reasons.
- `POST /api/v1/vehicle-resolution-cases/{id}/decision` for an explicit match/new/unresolved/conflict/reject decision.
- `POST /api/v1/vehicle-identifiers/{assignment_id}/verify` to verify an identifier using an already verified, evidence-backed assertion of the corresponding type.
- `POST /api/v1/vehicle-resolution-cases/{id}/merge` to create a reviewed canonical redirect while preserving old IDs and historical records.
- `GET /api/v1/vehicle-identities/{vehicle_id}/canonical` to inspect the canonical ID and aliases.

Initial match scores are ranking heuristics, not calibrated probabilities. Automatic matching is restricted to one unique current verified VIN or chassis target with all verified identifier matches agreeing. Ambiguous or contradictory cases require human review. The current normalization is syntax-level; it is not a manufacturer/registry VIN decoder and does not replace jurisdiction-specific registration validation.

## Technology

Python 3.12+, FastAPI, PostgreSQL 16+, Psycopg 3, ordered SQL migrations, PyJWT, Pytest and Ruff. The planned web client will use TypeScript and a typed API contract; the frontend is not yet present.

## Run locally

Requirements: Docker Engine with the Compose plugin.

```bash
cp .env.example .env
# Change DEV_JWT_SECRET to a random value of at least 32 characters.
docker compose up --build -d
docker compose exec api python -m autotrade.dev_actor --name "Local operator" --role platform:verify
```

The actor command prints a development bearer token once. Use it with the API:

```bash
curl http://localhost:8000/health/ready
curl -H "Authorization: Bearer <TOKEN>" http://localhost:8000/api/v1/catalog/manufacturers
```

OpenAPI documentation: http://localhost:8000/docs

Useful commands: `make up`, `make down`, `make migrate`, `make test` and `make lint`.

## Configuration and security

See `.env.example`. Production configuration requires `APP_ENV=production`, `AUTH_MODE=oidc`, `JWT_ISSUER`, `JWT_AUDIENCE` and `JWT_JWKS_URL`. Development authentication is not a production registration or identity-provider system. Production deployment, platform-role recovery, third-party evidence-sharing grants, public vehicle disclosure and operational recovery remain unfinished.

## Evidence ingestion

Evidence is uploaded against a specific vehicle assertion. The initial upload allowlist is PDF, JPEG, PNG and WebP; the supplied MIME header and filename are not trusted. Objects receive random storage keys, SHA-256 checksums and immutable version records, and are first written to a private quarantine directory.

An object is downloadable only after ClamAV reports it clean. Infected objects are rejected; scanner errors or disabled scanning leave the object quarantined. A platform reviewer can retry scanning a quarantined artifact. A claim cannot be marked verified unless it has attached, available evidence with a recorded clean scan result; PostgreSQL enforces this invariant as well as the API.

The local Compose profile includes an optional ClamAV service. To run it locally, set `EVIDENCE_SCAN_MODE=clamav` in `.env` and start the scanner profile:

```bash
docker compose --profile malware-scanning up --build -d
```

The default development setting leaves uploads quarantined, with no download path, until scanning is configured. The current download policy is deliberately narrow: only the uploader or an authenticated platform reviewer can retrieve an available artifact. Evidence sharing with principals, owners and external professionals requires explicit resource grants and is not yet exposed.

Production deployment must use a persistent private evidence volume, encrypted storage and backups, ClamAV availability, request-size limits at the reverse proxy, and a reviewed retention/quarantine-cleanup process. The initial filesystem adapter is a single-node implementation; it is not yet a distributed object-storage deployment.

## Project status

The immediate work is release discipline (WP-00), licensed catalog ingestion/reconciliation (WP-05), and the remaining inventory controls (WP-06): duplicate-position policy, lifecycle reconciliation and transaction-owned reserved/sold states. The position/availability and authority lifecycle (PR #29), cost ledger (PR #31), canonical mandate activation exclusivity (PR #34), merge-time/historical-alias protection (PR #36) and shared/exclusive identity-mapping gate (PR #39) are merged. Reliable outbox/operations (WP-07) must precede public operation and external side effects. Commercial supply and the web application follow those contracts. See the current audit and completion plan for dependencies, acceptance tests and release gates.
