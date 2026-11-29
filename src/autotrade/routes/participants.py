from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from psycopg import Connection
from psycopg.errors import CheckViolation, ExclusionViolation, ForeignKeyViolation, UniqueViolation

from autotrade.auth import (
    Actor,
    assert_organization_permission,
    get_current_actor,
    require_organization_permission,
)
from autotrade.db import get_connection
from autotrade.events import record_event
from autotrade.schemas import (
    MembershipInvitationCreate,
    MembershipRevoke,
    OrganizationCreate,
)

router = APIRouter(tags=["participants"])

OWNER_ROLE_CODES = (
    "organization:manage_members",
    "inventory:manage",
    "offers:manage",
    "communication:manage",
    "transactions:manage",
)


def _insert_organization_role_grants(
    connection: Connection,
    *,
    person_id: UUID,
    organization_id: UUID,
    role_codes: list[str] | tuple[str, ...],
    granted_by: UUID,
    valid_from: datetime,
) -> None:
    for role_code in sorted(set(role_codes)):
        connection.execute(
            """
            INSERT INTO participants.role_grant
                (participant_id, role_code, scope_type, scope_id,
                 valid_during, granted_by)
            VALUES (%s, %s, 'organization', %s, tstzrange(%s, NULL, '[)'), %s)
            """,
            (person_id, role_code, organization_id, valid_from, granted_by),
        )


