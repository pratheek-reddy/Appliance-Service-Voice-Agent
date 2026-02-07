from __future__ import annotations

import json
import logging
from uuid import UUID
from datetime import datetime, timezone

from fastapi import status

from app.config import settings
from app.errors import raise_api_error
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
from app.repositories.base import CaseRepository

logger = logging.getLogger("shs_agent.orchestrator")


class OrchestratorService:
    def __init__(self, repo: CaseRepository) -> None:
        self.repo = repo

    def create_case(self, payload: CaseCreateRequest) -> CaseResponse:
        case = CaseRecord(
            appliance_type=payload.appliance_type,
            issue_description=payload.issue_description,
            zip_code=payload.zip_code,
            appliance_subtype=payload.appliance_subtype,
            control_type=payload.control_type,
            has_display=payload.has_display,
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
            if next_state == CaseState.ESCALATED:
                self.repo.append_event(
                    CaseEvent(
                        case_id=case.id,
                        type=EventType.CASE_ESCALATED,
                        payload={"reason": "safety_keyword"},
                    )
                )

        return CaseResponse(**case.model_dump())

    def submit_vision_result(self, case_id: UUID, payload: VisionResultRequest) -> CaseResponse:
        if payload.tool.tool_name != "vision_analyze":
            raise_api_error(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_TOOL_NAME",
                "tool.tool_name must be 'vision_analyze' for this endpoint",
            )

        cached = self.repo.get_tool_response(
            case_id=case_id,
            tool_name=payload.tool.tool_name,
            idempotency_key=payload.tool.idempotency_key,
        )
        if cached:
            logger.info(
                json.dumps(
                    {
                        "event": "idempotency_cache_hit",
                        "case_id": str(case_id),
                        "tool_name": payload.tool.tool_name,
                        "idempotency_key": payload.tool.idempotency_key,
                    }
                )
            )
            return CaseResponse(**cached["response_payload"])
        logger.info(
            json.dumps(
                {
                    "event": "idempotency_cache_miss",
                    "case_id": str(case_id),
                    "tool_name": payload.tool.tool_name,
                    "idempotency_key": payload.tool.idempotency_key,
                }
            )
        )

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

        response = CaseResponse(**case.model_dump())
        self.repo.save_tool_response(
            case_id=case_id,
            tool_name=payload.tool.tool_name,
            idempotency_key=payload.tool.idempotency_key,
            request_payload=payload.model_dump(mode="json"),
            response_payload=response.model_dump(mode="json"),
        )
        return response

    def fetch_availability(
        self, case_id: UUID, payload: AvailabilityRequest
    ) -> AvailabilityResponse:
        if payload.tool.tool_name != "availability_fetch":
            raise_api_error(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_TOOL_NAME",
                "tool.tool_name must be 'availability_fetch' for this endpoint",
            )

        cached = self.repo.get_tool_response(
            case_id=case_id,
            tool_name=payload.tool.tool_name,
            idempotency_key=payload.tool.idempotency_key,
        )
        if cached:
            logger.info(
                json.dumps(
                    {
                        "event": "idempotency_cache_hit",
                        "case_id": str(case_id),
                        "tool_name": payload.tool.tool_name,
                        "idempotency_key": payload.tool.idempotency_key,
                    }
                )
            )
            return AvailabilityResponse(**cached["response_payload"])
        logger.info(
            json.dumps(
                {
                    "event": "idempotency_cache_miss",
                    "case_id": str(case_id),
                    "tool_name": payload.tool.tool_name,
                    "idempotency_key": payload.tool.idempotency_key,
                }
            )
        )

        case = self._require_case(case_id)
        if case.state != CaseState.READY_TO_BOOK:
            raise_api_error(
                status.HTTP_409_CONFLICT,
                "CASE_NOT_READY_TO_BOOK",
                f"Case must be READY_TO_BOOK, current state is {case.state}",
            )

        rows = self.repo.get_available_technicians(
            zip_code=case.zip_code,
            appliance_type=case.appliance_type,
        )
        now = datetime.now(timezone.utc)
        options: list[AvailabilityOption] = []
        for row in rows:
            start_time = row.get("start_time")
            eta_minutes = 0
            if isinstance(start_time, datetime):
                eta_minutes = max(0, int((start_time - now).total_seconds() / 60))
            options.append(
                AvailabilityOption(
                    technician_id=str(row.get("technician_id")),
                    technician_name=row.get("technician_name"),
                    eta_minutes=eta_minutes,
                    skill_match_score=0.9,
                    rationale="Matched by zip and specialty",
                    time_slot_id=str(row.get("time_slot_id")) if row.get("time_slot_id") else None,
                    start_time=start_time,
                )
            )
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
        response = AvailabilityResponse(case_id=case.id, options=options)
        self.repo.save_tool_response(
            case_id=case_id,
            tool_name=payload.tool.tool_name,
            idempotency_key=payload.tool.idempotency_key,
            request_payload=payload.model_dump(mode="json"),
            response_payload=response.model_dump(mode="json"),
        )
        return response

    def timeline(self, case_id: UUID) -> CaseTimelineResponse:
        case = self._require_case(case_id)
        return CaseTimelineResponse(
            case=CaseResponse(**case.model_dump()),
            events=self.repo.list_events(case.id),
        )

    def mark_ready_to_book(self, case_id: UUID, reason: str = "voice_diagnostics_exhausted") -> CaseResponse:
        case = self._require_case(case_id)
        if case.state in {CaseState.BOOKED, CaseState.ESCALATED, CaseState.READY_TO_BOOK}:
            return CaseResponse(**case.model_dump())
        previous = case.state
        case.state = CaseState.READY_TO_BOOK
        self.repo.update_case(case)
        self.repo.append_event(
            CaseEvent(
                case_id=case.id,
                type=EventType.STATE_CHANGED,
                payload={"from": previous, "to": case.state},
            )
        )
        self.repo.append_event(
            CaseEvent(
                case_id=case.id,
                type=EventType.TOOL_SUCCEEDED,
                payload={"tool_name": "voice_triage", "reason": reason},
            )
        )
        return CaseResponse(**case.model_dump())

    def set_customer_name(self, case_id: UUID, name: str) -> CaseResponse:
        case = self._require_case(case_id)
        case.customer_id = name
        self.repo.update_case(case)
        self.repo.append_event(
            CaseEvent(
                case_id=case.id,
                type=EventType.CUSTOMER_IDENTIFIED,
                payload={"customer_name": name},
            )
        )
        return CaseResponse(**case.model_dump())

    def book_appointment(self, case_id: UUID, option: dict) -> CaseResponse:
        case = self._require_case(case_id)
        if case.state != CaseState.READY_TO_BOOK:
            raise_api_error(
                status.HTTP_409_CONFLICT,
                "CASE_NOT_READY_TO_BOOK",
                f"Case must be READY_TO_BOOK, current state is {case.state}",
            )
        previous = case.state
        case.state = CaseState.BOOKED
        self.repo.update_case(case)
        time_slot_id = option.get("time_slot_id")
        technician_id = option.get("technician_id")
        if time_slot_id and technician_id:
            self.repo.reserve_appointment(str(technician_id), str(time_slot_id))
        self.repo.append_event(
            CaseEvent(
                case_id=case.id,
                type=EventType.STATE_CHANGED,
                payload={"from": previous, "to": case.state},
            )
        )
        self.repo.append_event(
            CaseEvent(
                case_id=case.id,
                type=EventType.APPOINTMENT_BOOKED,
                payload={"option": option},
            )
        )
        return CaseResponse(**case.model_dump())

    def _require_case(self, case_id: UUID) -> CaseRecord:
        case = self.repo.get_case(case_id)
        if not case:
            raise_api_error(status.HTTP_404_NOT_FOUND, "CASE_NOT_FOUND", "Case not found")
        return case
