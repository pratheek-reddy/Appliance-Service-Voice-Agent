from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.dependencies import get_orchestrator
from app.models.schemas import (
    AvailabilityRequest,
    AvailabilityResponse,
    CaseCreateRequest,
    CaseMessageRequest,
    CaseResponse,
    CaseTimelineResponse,
    VisionResultRequest,
)
from app.services.orchestrator import OrchestratorService

router = APIRouter(prefix="/cases", tags=["cases"])


@router.post("", response_model=CaseResponse, status_code=status.HTTP_201_CREATED)
def create_case(
    payload: CaseCreateRequest,
    orchestrator: OrchestratorService = Depends(get_orchestrator),
) -> CaseResponse:
    return orchestrator.create_case(payload)


@router.get("/{case_id}", response_model=CaseResponse)
def get_case(
    case_id: UUID,
    orchestrator: OrchestratorService = Depends(get_orchestrator),
) -> CaseResponse:
    return orchestrator.get_case(case_id)


@router.post("/{case_id}/messages", response_model=CaseResponse)
def add_message(
    case_id: UUID,
    payload: CaseMessageRequest,
    orchestrator: OrchestratorService = Depends(get_orchestrator),
) -> CaseResponse:
    return orchestrator.add_message(case_id, payload)


@router.post("/{case_id}/vision-results", response_model=CaseResponse)
def submit_vision_result(
    case_id: UUID,
    payload: VisionResultRequest,
    orchestrator: OrchestratorService = Depends(get_orchestrator),
) -> CaseResponse:
    return orchestrator.submit_vision_result(case_id, payload)


@router.post("/{case_id}/availability", response_model=AvailabilityResponse)
def fetch_availability(
    case_id: UUID,
    payload: AvailabilityRequest,
    orchestrator: OrchestratorService = Depends(get_orchestrator),
) -> AvailabilityResponse:
    return orchestrator.fetch_availability(case_id, payload)


@router.get("/{case_id}/timeline", response_model=CaseTimelineResponse)
def get_timeline(
    case_id: UUID,
    orchestrator: OrchestratorService = Depends(get_orchestrator),
) -> CaseTimelineResponse:
    return orchestrator.timeline(case_id)
