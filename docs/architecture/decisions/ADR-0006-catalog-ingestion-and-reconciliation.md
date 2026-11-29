# ADR-0006: Source-attributed catalog ingestion and steward reconciliation

- **Status:** Accepted; initial provider registry, immutable usage-policy versions and mapping-version records implemented in migration 0023. Import execution and staged catalog reconciliation remain future WP-05 work.
- **Date:** 2026-11-29
- **Scope:** Manufacturer, brand, model concept, generation, market specification, powertrain and catalog-attribute provider ingestion

## Context

DOC01 has a canonical automotive catalog and basic authenticated read APIs. Canonical catalog creation is now restricted to the database-backed `platform:catalog_admin` role. The catalog is not yet populated or governed through a provider-ingestion workflow.

The repository already contains general provenance primitives:
- `evidence.source` identifies a source.
- `evidence.source_record` stores an external record key, retrieval timestamp, payload and content hash.
- Catalog tables represent canonical manufacturers, brands, concepts, generations, market specifications, powertrains and typed attributes.

Those primitives do not yet define provider connections, import jobs, mapping versions, staged canonical candidates, field-level provenance or steward reconciliation.

The critical distinction is between:
1. what a provider published;
2. how DOC01 interpreted and normalized that record;
3. which canonical catalog entity DOC01 believes it describes;
4. which canonical fields a steward accepted;
5. what is asserted about an individual physical vehicle.

A provider record must not silently become canonical truth, and a catalog specification must never be treated as proof of an individual vehicle's actual configuration.

## Initial implementation boundary

The first implementation slice realizes the source-governance prerequisite without enabling data ingestion:

- A registered catalog provider is linked to a first-class `evidence.source` and a source-typed core entity.
- Usage-policy versions preserve the license/terms URL, a hash of the reviewed terms snapshot, operation permissions (collection, storage, normalization, display and redistribution), attribution requirements, retention limit and jurisdiction scope.
- Policy decisions are append-only. Approval/rejection must be made by a current platform catalog administrator other than the policy author; an approved policy can later be revoked by a different administrator.
- Adapter and mapping definitions are versioned and immutable. PostgreSQL computes the SHA-256 hash from the stored JSONB definition.
- No provider fetch, import job or canonical catalog write is enabled by this slice. The governance read API explicitly reports `ingestion_enabled: false`.

A later import-job command must evaluate the latest approved, unrevoked policy at execution time for the exact operation, jurisdiction and field scope. Registration or possession of a mapping version is not ingestion authorization.

## Decision

### 1. Provider ingestion is a staged evidence workflow, not direct canonical CRUD

Provider adapters must not write directly into canonical catalog tables.

The pipeline has separate stages:

```text
Provider
   │
   ▼
Source registration and usage-policy check
   │
   ▼
Versioned adapter fetch
   │
   ▼
Immutable source record + payload hash
   │
   ▼
Versioned normalization / mapping
   │
   ▼
Staged catalog record and field proposals
   │
   ▼
Candidate matching + conflict detection
   │
   ▼
Catalog steward reconciliation
   │
   ▼
Canonical catalog mutation + field provenance
```

An import can finish successfully even when some records remain unresolved. Fetch completion, normalization success, entity matching and canonical approval are separate outcomes.

### 2. Provider identity, version and licensing are first-class

Every provider integration must have a registered source and an explicit adapter contract containing:
- stable provider/source ID and source type;
- provider display name and source URL where appropriate;
- adapter name and adapter version;
- provider API/schema version where available;
- mapping version;
- supported jurisdictions, languages, currencies and measurement systems;
- retrieval method, rate limits and credential reference;
- permitted fields, attribution requirements and display/use restrictions;
- retention, refresh, deletion and audit obligations.

Provider credentials belong in managed secret storage, not source payloads, logs, migration files or ordinary configuration records.

No dataset or feed is imported until its license and terms have been reviewed for collection, storage, normalization, display, redistribution, attribution, territory and retention. A public endpoint is not, by itself, permission to build a reusable commercial catalog from its contents.

### 3. Preserve the source record before mapping

For each provider record, preserve:
- provider/external record ID;
- retrieval timestamp and import/job identity;
- exact raw payload or a protected immutable object reference;
- content hash and payload media/schema type;
- provider version/ETag/cursor where supplied;
- adapter and mapping versions used for processing.

The existing `evidence.source_record` is the initial provenance anchor. If payload size, access restrictions or licensing make direct JSON storage unsuitable, store the raw object privately and retain its stable object key, hash, media type and access policy in the record.

A new retrieval creates a new source-record version. It must not overwrite the prior payload. Duplicate delivery of the same provider version/content hash is idempotent; a changed payload creates a new observation.

### 4. Separate import jobs, source records and staged catalog proposals

The WP-05 schema should introduce distinct records rather than overloading canonical entities:

- **Provider configuration:** source reference, adapter version, mapping version, allowed markets, usage policy and secret reference.
- **Import job:** requested scope, source cursor/window, start/end, state, counters, correlation ID and retry metadata.
- **Import record:** one external source record processed by one job, with idempotency key and processing outcome.
- **Staged catalog candidate:** normalized provider representation that has not yet been accepted as canonical.
- **Field proposal:** proposed canonical attribute/value, original provider value/unit, normalized value/unit, source-record reference, mapping version and transformation notes.
- **Reconciliation case and decision:** candidate canonical matches, field conflicts, steward decision, rationale and immutable history.
- **Field provenance:** the accepted source-record and steward-decision lineage for a canonical field/version.

