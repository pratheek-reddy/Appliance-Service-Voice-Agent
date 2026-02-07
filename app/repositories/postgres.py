from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from typing import Optional
from uuid import UUID

from app.models.schemas import CaseEvent, CaseRecord, CaseState, EventType
from app.repositories.base import CaseRepository

class PostgresRepository(CaseRepository):
    def __init__(self, pool: Any) -> None:
        self.pool = pool

    def create_case(self, case: CaseRecord) -> CaseRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cases (
                    id, state, appliance_type, issue_description, zip_code, appliance_subtype,
                    control_type, has_display, color, customer_id, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    case.id,
                    case.state.value,
                    case.appliance_type,
                    case.issue_description,
                    case.zip_code,
                    case.appliance_subtype,
                    case.control_type,
                    case.has_display,
                    case.color,
                    case.customer_id,
                    case.created_at,
                    case.updated_at,
                ),
            )
        return case

    def get_case(self, case_id: UUID) -> Optional[CaseRecord]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM cases WHERE id = %s",
                (case_id,),
            ).fetchone()
        if not row:
            return None
        return self._case_from_row(row)

    def update_case(self, case: CaseRecord) -> CaseRecord:
        case.updated_at = datetime.now(timezone.utc)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE cases
                SET state = %s,
                    appliance_subtype = %s,
                    control_type = %s,
                    has_display = %s,
                    color = %s,
                    customer_id = %s,
                    updated_at = %s
                WHERE id = %s
                """,
                (
                    case.state.value,
                    case.appliance_subtype,
                    case.control_type,
                    case.has_display,
                    case.color,
                    case.customer_id,
                    case.updated_at,
                    case.id,
                ),
            )
        return case

    def append_event(self, event: CaseEvent) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO case_events (id, case_id, type, payload, created_at)
                VALUES (%s, %s, %s, %s::jsonb, %s)
                """,
                (
                    event.id,
                    event.case_id,
                    event.type.value,
                    json.dumps(event.payload),
                    event.created_at,
                ),
            )

    def list_events(self, case_id: UUID) -> list[CaseEvent]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, case_id, type, payload, created_at
                FROM case_events
                WHERE case_id = %s
                ORDER BY created_at ASC
                """,
                (case_id,),
            ).fetchall()
        return [self._event_from_row(row) for row in rows]

    def get_tool_response(
        self, case_id: UUID, tool_name: str, idempotency_key: str
    ) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT request_payload, response_payload
                FROM tool_calls
                WHERE case_id = %s AND tool_name = %s AND idempotency_key = %s
                """,
                (case_id, tool_name, idempotency_key),
            ).fetchone()
        if not row:
            return None
        return {
            "request_payload": row["request_payload"],
            "response_payload": row["response_payload"],
        }

    def save_tool_response(
        self,
        case_id: UUID,
        tool_name: str,
        idempotency_key: str,
        request_payload: dict[str, Any],
        response_payload: dict[str, Any],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tool_calls (
                    case_id, tool_name, idempotency_key, request_payload, response_payload
                )
                VALUES (%s, %s, %s, %s::jsonb, %s::jsonb)
                ON CONFLICT (case_id, tool_name, idempotency_key)
                DO NOTHING
                """,
                (
                    case_id,
                    tool_name,
                    idempotency_key,
                    json.dumps(request_payload),
                    json.dumps(response_payload),
                ),
            )

    def get_available_technicians(
        self, zip_code: str, appliance_type: str
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    t.id AS technician_id,
                    t.full_name AS technician_name,
                    s.appliance_type,
                    a.zip_code,
                    tas.id AS time_slot_id,
                    tas.start_at AS start_time
                FROM technicians t
                JOIN technician_service_areas a ON a.technician_id = t.id
                JOIN technician_specialties s ON s.technician_id = t.id
                JOIN technician_availability_slots tas ON tas.technician_id = t.id
                WHERE a.zip_code = %s
                  AND s.appliance_type = %s
                  AND tas.is_bookable = TRUE
                  AND tas.capacity > 0
                  AND tas.start_at >= NOW()
                ORDER BY tas.start_at ASC
                """,
                (zip_code, appliance_type),
            ).fetchall()
        return [dict(row) for row in rows]

    def reserve_appointment(self, technician_id: str, time_slot_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE technician_availability_slots
                SET
                    capacity = capacity - 1,
                    is_bookable = CASE WHEN capacity - 1 <= 0 THEN FALSE ELSE is_bookable END,
                    updated_at = NOW()
                WHERE id = %s
                  AND technician_id = %s
                  AND is_bookable = TRUE
                  AND capacity > 0
                """,
                (time_slot_id, technician_id),
            )

    def has_service_area(self, zip_code: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1
                FROM technician_service_areas
                WHERE zip_code = %s
                LIMIT 1
                """,
                (zip_code,),
            ).fetchone()
        return row is not None

    def _connect(self) -> Any:
        return self.pool.connection()

    def _case_from_row(self, row: dict[str, Any]) -> CaseRecord:
        return CaseRecord(
            id=row["id"],
            state=CaseState(row["state"]),
            appliance_type=row["appliance_type"],
            issue_description=row["issue_description"],
            zip_code=row["zip_code"],
            appliance_subtype=row.get("appliance_subtype"),
            control_type=row.get("control_type"),
            has_display=row.get("has_display"),
            color=row["color"],
            customer_id=row["customer_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _event_from_row(self, row: dict[str, Any]) -> CaseEvent:
        return CaseEvent(
            id=row["id"],
            case_id=row["case_id"],
            type=EventType(row["type"]),
            payload=row["payload"],
            created_at=row["created_at"],
        )
