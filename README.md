# DOC01 — Automotive Exchange

DOC01 is the canonical data and workflow foundation for an international automotive marketplace. It models the physical automobile, the information held about it, the people and organizations connected to it, and the commercial control and exchange of it as distinct records.

The initial implementation is a modular monolith backed by PostgreSQL. Domain boundaries are represented in code and PostgreSQL schemas; the project does not introduce distributed services before there is an operational need.

## Current implementation status

The implementation branch contains the foundation API, fifteen ordered PostgreSQL migrations, local development authentication, participant/organization governance, scoped vehicle-passport privacy, quarantine-first evidence ingestion and PostgreSQL integration tests. It supports initial catalog records, vehicle intake, identifiers, source-attributed assertions, evidence-backed verification, selling-authority consent and inventory intake.

**This is not yet a usable marketplace.** There is no frontend, public listing publication, buyer discovery, messaging, negotiation, reservation, payment or completed transaction workflow. Some foundation capabilities are represented in the schema but do not yet have complete application workflows. This remains a technical foundation rather than a marketplace.

The current CI run for the foundation commit passed lint, migrations and tests. That result verifies the current automated checks, not production readiness.

Read the current assessment and execution baseline:
- [Foundation implementation audit](docs/audits/2026-11-foundation-audit.md)
- [Marketplace domain map and invariants](docs/architecture/marketplace-domain-map.md)
- [Dependency-ordered completion plan](docs/implementation/marketplace-completion-plan.md)
- [System architecture](docs/architecture/system.md)
- [Historical design traceability](docs/source-traceability.md)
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

The immediate work is to harden identity resolution, evidence ingestion, participant/organization authorization, passport privacy, catalog governance and inventory lifecycle before exposing real customer or document data. Commercial supply and the public web application follow those contracts. See the completion plan for dependencies, acceptance tests and release gates.
