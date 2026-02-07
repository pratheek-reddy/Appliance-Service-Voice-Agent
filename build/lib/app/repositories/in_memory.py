from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from uuid import UUID

from app.models.schemas import CaseEvent, CaseRecord


class InMemoryRepository:
    def __init__(self) -> None:
        self._cases: dict[UUID, CaseRecord] = {}
        self._events: dict[UUID, list[CaseEvent]] = defaultdict(list)

    def create_case(self, case: CaseRecord) -> CaseRecord:
        self._cases[case.id] = case
        return case

    def get_case(self, case_id: UUID) -> CaseRecord | None:
        return self._cases.get(case_id)

    def update_case(self, case: CaseRecord) -> CaseRecord:
        case.updated_at = datetime.now(timezone.utc)
        self._cases[case.id] = case
        return case

    def append_event(self, event: CaseEvent) -> None:
        self._events[event.case_id].append(event)

    def list_events(self, case_id: UUID) -> list[CaseEvent]:
        return list(self._events.get(case_id, []))
