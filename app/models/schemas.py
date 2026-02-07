from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal
from typing import Optional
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
    APPOINTMENT_BOOKED = "APPOINTMENT_BOOKED"
    CUSTOMER_IDENTIFIED = "CUSTOMER_IDENTIFIED"
    CASE_ESCALATED = "CASE_ESCALATED"


class CaseCreateRequest(BaseModel):
    appliance_type: str = Field(min_length=2, max_length=50)
    issue_description: str = Field(min_length=5, max_length=1200)
    zip_code: str = Field(min_length=5, max_length=10)
    appliance_subtype: Optional[str] = Field(default=None, max_length=64)
    control_type: Optional[str] = Field(default=None, max_length=32)
    has_display: Optional[bool] = None
    color: Optional[str] = Field(default=None, max_length=30)
    customer_id: Optional[str] = Field(default=None, max_length=100)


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
    technician_name: Optional[str] = None
    eta_minutes: int
    skill_match_score: float = Field(ge=0.0, le=1.0)
    rationale: str
    time_slot_id: Optional[str] = None
    start_time: Optional[datetime] = None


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
    appliance_subtype: Optional[str] = None
    control_type: Optional[str] = None
    has_display: Optional[bool] = None
    color: Optional[str] = None
    customer_id: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class CaseResponse(BaseModel):
    id: UUID
    state: CaseState
    appliance_type: str
    issue_description: str
    zip_code: str
    appliance_subtype: Optional[str]
    control_type: Optional[str]
    has_display: Optional[bool]
    color: Optional[str]
    customer_id: Optional[str]
    created_at: datetime
    updated_at: datetime


class CaseTimelineResponse(BaseModel):
    case: CaseResponse
    events: list[CaseEvent]


class AvailabilityResponse(BaseModel):
    case_id: UUID
    options: list[AvailabilityOption]


class Technician(BaseModel):
    id: UUID
    name: str
    zip_codes: list[str]
    specialties: list[str]


class TimeSlot(BaseModel):
    technician_id: UUID
    start_time: datetime
    is_booked: bool = False


class JobType(str, Enum):
    VISION_ANALYZE = "VISION_ANALYZE"
    AVAILABILITY_FETCH = "AVAILABILITY_FETCH"


class JobStatus(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    DEAD_LETTER = "DEAD_LETTER"


class VisionJobCreateRequest(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=128)
    image_url: Optional[str] = Field(default=None, max_length=2000)
    symptom_notes: Optional[str] = Field(default=None, max_length=1000)
    max_attempts: int = Field(default=3, ge=1, le=10)


class AvailabilityJobCreateRequest(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=128)
    max_attempts: int = Field(default=3, ge=1, le=10)


class AsyncJobRecord(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    case_id: UUID
    type: JobType
    status: JobStatus = JobStatus.QUEUED
    idempotency_key: str
    attempt_count: int = 0
    max_attempts: int = 3
    next_run_at: datetime = Field(default_factory=utc_now)
    payload: dict = Field(default_factory=dict)
    result: Optional[dict] = None
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class QueueMetricsResponse(BaseModel):
    queued: int
    running: int
    succeeded: int
    failed: int
    dead_letter: int
    oldest_queued_age_seconds: Optional[float] = None


class VoiceSessionStatus(str, Enum):
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"


class VoiceInboundRequest(BaseModel):
    call_id: str = Field(min_length=4, max_length=128)
    from_number: Optional[str] = Field(default=None, max_length=32)
    to_number: Optional[str] = Field(default=None, max_length=32)


class VoiceUtteranceRequest(BaseModel):
    transcript: str = Field(min_length=1, max_length=2000)
    is_final: bool = True
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class VoiceSessionRecord(BaseModel):
    call_id: str
    status: VoiceSessionStatus = VoiceSessionStatus.ACTIVE
    case_id: Optional[UUID] = None
    customer_name: Optional[str] = None
    awaiting_name: bool = False
    pending_booking_option: Optional[dict] = None
    silence_retries: int = 0
    pending_issue_description: Optional[str] = None
    pending_appliance_type: Optional[str] = None
    pending_appliance_subtype: Optional[str] = None
    pending_control_type: Optional[str] = None
    pending_has_display: Optional[bool] = None
    customer_phone: Optional[str] = None
    customer_email: Optional[str] = None
    service_address: Optional[str] = None
    requested_time_window: Optional[str] = None
    diagnostic_step: int = 0
    symptom_summary: Optional[str] = None
    symptom_onset: Optional[str] = None
    symptom_error_code: Optional[str] = None
    symptom_noise: Optional[str] = None
    symptom_category: Optional[str] = None
    meta: dict = Field(default_factory=dict)
    caller_zip_code: Optional[str] = None
    appliance_brand: Optional[str] = None
    appliance_model: Optional[str] = None
    from_number: Optional[str] = None
    to_number: Optional[str] = None
    turns: list[dict] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class VoiceReplyResponse(BaseModel):
    call_id: str
    text: str
    end_call: bool = False
    case_id: Optional[UUID] = None
    case_state: Optional[CaseState] = None
