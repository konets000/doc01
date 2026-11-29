# DOC01 — Automotive Exchange Foundation

DOC01 is the canonical data and workflow foundation for a global automotive marketplace. It models the physical automobile, the information held about it, the people and organizations connected to it, and the commercial control of it as distinct records.

The first implementation is a modular monolith backed by PostgreSQL. Domain boundaries are represented in code and PostgreSQL schemas, not split into distributed services before there is an operational need.

## First implementation

1. Core identity: stable entity IDs, reference data, event records and temporal range rules.
2. Automotive catalog: manufacturers, brands, vehicle concepts, generations, market periods, specifications and reusable powertrain components.
3. Physical identity: vehicle units, scoped identifiers, original intake records and identity-resolution cases.
4. Evidence: sources, immutable artifact versions, typed assertions, observations, verification records and contradictions.
5. Participants and authority: participant identity, ownership interests, custody and selling authorizations.
6. Inventory control: inventory positions, independent availability periods and attributable carrying costs.

The API provides a working foundation for catalog intake, vehicle intake, identifier claims, provenance-backed vehicle claims, authorization review and inventory intake.

## Architectural rules

- A physical vehicle is not its VIN. Identifiers are scoped claims assigned to a stable vehicle identity.
- A catalog specification describes a possible configuration; it does not prove an individual vehicle's configuration.
- Claims, observations, evidence artifacts, verifications and assessments are separate records.
- Assertions retain source, epistemic status, valid time and recorded time.
- Ownership, registration, custody, selling authority and inventory are independent relationships.
- Inventory creation requires active selling authority for the same vehicle and participant.
- Availability is time-bounded and independent of inventory status.
- Events are append-only; they do not replace authoritative domain tables.
- The canonical model is international. Chile can be the first operating market without hard-coding Chilean conventions into the model.

## Technology

Python 3.12+, FastAPI, PostgreSQL 16+, Psycopg 3, ordered SQL migrations, PyJWT, Pytest and Ruff.

## Run locally

Requirements: Docker Engine with the Compose plugin.

```bash
cp .env.example .env
# Change DEV_JWT_SECRET to a random value of at least 32 characters.
docker compose up --build -d
docker compose exec api python -m autotrade.dev_actor --name "Local operator" --role platform:verify
```

The actor command prints a bearer token once. Use it with the API:

```bash
curl http://localhost:8000/health/ready
curl -H "Authorization: Bearer <TOKEN>" http://localhost:8000/api/v1/catalog/manufacturers
```

OpenAPI documentation: http://localhost:8000/docs

Useful commands: make up, make down, make migrate, make test and make lint.

## Configuration

See .env.example. Production requires APP_ENV=production, AUTH_MODE=oidc, JWT_ISSUER, JWT_AUDIENCE and JWT_JWKS_URL. The application refuses to run development authentication in production. OIDC issuer/subject pairs are mapped to DOC01 participants by the participants.identity_binding table.

Development authentication is local-only. It does not constitute a production registration or identity-provider system.

## Engineering status

This is the foundation milestone, not a claim that the entire marketplace is complete. Offers, listing publication, buyer demand, matching, negotiation, reservations, payments, transfers, market intelligence, technical knowledge, integrations and governance are downstream phases. The original design transcript is preserved in docs/archive/model01-source.txt. See docs/architecture/system.md, docs/source-traceability.md and docs/roadmap.md.
