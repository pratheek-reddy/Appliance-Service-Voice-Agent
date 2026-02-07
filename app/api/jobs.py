from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.dependencies import get_orchestrator, get_worker
from app.errors import raise_api_error
from app.models.schemas import (
    AsyncJobRecord,
    AvailabilityJobCreateRequest,
    JobStatus,
    JobType,
    VisionJobCreateRequest,
)
from app.services.orchestrator import OrchestratorService
from app.services.worker import WorkerService

router = APIRouter(tags=["jobs"])


@router.post(
    "/cases/{case_id}/jobs/vision-analysis",
    response_model=AsyncJobRecord,
    status_code=status.HTTP_202_ACCEPTED,
)
def submit_vision_job(
    case_id: UUID,
    payload: VisionJobCreateRequest,
    worker: WorkerService = Depends(get_worker),
    orchestrator: OrchestratorService = Depends(get_orchestrator),
) -> AsyncJobRecord:
    orchestrator.get_case(case_id)
    job = AsyncJobRecord(
        case_id=case_id,
        type=JobType.VISION_ANALYZE,
        status=JobStatus.QUEUED,
        idempotency_key=payload.idempotency_key,
        max_attempts=payload.max_attempts,
        payload=payload.model_dump(mode="json"),
    )
    return worker.enqueue(job)


@router.post(
    "/cases/{case_id}/jobs/availability-refresh",
    response_model=AsyncJobRecord,
    status_code=status.HTTP_202_ACCEPTED,
)
def submit_availability_job(
    case_id: UUID,
    payload: AvailabilityJobCreateRequest,
    worker: WorkerService = Depends(get_worker),
    orchestrator: OrchestratorService = Depends(get_orchestrator),
) -> AsyncJobRecord:
    orchestrator.get_case(case_id)
    job = AsyncJobRecord(
        case_id=case_id,
        type=JobType.AVAILABILITY_FETCH,
        status=JobStatus.QUEUED,
        idempotency_key=payload.idempotency_key,
        max_attempts=payload.max_attempts,
        payload=payload.model_dump(mode="json"),
    )
    return worker.enqueue(job)


@router.post("/jobs/process-next", response_model=AsyncJobRecord)
def process_next_job(worker: WorkerService = Depends(get_worker)) -> AsyncJobRecord:
    job = worker.process_next()
    if not job:
        raise_api_error(
            status.HTTP_404_NOT_FOUND,
            "NO_QUEUED_JOBS",
            "No queued jobs available",
        )
    return job


@router.get("/jobs/dead-letter", response_model=list[AsyncJobRecord])
def list_dead_letter_jobs(
    limit: int = 50, worker: WorkerService = Depends(get_worker)
) -> list[AsyncJobRecord]:
    return worker.queue.list_dead_letter(limit=limit)


@router.post("/jobs/{job_id}/retry", response_model=AsyncJobRecord)
def retry_dead_letter_job(
    job_id: UUID, worker: WorkerService = Depends(get_worker)
) -> AsyncJobRecord:
    job = worker.queue.retry_dead_letter(job_id)
    if not job:
        raise_api_error(
            status.HTTP_404_NOT_FOUND,
            "DEAD_LETTER_JOB_NOT_FOUND",
            "Dead-letter job not found",
        )
    return job


@router.get("/jobs/{job_id}", response_model=AsyncJobRecord)
def get_job(job_id: UUID, worker: WorkerService = Depends(get_worker)) -> AsyncJobRecord:
    job = worker.queue.get(job_id)
    if not job:
        raise_api_error(
            status.HTTP_404_NOT_FOUND,
            "JOB_NOT_FOUND",
            "Job not found",
        )
    return job
