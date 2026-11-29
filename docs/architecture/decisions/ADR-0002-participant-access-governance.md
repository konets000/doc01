# ADR-0002: Participant access, organization membership and scoped grants

- **Status:** Accepted for the initial DOC01 access-control implementation
- **Date:** 2026-11-29
- **Scope:** Participant authentication, organization membership and application authorization

## Context

The initial API authenticated an issuer/subject pair against `participants.identity_binding`, then copied a `roles` array from the access token into the request actor. This made the token itself the source of application privileges. It also had no first-class organization membership, invitation acceptance, role scope or revocation model.

DOC01 needs to distinguish:
- a person authenticating to the platform;
- an organization that participates commercially;
- a person's membership in an organization;
- a platform-level privilege;
- an organization-scoped permission;
- the separate legal/commercial authority to act for a vehicle owner.

Authentication answers **who is this subject?** Authorization answers **what may this participant do, in which scope, and at what time?**

## Decision

### 1. Authentication identity is not application permission

OIDC issuer/subject pairs map to a DOC01 participant through `participants.identity_binding`. The application validates signature, issuer, audience and token lifetime. It does not treat a token's generic `roles` claim as authoritative DOC01 permission.

Platform roles are loaded from `participants.role_grant` on each authenticated request. The initial supported platform roles are:
- `platform:verify`
- `platform:manage_participants`
- `platform:catalog_admin`
- `platform:moderate`

This keeps revocation effective without waiting for an already-issued access token to expire. Provider-specific claims may later be mapped through an explicitly trusted identity-provider contract, but the resulting grant must still be represented in DOC01's authorization model.

### 2. Organization membership is explicit and person-based

An organization is a `participants.participant` with `participant_kind='organization'`. An authenticated user who is a person can create an organization and becomes its founder through an accepted initial membership.

A membership invitation identifies:
- the organization;
- the invited person;
- requested organization-scoped role codes;
- the inviter;
- a validity interval;
- invitation state and acceptance/revocation timestamps.

Only the invited authenticated person can accept it. Merely knowing an invitation ID is insufficient. An organization membership is created only after acceptance, and role grants are issued in the same transaction.

The first implementation accepts a known DOC01 `person_id`; delivery of invitation email/notification and account discovery are separate integration work.

### 3. Role grants are explicit, scoped and time-bounded

`participants.role_grant` records a person, role code, scope type, optional organization scope, validity interval and grantor. Organization-scoped grants require an active membership for the same person and organization. Platform and organization role namespaces are constrained by the database.

Initial organization permissions:
- `organization:manage_members`
- `inventory:manage`
- `offers:manage`
- `communication:manage`
- `transactions:manage`

Authorization checks require both an active membership and a current matching grant. A grant without a live membership does not authorize an organization action.

### 4. Revocation is immediate and cascading

Revoking a membership records the actor, reason and timestamp, closes the membership's valid-time period, revokes every organization-scoped role grant and revokes outstanding pending invitations created by that member. A database trigger revokes grants whenever membership state changes to revoked, so the invariant is not dependent on one HTTP path.

The last active organization administrator cannot be removed through the membership-revocation endpoint. A separate audited platform recovery procedure is needed for account loss or governance deadlock.

### 5. Founding an organization is a constrained self-bootstrap

A person can create a new organization and receive founder permissions for that newly created organization in the same database transaction. This does not allow that person to grant themselves authority over an existing organization or another participant's vehicle. All other organization grants require an invitation and acceptance flow.

### 6. Production platform bootstrap is an operational privilege

The development actor utility can create local person participants and persisted platform grants only when development authentication is enabled. It must refuse to operate in production.

The initial production platform administrator must be provisioned through a controlled deployment/operator procedure with two-person review and audit evidence. There is deliberately no public endpoint that allows a user to grant themselves platform roles. A dedicated audited platform-role administration workflow is follow-up work.

## Consequences

Positive:
- DOC01, not a token claim, is the authority for current application privileges.
- Platform and organization privileges are separately scoped.
- Organization membership requires acceptance by the intended person.
- Membership revocation automatically removes effective scoped roles.
- Access checks can be tested against expiry and revocation without minting a new external token.

Costs and remaining work:
- Current authentication requests query the database for effective platform roles; caching may be considered only with a revocation strategy.
- The initial membership API uses an existing participant ID and does not provide email invitation delivery.
- Platform-role administration and break-glass recovery are not yet exposed as production workflows.
- Selling authorization for a specific vehicle remains a separate mandate/evidence workflow. Organization membership alone must never imply ownership or vehicle-selling authority.
- This ADR does not replace the separate audit requirements for passport resource authorization, evidence review or catalog governance.

## Required tests

- JWT role claims do not confer privileges absent a DOC01 role grant.
- A platform grant is effective only during its validity and before revocation.
- Only the invited person can accept an invitation.
- Membership grants activate only after acceptance.
- Organization permissions require both active membership and a matching current scoped role.
- Revocation removes scoped permissions and pending invitations.
- The last organization administrator cannot be removed through the normal endpoint.
- Non-person participants cannot accept person membership or receive application roles.
