# ADR-0001 — Modular monolith and canonical PostgreSQL

- Status: accepted
- Date: 2026-11-29

## Context

The product specification spans automotive catalog, physical identity, provenance, participants, ownership, inventory, offers, transactions, market intelligence and technical knowledge. Several of these operations must update or inspect each other's state under strict integrity rules. There is no demonstrated traffic profile, independent deployment need or organizational structure that justifies distributed services.

## Decision

Begin with one modular monolith and one PostgreSQL database. Use PostgreSQL schemas and application modules to establish domain ownership. Keep domain-specific records relational and use a small global entity registry only for stable, addressable domain objects.

Use FastAPI for the business API, immutable ordered SQL migrations for the schema, and an append-only event log as a transactional audit/outbox foundation. Use bitemporal ranges for facts whose valid-time and knowledge-time histories matter.

## Consequences

Positive:
- Strong transactional consistency during vehicle intake, verification and inventory authorization.
- One deployable unit and one local development environment.
- Domain ownership remains explicit without network calls between services.
- PostgreSQL constraints can protect identifier, temporal and authorization invariants.

Costs and limits:
- The application must maintain module boundaries and avoid cross-domain table mutation.
- Long-running tasks and external integrations will need durable jobs/outbox processing.
- Search, analytics and recommendation models will later require derived projections.
- Service extraction can occur later where independent scaling, availability or ownership is justified.

## Revisit when

A domain has a distinct scaling profile, availability requirement, operational ownership team or deployment cadence that justifies a separately operated service.