@router.post("/organizations", status_code=status.HTTP_201_CREATED)
def create_organization(
    body: OrganizationCreate,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    organization_id = uuid4()
    now = datetime.now(timezone.utc)

    actor_record = connection.execute(
        "SELECT participant_kind FROM participants.participant WHERE entity_id = %s",
        (actor.participant_id,),
    ).fetchone()
    if actor_record is None or actor_record["participant_kind"] != "person":
        raise HTTPException(status_code=403, detail="Only a person participant can create an organization.")

    try:
        with connection.transaction():
            connection.execute(
                "INSERT INTO core.entity (entity_id, entity_type_code) VALUES (%s, 'participant')",
                (organization_id,),
            )
            connection.execute(
                """
                INSERT INTO participants.participant (entity_id, participant_kind, display_name)
                VALUES (%s, 'organization', %s)
                """,
                (organization_id, body.display_name.strip()),
            )
            invitation = connection.execute(
                """
                INSERT INTO participants.organization_membership_invitation
                    (organization_id, invited_person_id, requested_role_codes,
                     invitation_status, valid_during, invited_by, accepted_at)
                VALUES (%s, %s, %s, 'accepted', tstzrange(%s, NULL, '[)'), %s, %s)
                RETURNING invitation_id
                """,
                (organization_id, actor.participant_id, list(OWNER_ROLE_CODES), now, actor.participant_id, now),
            ).fetchone()
            connection.execute(
                """
                INSERT INTO participants.organization_membership
                    (organization_id, person_id, invitation_id, membership_status,
                     valid_during, accepted_at)
                VALUES (%s, %s, %s, 'active', tstzrange(%s, NULL, '[)'), %s)
                """,
                (organization_id, actor.participant_id, invitation["invitation_id"], now, now),
            )
            _insert_organization_role_grants(
                connection,
                person_id=UUID(actor.participant_id),
                organization_id=organization_id,
                role_codes=OWNER_ROLE_CODES,
                granted_by=UUID(actor.participant_id),
                valid_from=now,
            )
            record_event(
                connection,
                event_type="participants.organization.created",
                aggregate_type="participant",
                aggregate_id=organization_id,
                actor_id=UUID(actor.participant_id),
                payload={
                    "organization_id": str(organization_id),
                    "created_by": actor.participant_id,
                    "founder_membership_id": "created",
                },
            )
    except (CheckViolation, ForeignKeyViolation) as exc:
        raise HTTPException(status_code=422, detail="Organization setup violates participant invariants.") from exc

    return {
        "organization_id": str(organization_id),
        "display_name": body.display_name.strip(),
        "membership_status": "active",
        "role_codes": list(OWNER_ROLE_CODES),
    }


@router.get("/organizations")
def list_my_organizations(
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> list[dict]:
    return connection.execute(
        """
        SELECT organization.entity_id AS organization_id,
               organization.display_name,
               membership.membership_id,
               membership.valid_during::text AS membership_valid_during,
               ARRAY(
                   SELECT grant_record.role_code
                     FROM participants.role_grant grant_record
                    WHERE grant_record.participant_id = membership.person_id
                      AND grant_record.scope_type = 'organization'
                      AND grant_record.scope_id = membership.organization_id
                      AND grant_record.revoked_at IS NULL
                      AND grant_record.valid_during @> clock_timestamp()
                    ORDER BY grant_record.role_code
               ) AS role_codes
          FROM participants.organization_membership membership
          JOIN participants.participant organization
            ON organization.entity_id = membership.organization_id
         WHERE membership.person_id = %s
           AND membership.membership_status = 'active'
           AND membership.valid_during @> clock_timestamp()
         ORDER BY lower(organization.display_name)
        """,
        (actor.participant_id,),
    ).fetchall()


@router.post(
    "/organizations/{organization_id}/membership-invitations",
    status_code=status.HTTP_201_CREATED,
)
def invite_organization_member(
    organization_id: UUID,
    body: MembershipInvitationCreate,
    actor: Annotated[
        Actor,
        Depends(require_organization_permission("organization:manage_members")),
    ],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    if body.person_id == UUID(actor.participant_id):
        raise HTTPException(status_code=422, detail="You cannot invite yourself to grant additional permissions.")

    target = connection.execute(
        "SELECT participant_kind FROM participants.participant WHERE entity_id = %s",
        (body.person_id,),
    ).fetchone()
    if target is None:
        raise HTTPException(status_code=404, detail="Person participant not found.")
    if target["participant_kind"] != "person":
        raise HTTPException(status_code=422, detail="Organization membership can only be granted to a person.")

    invitation_id = uuid4()
    try:
        with connection.transaction():
            organization = connection.execute(
                """
                SELECT participant_kind
                  FROM participants.participant
                 WHERE entity_id = %s
                 FOR UPDATE
                """,
                (organization_id,),
            ).fetchone()
            if organization is None or organization["participant_kind"] != "organization":
                raise HTTPException(status_code=404, detail="Organization not found.")
            assert_organization_permission(
                connection, actor, organization_id, "organization:manage_members"
            )

            active_membership = connection.execute(
                """
                SELECT 1
                  FROM participants.organization_membership
                 WHERE organization_id = %s
                   AND person_id = %s
                   AND membership_status = 'active'
                """,
                (organization_id, body.person_id),
            ).fetchone()
            if active_membership:
                raise HTTPException(status_code=409, detail="This person is already an active organization member.")

            pending_invitation = connection.execute(
                """
                SELECT 1
                  FROM participants.organization_membership_invitation
                 WHERE organization_id = %s
                   AND invited_person_id = %s
                   AND invitation_status = 'pending'
                   AND valid_during @> clock_timestamp()
                """,
                (organization_id, body.person_id),
            ).fetchone()
            if pending_invitation:
                raise HTTPException(status_code=409, detail="A valid invitation already exists for this person.")

            connection.execute(
                """
                INSERT INTO participants.organization_membership_invitation
                    (invitation_id, organization_id, invited_person_id, requested_role_codes,
                     invitation_status, valid_during, invited_by)
                VALUES (%s, %s, %s, %s, 'pending', tstzrange(%s, %s, '[)'), %s)
                """,
                (
                    invitation_id,
                    organization_id,
                    body.person_id,
                    body.role_codes,
                    body.valid_from,
                    body.valid_until,
                    actor.participant_id,
                ),
            )
            record_event(
                connection,
                event_type="participants.organization_membership.invited",
                aggregate_type="participant",
                aggregate_id=organization_id,
                actor_id=UUID(actor.participant_id),
                payload={
                    "invitation_id": str(invitation_id),
                    "invited_person_id": str(body.person_id),
                    "role_codes": body.role_codes,
                },
            )
    except (CheckViolation, ForeignKeyViolation) as exc:
        raise HTTPException(status_code=422, detail="The invitation violates membership invariants.") from exc
    except (ExclusionViolation, UniqueViolation) as exc:
        raise HTTPException(status_code=409, detail="An active invitation, grant or membership already exists.") from exc

    return {
        "invitation_id": str(invitation_id),
        "organization_id": str(organization_id),
        "invited_person_id": str(body.person_id),
        "invitation_status": "pending",
        "role_codes": body.role_codes,
        "valid_until": body.valid_until,
    }


@router.post("/membership-invitations/{invitation_id}/accept")
def accept_membership_invitation(
    invitation_id: UUID,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    now = datetime.now(timezone.utc)
    expired = False
    result: dict | None = None

    with connection.transaction():
        invitation_reference = connection.execute(
            """
            SELECT organization_id
              FROM participants.organization_membership_invitation
             WHERE invitation_id = %s
            """,
            (invitation_id,),
        ).fetchone()
        if invitation_reference is None:
            raise HTTPException(status_code=404, detail="Membership invitation not found.")

        organization = connection.execute(
            """
            SELECT participant_kind
              FROM participants.participant
             WHERE entity_id = %s
             FOR UPDATE
            """,
            (invitation_reference["organization_id"],),
        ).fetchone()
        if organization is None or organization["participant_kind"] != "organization":
            raise HTTPException(status_code=404, detail="Organization not found.")

        invitation = connection.execute(
            """
            SELECT invitation_id, organization_id, invited_person_id, requested_role_codes,
                   invitation_status, valid_during, invited_by
              FROM participants.organization_membership_invitation
             WHERE invitation_id = %s
             FOR UPDATE
            """,
            (invitation_id,),
        ).fetchone()
        if invitation is None:
            raise HTTPException(status_code=404, detail="Membership invitation not found.")
        if str(invitation["invited_person_id"]) != actor.participant_id:
            raise HTTPException(status_code=403, detail="Only the invited person can accept this invitation.")
        if invitation["invitation_status"] != "pending":
            raise HTTPException(status_code=409, detail="This invitation is no longer pending.")

        if now not in invitation["valid_during"]:
            connection.execute(
                """
                UPDATE participants.organization_membership_invitation
                   SET invitation_status = 'expired'
                 WHERE invitation_id = %s
                """,
                (invitation_id,),
            )
            record_event(
                connection,
                event_type="participants.organization_membership.invitation_expired",
                aggregate_type="participant",
                aggregate_id=invitation["organization_id"],
                actor_id=UUID(actor.participant_id),
                payload={"invitation_id": str(invitation_id)},
            )
            expired = True
        else:
            connection.execute(
                """
                UPDATE participants.organization_membership_invitation
                   SET invitation_status = 'accepted', accepted_at = %s
                 WHERE invitation_id = %s
                """,
                (now, invitation_id),
            )
            membership_id = uuid4()
            connection.execute(
                """
                INSERT INTO participants.organization_membership
                    (membership_id, organization_id, person_id, invitation_id,
                     membership_status, valid_during, accepted_at)
                VALUES (%s, %s, %s, %s, 'active', tstzrange(%s, NULL, '[)'), %s)
                """,
                (
                    membership_id,
                    invitation["organization_id"],
                    invitation["invited_person_id"],
                    invitation_id,
                    now,
                    now,
                ),
            )
            _insert_organization_role_grants(
                connection,
                person_id=UUID(actor.participant_id),
                organization_id=invitation["organization_id"],
                role_codes=invitation["requested_role_codes"],
                granted_by=invitation["invited_by"],
                valid_from=now,
            )
            record_event(
                connection,
                event_type="participants.organization_membership.accepted",
                aggregate_type="participant",
                aggregate_id=invitation["organization_id"],
                actor_id=UUID(actor.participant_id),
                payload={
                    "invitation_id": str(invitation_id),
                    "membership_id": str(membership_id),
                    "person_id": actor.participant_id,
                    "role_codes": invitation["requested_role_codes"],
                },
            )
            result = {
                "membership_id": str(membership_id),
                "organization_id": str(invitation["organization_id"]),
                "membership_status": "active",
                "role_codes": invitation["requested_role_codes"],
            }

    if expired:
        return JSONResponse(status_code=410, content={"detail": "This membership invitation has expired."})
    assert result is not None
    return result


@router.get("/organizations/{organization_id}/memberships")
def list_organization_memberships(
    organization_id: UUID,
    actor: Annotated[
        Actor,
        Depends(require_organization_permission("organization:manage_members")),
    ],
    connection: Annotated[Connection, Depends(get_connection)],
) -> list[dict]:
    return connection.execute(
        """
        SELECT membership.membership_id,
               membership.person_id,
               person.display_name AS person_name,
               membership.membership_status,
               membership.valid_during::text AS valid_during,
               membership.accepted_at,
               membership.revoked_at,
               ARRAY(
                   SELECT grant_record.role_code
                     FROM participants.role_grant grant_record
                    WHERE grant_record.participant_id = membership.person_id
                      AND grant_record.scope_type = 'organization'
                      AND grant_record.scope_id = membership.organization_id
                      AND grant_record.revoked_at IS NULL
                      AND grant_record.valid_during @> clock_timestamp()
                    ORDER BY grant_record.role_code
               ) AS role_codes
          FROM participants.organization_membership membership
          JOIN participants.participant person
            ON person.entity_id = membership.person_id
         WHERE membership.organization_id = %s
         ORDER BY membership.accepted_at
        """,
        (organization_id,),
    ).fetchall()


@router.post("/organizations/{organization_id}/memberships/{membership_id}/revoke")
def revoke_organization_membership(
    organization_id: UUID,
    membership_id: UUID,
    body: MembershipRevoke,
    actor: Annotated[
        Actor,
        Depends(require_organization_permission("organization:manage_members")),
    ],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    now = datetime.now(timezone.utc)

    with connection.transaction():
        organization = connection.execute(
            """
            SELECT participant_kind
              FROM participants.participant
             WHERE entity_id = %s
             FOR UPDATE
            """,
            (organization_id,),
        ).fetchone()
        if organization is None or organization["participant_kind"] != "organization":
            raise HTTPException(status_code=404, detail="Organization not found.")
        assert_organization_permission(
            connection, actor, organization_id, "organization:manage_members"
        )

        membership = connection.execute(
            """
            SELECT membership_id, person_id, membership_status, valid_during
              FROM participants.organization_membership
             WHERE membership_id = %s
               AND organization_id = %s
             FOR UPDATE
            """,
            (membership_id, organization_id),
        ).fetchone()
        if membership is None:
            raise HTTPException(status_code=404, detail="Organization membership not found.")
        if membership["membership_status"] != "active":
            raise HTTPException(status_code=409, detail="Only active memberships can be revoked.")

        target_admin = connection.execute(
            """
            SELECT 1
              FROM participants.role_grant
             WHERE participant_id = %s
               AND scope_type = 'organization'
               AND scope_id = %s
               AND role_code = 'organization:manage_members'
               AND revoked_at IS NULL
               AND valid_during @> clock_timestamp()
            """,
            (membership["person_id"], organization_id),
        ).fetchone()
        if target_admin:
            remaining_admins = connection.execute(
                """
                SELECT count(DISTINCT membership.person_id) AS total
                  FROM participants.organization_membership membership
                  JOIN participants.role_grant grant_record
                    ON grant_record.participant_id = membership.person_id
                   AND grant_record.scope_type = 'organization'
                   AND grant_record.scope_id = membership.organization_id
                   AND grant_record.role_code = 'organization:manage_members'
                 WHERE membership.organization_id = %s
                   AND membership.membership_status = 'active'
                   AND membership.valid_during @> clock_timestamp()
                   AND grant_record.revoked_at IS NULL
                   AND grant_record.valid_during @> clock_timestamp()
                   AND membership.person_id <> %s
                """,
                (organization_id, membership["person_id"]),
            ).fetchone()["total"]
            if remaining_admins < 1:
                raise HTTPException(status_code=409, detail="The last organization administrator cannot be removed.")

        connection.execute(
            """
            UPDATE participants.organization_membership
               SET membership_status = 'revoked',
                   valid_during = tstzrange(lower(valid_during), %s, '[)'),
                   revoked_at = %s,
                   revoked_by = %s,
                   revocation_reason = %s
             WHERE membership_id = %s
            """,
            (now, now, actor.participant_id, body.reason, membership_id),
        )
        revoked_invitations = connection.execute(
            """
            UPDATE participants.organization_membership_invitation
               SET invitation_status = 'revoked',
                   revoked_at = %s,
                   revoked_by = %s,
                   revocation_reason = %s
             WHERE organization_id = %s
               AND invited_by = %s
               AND invitation_status = 'pending'
            RETURNING invitation_id
            """,
            (now, actor.participant_id, body.reason, organization_id, membership["person_id"]),
        ).fetchall()
        record_event(
            connection,
            event_type="participants.organization_membership.revoked",
            aggregate_type="participant",
            aggregate_id=organization_id,
            actor_id=UUID(actor.participant_id),
            payload={
                "membership_id": str(membership_id),
                "person_id": str(membership["person_id"]),
                "reason": body.reason,
                "revoked_pending_invitations": [str(row["invitation_id"]) for row in revoked_invitations],
            },
        )

    return {
        "membership_id": str(membership_id),
        "membership_status": "revoked",
        "revoked_at": now.isoformat(),
    }