Use foreign keys and typed relationships where stable canonical entity IDs exist. JSON is appropriate for variable provider payloads and adapter-specific metadata, but not as a replacement for queryable canonical relationships or field-level lineage.

### 5. Matching must be explainable and conservative

Provider entity matching should proceed in ordered stages:
1. exact provider ID already linked to a canonical entity;
2. exact trusted manufacturer/model/generation codes under the provider's documented namespace;
3. deterministic composite identifiers with market and year context;
4. candidate generation from normalized names, aliases and specifications;
5. steward review for ambiguity or conflicting signals.

Fuzzy similarity may rank candidates. It must not silently merge canonical catalog entities. Similar names can refer to different trims, generations, regional variants or unrelated brands.

An import record may be:
- `new_candidate`;
- `matched_candidate`;
- `needs_review`;
- `conflict`;
- `rejected`;
- `accepted`;
- `superseded`.

The exact persisted state machine will be specified with the migration. Every transition must have an actor or system identity, reason, time and source linkage.

### 6. Reconciliation is field-level and preserves disagreement

A source may agree with a canonical entity on some fields and conflict on others. Reconciliation therefore cannot be only a whole-record accept/reject operation.

For each proposed field, retain:
- canonical entity and field/attribute code;
- existing canonical value/version, if any;
- proposed normalized value and unit;
- original provider value and unit;
- source record, provider and retrieval time;
- mapping/normalization version;
- match/reconciliation state;
- steward decision and rationale.

Do not resolve conflicts by “last write wins”, provider order, popularity or an opaque trust score. Provider reliability can inform review ordering, but any source-priority rule must be explicit, documented and limited to a named field/market. The platform must retain conflicting observations even when one value is selected for canonical use.

A correction creates a new canonical field version/provenance decision. It does not erase the prior provider observations or rewrite what DOC01 previously accepted.

### 7. Units and market context are preserved

Provider values must be normalized to canonical units only through versioned, tested mappings.

Retain original value/unit and normalized value/unit. Do not convert missing values to zero, infer absent equipment, or treat a market-specific trim as globally identical.

Every market specification is scoped to a jurisdiction and model year. Alias, terminology and configuration differences should be represented with market/language context instead of global string substitutions.

### 8. Catalog facts do not become vehicle assertions

This import workflow populates reusable descriptions of possible vehicles and their market variants.

It must not:
- establish the actual configuration of a physical vehicle;
- verify a VIN, registration or chassis number;
- establish ownership, registration, custody or selling authority;
- convert seller statements into verified facts;
- attach provider confidence to a vehicle-specific assertion without a separate evidence and assessment process.

Vehicle-specific claims and observations remain in the evidence/provenance domain, tied to a physical vehicle and their own source/evidence/verification scope.

### 9. Imports are idempotent, observable and safely replayable

Each import job needs a stable idempotency scope, such as provider + requested scope/window + provider cursor/version. Each imported record needs a stable provider record identity and content/mapping version.

The worker must support:
- retrying transient fetch/parse failures;
- resuming from a recorded provider cursor;
- replaying a source record under a new mapping version without refetching the provider;
- dead-lettering persistent invalid records for review;
- reconciling records whose canonical match changed;
- safe cancellation and observable partial completion.

A retry must not create duplicate canonical entities, duplicate accepted field values or repeated side effects.

Canonical writes and the durable event/outbox record must commit atomically once WP-07 is implemented. Until then, imports should remain an operator-invoked, bounded process and must not introduce fire-and-forget network effects into request handlers.

### 10. Keep the architecture proportionate

Use PostgreSQL tables and indexes for provider records, staged proposals, reconciliation queues and canonical lineage. Use the existing modular monolith and add a worker process when durable background execution is ready.

Do not introduce a graph database, separate microservice per provider, generic ETL platform or machine-learning entity resolver for the first catalog import. Use typed relational relationships and explicit adapter interfaces first.

## Consequences

Positive:
- Imported facts remain traceable to their original provider record and mapping.
- Conflicting descriptions can coexist without corrupting canonical catalog entities.
- Steward decisions are attributable and reversible through new decisions, not destructive rewriting.
- Provider payloads can be replayed under corrected mappings.
- Market and unit differences are explicit.
- Catalog ingestion remains separate from vehicle-specific assertions and legal/commercial authority.

Costs and remaining work:
- WP-05 requires migrations for provider configuration, import jobs/records, staged proposals, reconciliation cases and accepted field provenance.
- Source licensing and allowed-use rules require review before choosing initial datasets.
- The existing `evidence.source_record` is a provenance foundation, not a complete catalog import subsystem.
- The first provider should be selected by coverage, legal terms, update quality, stable identifiers, market relevance and integration cost—not brand recognition alone.
- The first ingestion may intentionally cover only a narrow set of manufacturers/models/markets.

## Required tests

- Replaying the same provider record/version is idempotent.
- A changed provider payload creates a new immutable source record.
- Reprocessing an existing source record under a new mapping version does not refetch or overwrite the raw payload.
- Unknown or ambiguous model/generation candidates are held for steward review.
- Conflicting provider fields remain attributable and are not silently overwritten.
- A steward can accept, reject or link a proposal with a reason and immutable decision history.
- Accepted field provenance references the exact source-record and mapping version.
- Unit normalization preserves original values and rejects dimension mismatches.
- Provider import cannot create vehicle-specific verified assertions or change ownership/authority.
- Failed jobs can resume/retry without duplicate canonical writes.
- Expired or prohibited provider usage policies block further collection/display according to their terms.
