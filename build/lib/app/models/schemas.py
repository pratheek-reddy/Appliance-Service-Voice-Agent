from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CaseState(str, Enum):
    NEW = "NEW"
    TROUBLESHOOTING = "TROUBLESHOOTING"
    NEEDS_IMAGE = "NEEDS_IMAGE"
    READY_TO_BOOK = "READY_TO_BOOK"
    BOOKED = "BOOKED"
    ESCALATED = "ESCALATED"


class EventType(str, Enum):
    CASE_CREATED = "CASE_CREATED"
    USER_MESSAGE = "USER_MESSAGE"
    STATE_CHANGED = "STATE_CHANGED"
    TOOL_CALLED = "TOOL_CALLED"
    TOOL_SUCCEEDED = "TOOL_SUCCEEDED"
    TOOL_FAILED = "TOOL_FAILED"
    APPOINTMENT_OPTIONS_RETURNED = "APPOINTMENT_OPTIONS_RETURNED"


class CaseCreateRequest(BaseModel):
    appliance_type: str = Field(min_length=2, max_length=50)
    issue_description: str = Field(min_length=5, max_length=1200)
    zip_code: str = Field(min_length=5, max_length=10)
    color: str | None = Field(default=None, max_length=30)
    customer_id: str | None = Field(default=None, max_length=100)


class CaseMessageRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class ToolCallMetadata(BaseModel):
    tool_name: Literal["vision_analyze", "availability_fetch"]
    idempotency_key: str = Field(min_length=8, max_length=128)
    attempt: int = Field(default=1, ge=1, le=10)


class VisionResultRequest(BaseModel):
    tool: ToolCallMetadata
    model_guess: str = Field(min_length=1, max_length=100)
    confidence: float = Field(ge=0.0, le=1.0)
    visible_symptoms: list[str] = Field(default_factory=list, max_length=10)
    safety_flags: list[str] = Field(default_factory=list, max_length=10)
    requires_human_review: bool = False


class AvailabilityRequest(BaseModel):
    tool: ToolCallMetadata


class AvailabilityOption(BaseModel):
    technician_id: str
    eta_minutes: int
    skill_match_score: float = Field(ge=0.0, le=1.0)
    rationale: str


class CaseEvent(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    case_id: UUID
    type: EventType
    payload: dict = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class CaseRecord(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    state: CaseState = CaseState.NEW
    appliance_type: str
    issue_description: str
    zip_code: str
    color: str | None = None
    customer_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class CaseResponse(BaseModel):
    id: UUID
    state: CaseState
    appliance_type: str
    issue_description: str
    zip_code: str
    color: str | None
    customer_id: str | None
    created_at: datetime
    updated_at: datetime


class CaseTimelineResponse(BaseModel):
    case: CaseResponse
    events: list[CaseEvent]


class AvailabilityResponse(BaseModel):
    case_id: UUID
    options: list[AvailabilityOption]
