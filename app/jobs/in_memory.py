from __future__ import annotations

from datetime import datetime, timezone
from collections import deque
from typing import Optional
from uuid import UUID

from app.jobs.base import JobQueueStore
from app.models.schemas import AsyncJobRecord, JobStatus, QueueMetricsResponse


class InMemoryJobQueueStore(JobQueueStore):
    def __init__(self) -> None:
        self._jobs: dict[UUID, AsyncJobRecord] = {}
        self._queue: deque[UUID] = deque()

    def enqueue(self, job: AsyncJobRecord) -> AsyncJobRecord:
        self._jobs[job.id] = job
        self._queue.append(job.id)
        return job

    def claim_next(self) -> Optional[AsyncJobRecord]:
        now = datetime.now(timezone.utc)
        while self._queue:
            job_id = self._queue.popleft()
            job = self._jobs.get(job_id)
            if not job or job.status != JobStatus.QUEUED:
                continue
            if job.next_run_at > now:
                self._queue.append(job.id)
                continue
            job.status = JobStatus.RUNNING
            job.attempt_count += 1
            self._jobs[job.id] = job
            return job
        return None

    def get(self, job_id: UUID) -> Optional[AsyncJobRecord]:
        return self._jobs.get(job_id)

    def update(self, job: AsyncJobRecord) -> AsyncJobRecord:
        if job.status == JobStatus.QUEUED and job.id not in self._queue:
            self._queue.append(job.id)
        self._jobs[job.id] = job
        return job

    def list_dead_letter(self, limit: int = 50) -> list[AsyncJobRecord]:
        jobs = [job for job in self._jobs.values() if job.status == JobStatus.DEAD_LETTER]
        jobs.sort(key=lambda item: item.updated_at, reverse=True)
        return jobs[:limit]

    def retry_dead_letter(self, job_id: UUID) -> Optional[AsyncJobRecord]:
        job = self._jobs.get(job_id)
        if not job or job.status != JobStatus.DEAD_LETTER:
            return None
        job.status = JobStatus.QUEUED
        job.error = None
        job.attempt_count = 0
        job.next_run_at = datetime.now(timezone.utc)
        return self.update(job)

    def queue_metrics(self) -> QueueMetricsResponse:
        jobs = list(self._jobs.values())
        now = datetime.now(timezone.utc)
        queued_jobs = [job for job in jobs if job.status == JobStatus.QUEUED]
        oldest_queued_age = None
        if queued_jobs:
            oldest = min(queued_jobs, key=lambda item: item.created_at)
            oldest_queued_age = max(0.0, (now - oldest.created_at).total_seconds())
        return QueueMetricsResponse(
            queued=sum(1 for job in jobs if job.status == JobStatus.QUEUED),
            running=sum(1 for job in jobs if job.status == JobStatus.RUNNING),
            succeeded=sum(1 for job in jobs if job.status == JobStatus.SUCCEEDED),
            failed=sum(1 for job in jobs if job.status == JobStatus.FAILED),
            dead_letter=sum(1 for job in jobs if job.status == JobStatus.DEAD_LETTER),
            oldest_queued_age_seconds=oldest_queued_age,
        )
