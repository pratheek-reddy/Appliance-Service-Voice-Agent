from __future__ import annotations

from typing import Optional, Protocol
from uuid import UUID

from app.models.schemas import AsyncJobRecord
from app.models.schemas import QueueMetricsResponse


class JobQueueStore(Protocol):
    def enqueue(self, job: AsyncJobRecord) -> AsyncJobRecord:
        ...

    def claim_next(self) -> Optional[AsyncJobRecord]:
        ...

    def get(self, job_id: UUID) -> Optional[AsyncJobRecord]:
        ...

    def update(self, job: AsyncJobRecord) -> AsyncJobRecord:
        ...

    def list_dead_letter(self, limit: int = 50) -> list[AsyncJobRecord]:
        ...

    def retry_dead_letter(self, job_id: UUID) -> Optional[AsyncJobRecord]:
        ...

    def queue_metrics(self) -> QueueMetricsResponse:
        ...
