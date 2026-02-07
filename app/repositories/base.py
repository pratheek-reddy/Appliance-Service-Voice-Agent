from __future__ import annotations

from typing import Protocol
from typing import Optional
from typing import Any
from uuid import UUID

from app.models.schemas import CaseEvent, CaseRecord


class CaseRepository(Protocol):
    def create_case(self, case: CaseRecord) -> CaseRecord:
        ...

    def get_case(self, case_id: UUID) -> Optional[CaseRecord]:
        ...

    def update_case(self, case: CaseRecord) -> CaseRecord:
        ...

    def append_event(self, event: CaseEvent) -> None:
        ...

    def list_events(self, case_id: UUID) -> list[CaseEvent]:
        ...

    def get_tool_response(
        self, case_id: UUID, tool_name: str, idempotency_key: str
    ) -> Optional[dict[str, Any]]:
        ...

    def save_tool_response(
        self,
        case_id: UUID,
        tool_name: str,
        idempotency_key: str,
        request_payload: dict[str, Any],
        response_payload: dict[str, Any],
    ) -> None:
        ...

    def get_available_technicians(
        self, zip_code: str, appliance_type: str
    ) -> list[dict[str, Any]]:
        ...

    def reserve_appointment(self, technician_id: str, time_slot_id: str) -> None:
        ...

    def has_service_area(self, zip_code: str) -> bool:
        ...
