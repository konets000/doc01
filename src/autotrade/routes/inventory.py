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
from autotrade.schemas import InventoryPositionCreate

router = APIRouter(prefix="/inventory", tags=["inventory"])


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
                    (inventory_position_id, availability_status, valid_during)
                VALUES (%s, 'available', %s)
                """,
                (position_id, Range(body.available_from, None, "[)")),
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
               availability.valid_during::text AS availability_period
          FROM inventory.inventory_position position
          LEFT JOIN LATERAL (
              SELECT availability_status, valid_during
                FROM inventory.availability_period
               WHERE inventory_position_id = position.entity_id
               ORDER BY recorded_at DESC
               LIMIT 1
          ) availability ON TRUE
         WHERE position.participant_id = %s
         ORDER BY position.opened_at DESC
         LIMIT %s
        """,
        (actor.participant_id, limit),
    ).fetchall()
