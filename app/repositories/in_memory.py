from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone, timedelta
from typing import Any
from typing import Optional
from uuid import UUID

from app.models.schemas import CaseEvent, CaseRecord
from app.repositories.base import CaseRepository


class InMemoryRepository(CaseRepository):
    def __init__(self) -> None:
        self._cases: dict[UUID, CaseRecord] = {}
        self._events: dict[UUID, list[CaseEvent]] = defaultdict(list)
        self._tool_responses: dict[tuple[UUID, str, str], dict[str, Any]] = {}

    def create_case(self, case: CaseRecord) -> CaseRecord:
        self._cases[case.id] = case
        return case

    def get_case(self, case_id: UUID) -> Optional[CaseRecord]:
        return self._cases.get(case_id)

    def update_case(self, case: CaseRecord) -> CaseRecord:
        case.updated_at = datetime.now(timezone.utc)
        self._cases[case.id] = case
        return case

    def append_event(self, event: CaseEvent) -> None:
        self._events[event.case_id].append(event)

    def list_events(self, case_id: UUID) -> list[CaseEvent]:
        return list(self._events.get(case_id, []))

    def get_tool_response(
        self, case_id: UUID, tool_name: str, idempotency_key: str
    ) -> Optional[dict[str, Any]]:
        return self._tool_responses.get((case_id, tool_name, idempotency_key))

    def save_tool_response(
        self,
        case_id: UUID,
        tool_name: str,
        idempotency_key: str,
        request_payload: dict[str, Any],
        response_payload: dict[str, Any],
    ) -> None:
        self._tool_responses[(case_id, tool_name, idempotency_key)] = {
            "request_payload": request_payload,
            "response_payload": response_payload,
        }

    def get_available_technicians(
        self, zip_code: str, appliance_type: str
    ) -> list[dict[str, Any]]:
        return [
            {
                "technician_id": "tech-001",
                "technician_name": "Test Tech",
                "appliance_type": appliance_type,
                "zip_code": zip_code,
                "time_slot_id": "slot-001",
                "start_time": datetime.now(timezone.utc) + timedelta(minutes=90),
            }
        ]

    def reserve_appointment(self, technician_id: str, time_slot_id: str) -> None:
        return None
