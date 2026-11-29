from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from psycopg import Connection

from autotrade.auth import Actor

PassportAccessLevel = Literal[
    "platform",
    "verified_owner",
    "authorized_agent",
    "inventory_operator",
    "contributor",
]


@dataclass(frozen=True)
class PassportAccess:
    level: PassportAccessLevel
    participant_scope_id: UUID | None = None

    @property
    def can_view_all_assertions(self) -> bool:
        return self.level in {
            "platform",
            "verified_owner",
            "authorized_agent",
            "inventory_operator",
        }

    @property
    def can_view_ownership(self) -> bool:
        return self.level in {"platform", "verified_owner"}

    @property
    def can_view_all_ownership(self) -> bool:
        return self.level == "platform"

    @property
    def can_view_source_names(self) -> bool:
        return self.level in {
            "platform",
            "verified_owner",
            "authorized_agent",
            "inventory_operator",
        }


def resolve_vehicle_passport_access(
    connection: Connection,
    actor: Actor,
    *,
    vehicle_id: UUID,
) -> PassportAccess:
    """Resolve current, scoped permission for a vehicle passport.

    Historical rows, unverified ownership claims, expired mandates, revoked
    grants and closed inventory positions do not grant current access.
    """
    canonical = connection.execute(
        """
        SELECT identity.resolve_canonical_vehicle_id(%s) AS canonical_vehicle_id
          FROM identity.vehicle_unit
         WHERE entity_id = %s
        """,
        (vehicle_id, vehicle_id),
    ).fetchone()
    if canonical is None:
        raise HTTPException(status_code=404, detail="Physical vehicle not found.")
    vehicle_id = canonical["canonical_vehicle_id"]

    if {"platform:verify", "platform:manage_participants"}.intersection(actor.roles):
        return PassportAccess(level="platform")

    owner = connection.execute(
        """
        SELECT interest.participant_id
          FROM ownership.ownership_interest interest
         WHERE interest.vehicle_id = ANY(identity.vehicle_alias_ids(%s))
           AND interest.epistemic_status = 'verified'
           AND interest.valid_during @> clock_timestamp()
           AND interest.recorded_during @> clock_timestamp()
           AND (
                interest.participant_id = %s
                OR EXISTS (
                    SELECT 1
                      FROM participants.organization_membership membership
                      JOIN participants.role_grant grant_record
                        ON grant_record.participant_id = membership.person_id
                       AND grant_record.scope_type = 'organization'
                       AND grant_record.scope_id = membership.organization_id
                     WHERE membership.organization_id = interest.participant_id
                       AND membership.person_id = %s
                       AND membership.membership_status = 'active'
                       AND membership.valid_during @> clock_timestamp()
                       AND grant_record.role_code IN (
                           'organization:manage_members', 'transactions:manage'
                       )
                       AND grant_record.revoked_at IS NULL
                       AND grant_record.valid_during @> clock_timestamp()
                )
           )
         ORDER BY interest.created_at DESC
         LIMIT 1
        """,
        (vehicle_id, actor.participant_id, actor.participant_id),
    ).fetchone()
    if owner is not None:
        return PassportAccess(level="verified_owner", participant_scope_id=owner["participant_id"])

    position = connection.execute(
        """
        SELECT inv_position.participant_id
          FROM inventory.inventory_position inv_position
          JOIN ownership.selling_authorization authz
            ON authz.authorization_id = inv_position.authorization_id
           AND authz.vehicle_id = inv_position.vehicle_id
         WHERE inv_position.vehicle_id = ANY(identity.vehicle_alias_ids(%s))
           AND inv_position.position_status = 'open'
           AND authz.authorized_party_id = inv_position.participant_id
           AND authz.authorization_status = 'active'
           AND authz.permissions @> ARRAY['advertise']::TEXT[]
           AND authz.valid_during @> clock_timestamp()
           AND EXISTS (
               SELECT 1
                 FROM ownership.selling_authorization_consent consent
                WHERE consent.authorization_id = authz.authorization_id
                  AND consent.decision = 'accepted'
                  AND consent.principal_party_id = authz.principal_party_id
                  AND consent.authorized_party_id = authz.authorized_party_id
                  AND consent.permissions = authz.permissions
                  AND consent.exclusive = authz.exclusive
                  AND consent.valid_during = authz.valid_during
           )
           AND EXISTS (
               SELECT 1
                 FROM inventory.availability_period availability
                WHERE availability.inventory_position_id = inv_position.entity_id
                  AND availability.availability_status = 'available'
                  AND availability.valid_during @> clock_timestamp()
           )
           AND (
                inv_position.participant_id = %s
                OR EXISTS (
                    SELECT 1
                      FROM participants.organization_membership membership
                      JOIN participants.role_grant grant_record
                        ON grant_record.participant_id = membership.person_id
                       AND grant_record.scope_type = 'organization'
                       AND grant_record.scope_id = membership.organization_id
                     WHERE membership.organization_id = inv_position.participant_id
                       AND membership.person_id = %s
                       AND membership.membership_status = 'active'
                       AND membership.valid_during @> clock_timestamp()
                       AND grant_record.role_code = 'inventory:manage'
                       AND grant_record.revoked_at IS NULL
                       AND grant_record.valid_during @> clock_timestamp()
                )
           )
         ORDER BY inv_position.opened_at DESC
         LIMIT 1
        """,
        (vehicle_id, actor.participant_id, actor.participant_id),
    ).fetchone()
    if position is not None:
        return PassportAccess(
            level="inventory_operator",
            participant_scope_id=position["participant_id"],
        )

    mandate = connection.execute(
        """
        SELECT authz.authorized_party_id
          FROM ownership.selling_authorization authz
         WHERE authz.vehicle_id = ANY(identity.vehicle_alias_ids(%s))
           AND authz.authorization_status = 'active'
           AND authz.valid_during @> clock_timestamp()
           AND authz.permissions && ARRAY[
               'advertise', 'negotiate', 'accept_offer', 'sign_agreement', 'manage_handover'
           ]::TEXT[]
           AND EXISTS (
                SELECT 1
                  FROM ownership.selling_authorization_consent consent
                 WHERE consent.authorization_id = authz.authorization_id
                   AND consent.decision = 'accepted'
                   AND consent.principal_party_id = authz.principal_party_id
                   AND consent.authorized_party_id = authz.authorized_party_id
                   AND consent.permissions = authz.permissions
                   AND consent.exclusive = authz.exclusive
                   AND consent.valid_during = authz.valid_during
           )
           AND (
                authz.authorized_party_id = %s
                OR (
                    EXISTS (
                        SELECT 1
                          FROM participants.organization_membership membership
                         WHERE membership.organization_id = authz.authorized_party_id
                           AND membership.person_id = %s
                           AND membership.membership_status = 'active'
                           AND membership.valid_during @> clock_timestamp()
                    )
                    AND (
                        (
                            'advertise' = ANY(authz.permissions)
                            AND EXISTS (
                                SELECT 1
                                  FROM participants.role_grant grant_record
                                 WHERE grant_record.participant_id = %s
                                   AND grant_record.scope_type = 'organization'
                                   AND grant_record.scope_id = authz.authorized_party_id
                                   AND grant_record.role_code IN ('inventory:manage', 'offers:manage')
                                   AND grant_record.revoked_at IS NULL
                                   AND grant_record.valid_during @> clock_timestamp()
                            )
                        )
                        OR (
                            'negotiate' = ANY(authz.permissions)
                            AND EXISTS (
                                SELECT 1
                                  FROM participants.role_grant grant_record
                                 WHERE grant_record.participant_id = %s
                                   AND grant_record.scope_type = 'organization'
                                   AND grant_record.scope_id = authz.authorized_party_id
                                   AND grant_record.role_code IN ('offers:manage', 'communication:manage')
                                   AND grant_record.revoked_at IS NULL
                                   AND grant_record.valid_during @> clock_timestamp()
                            )
                        )
                        OR (
                            authz.permissions && ARRAY['accept_offer', 'sign_agreement', 'manage_handover']::TEXT[]
                            AND EXISTS (
                                SELECT 1
                                  FROM participants.role_grant grant_record
                                 WHERE grant_record.participant_id = %s
                                   AND grant_record.scope_type = 'organization'
                                   AND grant_record.scope_id = authz.authorized_party_id
                                   AND grant_record.role_code = 'transactions:manage'
                                   AND grant_record.revoked_at IS NULL
                                   AND grant_record.valid_during @> clock_timestamp()
                            )
                        )
                    )
                )
           )
         ORDER BY authz.created_at DESC
         LIMIT 1
        """,
        (
            vehicle_id,
            actor.participant_id,
            actor.participant_id,
            actor.participant_id,
            actor.participant_id,
            actor.participant_id,
        ),
    ).fetchone()
    if mandate is not None:
        return PassportAccess(
            level="authorized_agent",
            participant_scope_id=mandate["authorized_party_id"],
        )

    contributor = connection.execute(
        """
        SELECT access_grant_id
          FROM identity.vehicle_access_grant
         WHERE vehicle_id = ANY(identity.vehicle_alias_ids(%s))
           AND participant_id = %s
           AND access_level = 'contributor'
           AND access_status = 'active'
           AND valid_during @> clock_timestamp()
         LIMIT 1
        """,
        (vehicle_id, actor.participant_id),
    ).fetchone()
    if contributor is not None:
        return PassportAccess(level="contributor", participant_scope_id=UUID(actor.participant_id))

    raise HTTPException(
        status_code=403,
        detail="You do not have a current relationship that permits access to this vehicle passport.",
    )
