# ADR-0003: Current-state vehicle passport access and privacy projections

- **Status:** Accepted for the initial vehicle passport API
- **Date:** 2026-11-29
- **Scope:** Authenticated vehicle passport reads and access auditing

## Context

The initial passport endpoint granted access when any ownership, selling-authorization or inventory row existed for the requesting participant. It did not consistently check validity, verification, current state or revocation. It also returned assertion values and ownership-participant details without a field-level privacy policy. A vehicle's creator was implicitly treated as a permanent reader.

A physical vehicle can accumulate historical relationships and sensitive claims. Those facts must not make every historical participant a current reader of the complete passport.

## Decision

### 1. Resolve access from current relationships

The passport policy recognizes these levels:

- `platform`: an active platform verification or participant-management grant.
- `verified_owner`: a current verified ownership interest, or a current membership in an organization holding such an interest with a specific governance/transaction permission.
- `inventory_operator`: an open inventory position, available period, active selling authorization and a current direct/organization inventory permission.
- `authorized_agent`: an active, currently valid selling authorization with a relevant commercial permission, direct or through an appropriately scoped organization membership.
- `contributor`: an explicit current vehicle access grant created for the person who submitted the intake.

No access is granted solely by the existence of a row. Time ranges, statuses, revocation and scope are checked on every request.

A vehicle's `created_by` field remains historical attribution; it is no longer an authorization grant. Intake creates a separate `identity.vehicle_access_grant` with a time-bounded contributor scope. Revoking or expiring that grant removes contributor access without changing the vehicle's historical author.

### 2. Separate data projections by access level

- Contributors see only assertions they submitted and configuration/identifier records they submitted.
- Contributors do not see ownership details.
- Verified owners see current claims and only ownership-interest rows for their own participant scope.
- Authorized agents and inventory operators see the operational passport but not ownership-interest details.
- Platform reviewers can inspect the broader current and historical record under their trusted platform role.
- Identifier values are masked for every passport projection. Registration identifiers are omitted outside platform review.
- Only an allowlist of non-sensitive vehicle predicates exposes raw values outside platform review. Unknown/sensitive predicates may appear as metadata but their values are omitted.
- Raw provider payloads, source URLs and artifact bytes are not included in this passport response. They require separate evidence-access authorization and an object-storage security pipeline.

The current implementation does not expose an anonymous/public passport endpoint. Public vehicle presentation should be implemented as a separate projection only after evidence verification, public-disclosure rules and listing publication policies are ready. It must not reuse the authenticated private passport response.

### 3. Audit sensitive reads

Each successful passport access writes an append-only `vehicle.passport.accessed` domain event containing the access level and projection characteristics. It does not include the passport contents or sensitive values.

### 4. Organization access requires both relationship and role

An organization-level ownership or commercial relationship is not automatically inherited by every person who can authenticate. The person needs an active, time-valid membership and the matching scoped role grant. A revoked/expired member loses access immediately because the policy checks database state on each request.

## Consequences

Positive:
- Historical ownership, expired mandates, closed inventory and revoked contributor grants do not independently grant current access.
- Access is explainable through a named policy level.
- Contributors retain the ability to inspect their own intake without gaining access to unrelated participants' data.
- A public projection can be designed independently from private operational records.

Costs and remaining work:
- The initial policy has deliberately narrow role mappings. Additional professional roles (inspectors, workshops, lenders, insurers, transporters) need explicit scopes and tests before being granted passport access.
- Passport reads currently query PostgreSQL for current grants/relationships; no stale permission cache is introduced.
- Full anonymous/public vehicle disclosure remains deferred until its evidence and commercial publication prerequisites are implemented.
- Object-level evidence download authorization, data-retention and access-request workflows remain part of WP-03 and governance work.
- Platform access is privileged and must be limited to trusted operational personnel under the separate platform grant administration procedure.

## Required tests

- A current verified owner receives only the owner projection.
- An unverified or expired ownership row does not grant access.
- An active mandate/inventory relationship grants the appropriate operational projection; revocation or expiry removes it.
- A contributor receives only their own assertions/records, and their revoked or expired contributor grant no longer grants access.
- An unrelated participant receives 403.
- Sensitive predicates and identifiers remain redacted/masked outside platform review.
- Passport reads create an access event without copying the passport payload into the audit log.
