from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status

from app.config import settings
from app.models.schemas import (
    AvailabilityOption,
    AvailabilityRequest,
    AvailabilityResponse,
    CaseCreateRequest,
    CaseEvent,
    CaseMessageRequest,
    CaseRecord,
    CaseResponse,
    CaseState,
    CaseTimelineResponse,
    EventType,
    VisionResultRequest,
)
from app.repositories.in_memory import InMemoryRepository


class OrchestratorService:
    def __init__(self, repo: InMemoryRepository) -> None:
        self.repo = repo

    def create_case(self, payload: CaseCreateRequest) -> CaseResponse:
        case = CaseRecord(
            appliance_type=payload.appliance_type,
            issue_description=payload.issue_description,
            zip_code=payload.zip_code,
            color=payload.color,
            customer_id=payload.customer_id,
            state=CaseState.TROUBLESHOOTING,
        )
        self.repo.create_case(case)
        self.repo.append_event(
            CaseEvent(
                case_id=case.id,
                type=EventType.CASE_CREATED,
                payload=payload.model_dump(),
            )
        )
        return CaseResponse(**case.model_dump())

    def get_case(self, case_id: UUID) -> CaseResponse:
        case = self._require_case(case_id)
        return CaseResponse(**case.model_dump())

    def add_message(self, case_id: UUID, payload: CaseMessageRequest) -> CaseResponse:
        case = self._require_case(case_id)
        message = payload.message.lower()
        self.repo.append_event(
            CaseEvent(
                case_id=case.id,
                type=EventType.USER_MESSAGE,
                payload={"message": payload.message},
            )
        )

        next_state = case.state
        if "smoke" in message or "burning" in message:
            next_state = CaseState.ESCALATED
        elif "photo" in message or "image" in message:
            next_state = CaseState.NEEDS_IMAGE

        if next_state != case.state:
            previous = case.state
            case.state = next_state
            self.repo.update_case(case)
            self.repo.append_event(
                CaseEvent(
                    case_id=case.id,
                    type=EventType.STATE_CHANGED,
                    payload={"from": previous, "to": next_state},
                )
            )

        return CaseResponse(**case.model_dump())

    def submit_vision_result(self, case_id: UUID, payload: VisionResultRequest) -> CaseResponse:
        case = self._require_case(case_id)
        self.repo.append_event(
            CaseEvent(
                case_id=case.id,
                type=EventType.TOOL_SUCCEEDED,
                payload={
                    "tool_name": payload.tool.tool_name,
                    "idempotency_key": payload.tool.idempotency_key,
                    "attempt": payload.tool.attempt,
                    "result": payload.model_dump(exclude={"tool"}),
                },
            )
        )

        previous = case.state
        if payload.requires_human_review or payload.safety_flags:
            case.state = CaseState.ESCALATED
        elif payload.confidence >= settings.default_vision_confidence_threshold:
            case.state = CaseState.READY_TO_BOOK
        else:
            case.state = CaseState.NEEDS_IMAGE

        if case.state != previous:
            self.repo.update_case(case)
            self.repo.append_event(
                CaseEvent(
                    case_id=case.id,
                    type=EventType.STATE_CHANGED,
                    payload={"from": previous, "to": case.state},
                )
            )

        return CaseResponse(**case.model_dump())

    def fetch_availability(
        self, case_id: UUID, payload: AvailabilityRequest
    ) -> AvailabilityResponse:
        case = self._require_case(case_id)
        if case.state != CaseState.READY_TO_BOOK:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Case must be READY_TO_BOOK, current state is {case.state}",
            )

        options = [
            AvailabilityOption(
                technician_id="tech-204",
                eta_minutes=85,
                skill_match_score=0.93,
                rationale="High skill match, low current route load",
            ),
            AvailabilityOption(
                technician_id="tech-119",
                eta_minutes=110,
                skill_match_score=0.88,
                rationale="Strong certification match and truck inventory coverage",
            ),
        ]
        self.repo.append_event(
            CaseEvent(
                case_id=case.id,
                type=EventType.APPOINTMENT_OPTIONS_RETURNED,
                payload={
                    "tool_name": payload.tool.tool_name,
                    "idempotency_key": payload.tool.idempotency_key,
                    "attempt": payload.tool.attempt,
                    "options_count": len(options),
                },
            )
        )
        return AvailabilityResponse(case_id=case.id, options=options)

    def timeline(self, case_id: UUID) -> CaseTimelineResponse:
        case = self._require_case(case_id)
        return CaseTimelineResponse(
            case=CaseResponse(**case.model_dump()),
            events=self.repo.list_events(case.id),
        )

    def _require_case(self, case_id: UUID) -> CaseRecord:
        case = self.repo.get_case(case_id)
        if not case:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Case not found"
            )
        return case
