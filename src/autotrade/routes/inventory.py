from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg import Connection
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation
from psycopg.types.range import Range

from autotrade.auth import Actor, get_current_actor
from autotrade.db import get_connection
from autotrade.events import record_event
from autotrade.schemas import (
    InventoryAvailabilityTransition,
    InventoryCostCorrection,
    InventoryCostCreate,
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
    except UniqueViolation as exc:
        if exc.diag.constraint_name != "inventory_one_nonclosed_position_per_authorization_idx":
            raise
        raise HTTPException(
            status_code=409,
            detail=(
                "This selling authorization already has a non-closed inventory position. "
                "Close the existing position before opening another."
            ),
        ) from exc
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
                   AND authz.authorization_status = 'active'
                   AND authz.valid_during @> clock_timestamp()
                   AND authz.permissions @> ARRAY['advertise']::TEXT[]
                   AND availability.availability_status = 'available'
               ) AS advertising_eligible,
               CASE
                   WHEN position.position_status <> 'open'
                       THEN 'position_' || position.position_status
                   WHEN authz.authorization_status IS DISTINCT FROM 'active'
                       THEN 'authorization_' || COALESCE(authz.authorization_status, 'missing')
                   WHEN NOT (authz.valid_during @> clock_timestamp())
                       THEN 'authorization_not_current'
                   WHEN NOT (authz.permissions @> ARRAY['advertise']::TEXT[])
                       THEN 'advertise_permission_missing'
                   WHEN availability.availability_status IS DISTINCT FROM 'available'
                       THEN COALESCE(availability.availability_status, 'availability_missing')
                   ELSE NULL
               END AS advertising_ineligibility_reason
          FROM inventory.inventory_position position
          JOIN ownership.selling_authorization authz
            ON authz.authorization_id = position.authorization_id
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


