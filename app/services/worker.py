from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from app.jobs.base import JobQueueStore
from app.models.schemas import (
    AsyncJobRecord,
    AvailabilityRequest,
    JobStatus,
    JobType,
    ToolCallMetadata,
    VisionResultRequest,
)
from app.services.orchestrator import OrchestratorService


class WorkerService:
    def __init__(
        self,
        queue: JobQueueStore,
        orchestrator: OrchestratorService,
        retry_base_delay_seconds: float = 1.0,
        retry_max_delay_seconds: float = 60.0,
    ) -> None:
        self.queue = queue
        self.orchestrator = orchestrator
        self.retry_base_delay_seconds = retry_base_delay_seconds
        self.retry_max_delay_seconds = retry_max_delay_seconds

    def enqueue(self, job: AsyncJobRecord) -> AsyncJobRecord:
        return self.queue.enqueue(job)

    def process_next(self) -> Optional[AsyncJobRecord]:
        job = self.queue.claim_next()
        if not job:
            return None
        return self._process(job)

    def _process(self, job: AsyncJobRecord) -> AsyncJobRecord:
        try:
            if job.type == JobType.VISION_ANALYZE:
                response = self.orchestrator.submit_vision_result(
                    case_id=job.case_id,
                    payload=VisionResultRequest(
                        tool=ToolCallMetadata(
                            tool_name="vision_analyze",
                            idempotency_key=job.idempotency_key,
                            attempt=1,
                        ),
                        model_guess="vision-pending-model",
                        confidence=0.7,
                        visible_symptoms=["image received for review"],
                        safety_flags=[],
                        requires_human_review=False,
                    ),
                )
                job.result = response.model_dump(mode="json")
            elif job.type == JobType.AVAILABILITY_FETCH:
                response = self.orchestrator.fetch_availability(
                    case_id=job.case_id,
                    payload=AvailabilityRequest(
                        tool=ToolCallMetadata(
                            tool_name="availability_fetch",
                            idempotency_key=job.idempotency_key,
                            attempt=1,
                        )
                    ),
                )
                job.result = response.model_dump(mode="json")
            else:
                raise RuntimeError("Unsupported job type")
            job.status = JobStatus.SUCCEEDED
            job.error = None
        except Exception as exc:
            self._apply_retry_policy(job, str(exc))
        job.updated_at = datetime.now(timezone.utc)
        return self.queue.update(job)

    def _apply_retry_policy(self, job: AsyncJobRecord, error_message: str) -> None:
        job.error = error_message
        if job.attempt_count < job.max_attempts:
            delay = min(
                self.retry_max_delay_seconds,
                self.retry_base_delay_seconds * (2 ** max(job.attempt_count - 1, 0)),
            )
            job.next_run_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
            job.status = JobStatus.QUEUED
            return
        job.status = JobStatus.DEAD_LETTER
