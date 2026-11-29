from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb


def record_event(
    connection: Connection,
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: UUID,
    actor_id: UUID | None,
    payload: dict[str, Any],
) -> None:
    connection.execute(
        """
        INSERT INTO events.domain_event
            (event_type, aggregate_type, aggregate_id, actor_entity_id, payload)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (event_type, aggregate_type, aggregate_id, actor_id, Jsonb(payload)),
    )