@router.get("/positions/{position_id}/costs")
def list_inventory_costs(
    position_id: UUID,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> list[dict]:
    position = connection.execute(
        """
        SELECT entity_id, participant_id
          FROM inventory.inventory_position
         WHERE entity_id = %s
        """,
        (position_id,),
    ).fetchone()
    if position is None:
        raise HTTPException(status_code=404, detail="Inventory position not found.")
    _require_position_operator(position, actor)

    return connection.execute(
        """
        SELECT cost.inventory_cost_id,
               cost.inventory_position_id,
               cost.cost_category,
               cost.amount_minor,
               cost.currency_code,
               cost.incurred_at,
               cost.paid_by,
               cost.payment_status,
               cost.evidence_assertion_id,
               cost.created_by,
               cost.created_at,
               cost.supersedes_inventory_cost_id,
               cost.correction_reason,
               NOT EXISTS (
                   SELECT 1
                     FROM inventory.inventory_cost successor
                    WHERE successor.supersedes_inventory_cost_id = cost.inventory_cost_id
               ) AS is_current,
               (
                   SELECT successor.inventory_cost_id
                     FROM inventory.inventory_cost successor
                    WHERE successor.supersedes_inventory_cost_id = cost.inventory_cost_id
                    LIMIT 1
               ) AS superseded_by
          FROM inventory.inventory_cost cost
         WHERE cost.inventory_position_id = %s
         ORDER BY cost.created_at, cost.inventory_cost_id
        """,
        (position_id,),
    ).fetchall()


@router.post("/positions/{position_id}/costs", status_code=status.HTTP_201_CREATED)
def create_inventory_cost(
    position_id: UUID,
    body: InventoryCostCreate,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    cost_id = uuid4()
    try:
        with connection.transaction():
            position = connection.execute(
                """
                SELECT entity_id, participant_id, vehicle_id
                  FROM inventory.inventory_position
                 WHERE entity_id = %s
                 FOR UPDATE
                """,
                (position_id,),
            ).fetchone()
            if position is None:
                raise HTTPException(status_code=404, detail="Inventory position not found.")
            _require_position_operator(position, actor)

            connection.execute(
                """
                INSERT INTO inventory.inventory_cost
                    (inventory_cost_id, inventory_position_id, cost_category, amount_minor,
                     currency_code, incurred_at, paid_by, payment_status,
                     evidence_assertion_id, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    cost_id,
                    position_id,
                    body.cost_category,
                    body.amount_minor,
                    body.currency_code,
                    body.incurred_at,
                    body.paid_by,
                    body.payment_status,
                    body.evidence_assertion_id,
                    actor.participant_id,
                ),
            )
            record_event(
                connection,
                event_type="inventory.cost.recorded",
                aggregate_type="inventory_position",
                aggregate_id=position_id,
                actor_id=actor.participant_id,
                payload={
                    "inventory_cost_id": str(cost_id),
                    "cost_category": body.cost_category,
                    "amount_minor": body.amount_minor,
                    "currency_code": body.currency_code,
                    "incurred_at": body.incurred_at.isoformat(),
                },
            )
    except ForeignKeyViolation as exc:
        raise HTTPException(
            status_code=404,
            detail="The payer, currency or evidence assertion does not exist.",
        ) from exc
    except CheckViolation as exc:
        raise HTTPException(
            status_code=409,
            detail="Cost evidence must refer to the same vehicle as this inventory position.",
        ) from exc

    return {
        "inventory_cost_id": str(cost_id),
        "inventory_position_id": str(position_id),
        "is_current": True,
    }


@router.post("/costs/{cost_id}/corrections", status_code=status.HTTP_201_CREATED)
def correct_inventory_cost(
    cost_id: UUID,
    body: InventoryCostCorrection,
    actor: Annotated[Actor, Depends(get_current_actor)],
    connection: Annotated[Connection, Depends(get_connection)],
) -> dict:
    correction_id = uuid4()
    try:
        with connection.transaction():
            previous = connection.execute(
                """
                SELECT cost.inventory_cost_id, cost.inventory_position_id,
                       position.participant_id
                  FROM inventory.inventory_cost cost
                  JOIN inventory.inventory_position position
                    ON position.entity_id = cost.inventory_position_id
                 WHERE cost.inventory_cost_id = %s
                 FOR UPDATE OF cost, position
                """,
                (cost_id,),
            ).fetchone()
            if previous is None:
                raise HTTPException(status_code=404, detail="Inventory cost record not found.")
            _require_position_operator(previous, actor)

            successor = connection.execute(
                """
                SELECT 1
                  FROM inventory.inventory_cost
                 WHERE supersedes_inventory_cost_id = %s
                """,
                (cost_id,),
            ).fetchone()
            if successor is not None:
                raise HTTPException(
                    status_code=409,
                    detail="This cost record has already been corrected; correct its current successor.",
                )

            connection.execute(
                """
                INSERT INTO inventory.inventory_cost
                    (inventory_cost_id, inventory_position_id, cost_category, amount_minor,
                     currency_code, incurred_at, paid_by, payment_status,
                     evidence_assertion_id, created_by,
                     supersedes_inventory_cost_id, correction_reason)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    correction_id,
                    previous["inventory_position_id"],
                    body.cost_category,
                    body.amount_minor,
                    body.currency_code,
                    body.incurred_at,
                    body.paid_by,
                    body.payment_status,
                    body.evidence_assertion_id,
                    actor.participant_id,
                    cost_id,
                    body.reason,
                ),
            )
            record_event(
                connection,
                event_type="inventory.cost.corrected",
                aggregate_type="inventory_position",
                aggregate_id=previous["inventory_position_id"],
                actor_id=actor.participant_id,
                payload={
                    "inventory_cost_id": str(correction_id),
                    "supersedes_inventory_cost_id": str(cost_id),
                    "amount_minor": body.amount_minor,
                    "currency_code": body.currency_code,
                    "reason": body.reason,
                },
            )
    except UniqueViolation as exc:
        raise HTTPException(
            status_code=409,
            detail="This cost record was corrected concurrently; reload the cost history.",
        ) from exc
    except ForeignKeyViolation as exc:
        raise HTTPException(
            status_code=404,
            detail="The payer, currency or evidence assertion does not exist.",
        ) from exc
    except CheckViolation as exc:
        raise HTTPException(
            status_code=409,
            detail="The correction must preserve inventory scope and use evidence for the same vehicle.",
        ) from exc

    return {
        "inventory_cost_id": str(correction_id),
        "inventory_position_id": str(previous["inventory_position_id"]),
        "supersedes_inventory_cost_id": str(cost_id),
        "is_current": True,
    }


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
                   authz.authorization_status, authz.valid_during,
                   authz.permissions
              FROM inventory.inventory_position position
              JOIN ownership.selling_authorization authz
                ON authz.authorization_id = position.authorization_id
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
