from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg import Connection
from psycopg.errors import CheckViolation, ForeignKeyViolation
from psycopg.types.range import Range

from autotrade.auth import Actor, get_current_actor
from autotrade.db import get_connection
from autotrade.events import record_event
from autotrade.schemas import (
    InventoryAvailabilityTransition,
    InventoryPositionCreate,
    InventoryPositionTransition,
)

router = APIRouter(prefix="/inventory", tags=["inventory"])


def _require_position_operator(position: dict, actor: Actor) -> None:
    if (
        str(position["participant_id"]) != actor.participant_id
        and "platform:moderate" not in actor.roles
    ):
        raise HTTPException(status_code=403, detail="You cannot manage this inventory position.")


def _set_audit_context(connection: Connection, actor_id: str, reason: str) -> None:
    connection.execute(
        "SELECT set_config('doc01.actor_id', %s, TRUE), set_config('doc01.status_reason', %s, TRUE)",
        (actor_id, reason),
    )


@router.post("/positions", status_code=status.HTTP_201_CREATED)
def create_inventory_position(
    body: InventoryPositionCreate,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    position_id = uuid4()

    try:
        with connection.transaction():
            connection.execute(
                "INSERT INTO core.entity (entity_id, entity_type_code) VALUES (%s, 'inventory_position')",
                (position_id,),
            )
            connection.execute(
                """
                INSERT INTO inventory.inventory_position
                    (entity_id, vehicle_id, participant_id, authorization_id,
                     position_type, position_status, created_by)
                VALUES (%s, %s, %s, %s, %s, 'open', %s)
                """,
                (
                    position_id,
                    body.vehicle_id,
                    actor.participant_id,
                    body.authorization_id,
                    body.position_type,
                    actor.participant_id,
                ),
            )
            connection.execute(
                """
                INSERT INTO inventory.availability_period
                    (inventory_position_id, availability_status, valid_during,
                     created_by, transition_reason)
                VALUES (%s, 'available', %s, %s, %s)
                """,
                (
                    position_id,
                    Range(body.available_from, None, "[)"),
                    actor.participant_id,
                    "Initial inventory availability.",
                ),
            )
            record_event(
                connection,
                event_type="inventory.position.opened",
                aggregate_type="inventory_position",
                aggregate_id=position_id,
                actor_id=actor.participant_id,
                payload={
                    "vehicle_id": str(body.vehicle_id),
                    "authorization_id": str(body.authorization_id),
                    "position_type": body.position_type,
                },
            )
    except ForeignKeyViolation as exc:
        raise HTTPException(
            status_code=404,
            detail="The vehicle or selling authorization does not exist.",
        ) from exc
    except CheckViolation as exc:
        raise HTTPException(
            status_code=409,
            detail="Inventory requires an active advertise authorization for this vehicle and participant.",
        ) from exc

    return {
        "inventory_position_id": str(position_id),
        "vehicle_id": str(body.vehicle_id),
        "position_status": "open",
        "availability_status": "available",
    }


@router.get("/positions")
def list_my_inventory_positions(
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
    limit: int = 50,
) -> list[dict]:
    limit = max(1, min(limit, 100))
    return connection.execute(
        """
        SELECT position.entity_id AS inventory_position_id,
               position.vehicle_id,
               position.position_type,
               position.position_status,
               availability.availability_status,
               availability.valid_during::text AS availability_period,
               (
                   position.position_status = 'open'
                   AND authorization.authorization_status = 'active'
                   AND authorization.valid_during @> clock_timestamp()
                   AND authorization.permissions @> ARRAY['advertise']::TEXT[]
                   AND availability.availability_status = 'available'
               ) AS advertising_eligible,
               CASE
                   WHEN position.position_status <> 'open'
                       THEN 'position_' || position.position_status
                   WHEN authorization.authorization_status IS DISTINCT FROM 'active'
                       THEN 'authorization_' || COALESCE(authorization.authorization_status, 'missing')
                   WHEN NOT (authorization.valid_during @> clock_timestamp())
                       THEN 'authorization_not_current'
                   WHEN NOT (authorization.permissions @> ARRAY['advertise']::TEXT[])
                       THEN 'advertise_permission_missing'
                   WHEN availability.availability_status IS DISTINCT FROM 'available'
                       THEN COALESCE(availability.availability_status, 'availability_missing')
                   ELSE NULL
               END AS advertising_ineligibility_reason
          FROM inventory.inventory_position position
          JOIN ownership.selling_authorization authorization
            ON authorization.authorization_id = position.authorization_id
          LEFT JOIN LATERAL (
              SELECT availability_status, valid_during
                FROM inventory.availability_period
               WHERE inventory_position_id = position.entity_id
                 AND valid_during @> clock_timestamp()
               ORDER BY lower(valid_during) DESC
               LIMIT 1
          ) availability ON TRUE
         WHERE position.participant_id = %s
         ORDER BY position.opened_at DESC
         LIMIT %s
        """,
        (actor.participant_id, limit),
    ).fetchall()


@router.post("/positions/{position_id}/transition")
def transition_inventory_position(
    position_id: UUID,
    body: InventoryPositionTransition,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    allowed_transitions = {
        "open": {"suspended", "disputed", "closed"},
        "suspended": {"open", "disputed", "closed"},
        "disputed": {"suspended", "closed"},
        "closed": set(),
    }

    with connection.transaction():
        position = connection.execute(
            """
            SELECT position.entity_id, position.vehicle_id, position.participant_id,
                   position.authorization_id, position.position_status,
                   authorization.authorization_status, authorization.valid_during,
                   authorization.permissions
              FROM inventory.inventory_position position
              JOIN ownership.selling_authorization authorization
                ON authorization.authorization_id = position.authorization_id
             WHERE position.entity_id = %s
             FOR UPDATE OF position
            """,
            (position_id,),
        ).fetchone()
        if position is None:
            raise HTTPException(status_code=404, detail="Inventory position not found.")
        _require_position_operator(position, actor)

        current_status = position["position_status"]
        target_status = body.target_status
        if target_status not in allowed_transitions[current_status]:
            raise HTTPException(
                status_code=409,
                detail=f"Invalid inventory position transition from {current_status} to {target_status}.",
            )

        if target_status == "open" and (
            position["authorization_status"] != "active"
            or datetime.now(timezone.utc) not in position["valid_during"]
            or "advertise" not in position["permissions"]
        ):
            raise HTTPException(
                status_code=409,
                detail="A current active advertise mandate is required to reopen this position.",
            )

        _set_audit_context(connection, actor.participant_id, body.reason)
        connection.execute(
            """
            UPDATE inventory.inventory_position
               SET position_status = %s,
                   closed_at = CASE WHEN %s = 'closed' THEN clock_timestamp() ELSE closed_at END
             WHERE entity_id = %s
            """,
            (target_status, target_status, position_id),
        )
        record_event(
            connection,
            event_type="inventory.position.status_changed",
            aggregate_type="inventory_position",
            aggregate_id=position_id,
            actor_id=actor.participant_id,
            payload={
                "vehicle_id": str(position["vehicle_id"]),
                "previous_status": current_status,
                "new_status": target_status,
                "reason": body.reason,
            },
        )

    return {
        "inventory_position_id": str(position_id),
        "previous_status": current_status,
        "position_status": target_status,
    }


@router.post("/positions/{position_id}/availability")
def transition_inventory_availability(
    position_id: UUID,
    body: InventoryAvailabilityTransition,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    with connection.transaction():
        position = connection.execute(
            """
            SELECT entity_id, participant_id, position_status, authorization_id
              FROM inventory.inventory_position
             WHERE entity_id = %s
             FOR UPDATE
            """,
            (position_id,),
        ).fetchone()
        if position is None:
            raise HTTPException(status_code=404, detail="Inventory position not found.")
        _require_position_operator(position, actor)

        current_period = connection.execute(
            """
            SELECT availability_status, valid_during
              FROM inventory.availability_period
             WHERE inventory_position_id = %s
               AND upper_inf(valid_during)
             ORDER BY lower(valid_during) DESC
             LIMIT 1
             FOR UPDATE
            """,
            (position_id,),
        ).fetchone()
        if current_period is None:
            raise HTTPException(status_code=409, detail="No current inventory availability period exists.")

        current_status = current_period["availability_status"]
        target_status = body.availability_status
        allowed = {
            "available": {"temporarily_unavailable", "withdrawn"},
            "temporarily_unavailable": {"available", "withdrawn"},
            "reserved": set(),
            "sold": set(),
            "withdrawn": set(),
        }
        if target_status not in allowed[current_status]:
            raise HTTPException(
                status_code=409,
                detail=f"Invalid availability transition from {current_status} to {target_status}.",
            )

        if target_status == "available":
            if position["position_status"] != "open":
                raise HTTPException(
                    status_code=409,
                    detail="The inventory position must be open before it can become available.",
                )
            authorization = connection.execute(
                """
                SELECT authorization_status, valid_during, permissions
                  FROM ownership.selling_authorization
                 WHERE authorization_id = %s
                """,
                (position["authorization_id"],),
            ).fetchone()
            if (
                authorization is None
                or authorization["authorization_status"] != "active"
                or datetime.now(timezone.utc) not in authorization["valid_during"]
                or "advertise" not in authorization["permissions"]
            ):
                raise HTTPException(
                    status_code=409,
                    detail="A current active advertise mandate is required for availability.",
                )

        effective_at = datetime.now(timezone.utc)
        _set_audit_context(connection, actor.participant_id, body.reason)
        connection.execute(
            """
            SELECT inventory.advance_availability_period(%s, %s, %s, %s, %s)
            """,
            (position_id, target_status, actor.participant_id, body.reason, effective_at),
        )
        record_event(
            connection,
            event_type="inventory.position.availability_changed",
            aggregate_type="inventory_position",
            aggregate_id=position_id,
            actor_id=actor.participant_id,
            payload={
                "previous_status": current_status,
                "new_status": target_status,
                "effective_at": effective_at.isoformat(),
                "reason": body.reason,
            },
        )

    return {
        "inventory_position_id": str(position_id),
        "previous_availability_status": current_status,
        "availability_status": target_status,
        "effective_at": effective_at.isoformat(),
    }
