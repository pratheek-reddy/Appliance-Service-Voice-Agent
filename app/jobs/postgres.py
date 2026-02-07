from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from typing import Optional
from uuid import UUID

from app.jobs.base import JobQueueStore
from app.models.schemas import AsyncJobRecord, JobStatus, JobType, QueueMetricsResponse

class PostgresJobQueueStore(JobQueueStore):
    def __init__(self, pool: Any) -> None:
        self.pool = pool

    def enqueue(self, job: AsyncJobRecord) -> AsyncJobRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO async_jobs (
                    id, case_id, type, status, idempotency_key,
                    attempt_count, max_attempts, next_run_at,
                    payload, result, error, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s)
                """,
                (
                    job.id,
                    job.case_id,
                    job.type.value,
                    job.status.value,
                    job.idempotency_key,
                    job.attempt_count,
                    job.max_attempts,
                    job.next_run_at,
                    json.dumps(job.payload),
                    json.dumps(job.result) if job.result is not None else None,
                    job.error,
                    job.created_at,
                    job.updated_at,
                ),
            )
        return job

    def claim_next(self) -> Optional[AsyncJobRecord]:
        with self._connect() as conn:
            with conn.transaction():
                row = conn.execute(
                    """
                    WITH next_job AS (
                        SELECT id
                        FROM async_jobs
                        WHERE status = 'QUEUED' AND next_run_at <= NOW()
                        ORDER BY created_at ASC
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    )
                    UPDATE async_jobs j
                    SET status = 'RUNNING', attempt_count = attempt_count + 1, updated_at = NOW()
                    FROM next_job
                    WHERE j.id = next_job.id
                    RETURNING j.*
                    """
                ).fetchone()
        if not row:
            return None
        return self._job_from_row(row)

    def get(self, job_id: UUID) -> Optional[AsyncJobRecord]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM async_jobs WHERE id = %s",
                (job_id,),
            ).fetchone()
        if not row:
            return None
        return self._job_from_row(row)

    def update(self, job: AsyncJobRecord) -> AsyncJobRecord:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE async_jobs
                SET status = %s,
                    result = %s::jsonb,
                    error = %s,
                    attempt_count = %s,
                    max_attempts = %s,
                    next_run_at = %s,
                    updated_at = %s
                WHERE id = %s
                """,
                (
                    job.status.value,
                    json.dumps(job.result) if job.result is not None else None,
                    job.error,
                    job.attempt_count,
                    job.max_attempts,
                    job.next_run_at,
                    job.updated_at,
                    job.id,
                ),
            )
        return job

    def list_dead_letter(self, limit: int = 50) -> list[AsyncJobRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM async_jobs
                WHERE status = 'DEAD_LETTER'
                ORDER BY updated_at DESC
                LIMIT %s
                """,
                (limit,),
            ).fetchall()
        return [self._job_from_row(row) for row in rows]

    def retry_dead_letter(self, job_id: UUID) -> Optional[AsyncJobRecord]:
        with self._connect() as conn:
            with conn.transaction():
                row = conn.execute(
                    """
                    UPDATE async_jobs
                    SET status = 'QUEUED',
                        error = NULL,
                        attempt_count = 0,
                        next_run_at = NOW(),
                        updated_at = NOW()
                    WHERE id = %s AND status = 'DEAD_LETTER'
                    RETURNING *
                    """,
                    (job_id,),
                ).fetchone()
        if not row:
            return None
        return self._job_from_row(row)

    def queue_metrics(self) -> QueueMetricsResponse:
        with self._connect() as conn:
            counts = conn.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE status = 'QUEUED') AS queued,
                    COUNT(*) FILTER (WHERE status = 'RUNNING') AS running,
                    COUNT(*) FILTER (WHERE status = 'SUCCEEDED') AS succeeded,
                    COUNT(*) FILTER (WHERE status = 'FAILED') AS failed,
                    COUNT(*) FILTER (WHERE status = 'DEAD_LETTER') AS dead_letter
                FROM async_jobs
                """
            ).fetchone()
            oldest = conn.execute(
                """
                SELECT EXTRACT(EPOCH FROM (NOW() - MIN(created_at))) AS age_seconds
                FROM async_jobs
                WHERE status = 'QUEUED'
                """
            ).fetchone()

        age = oldest["age_seconds"] if oldest and oldest["age_seconds"] is not None else None
        return QueueMetricsResponse(
            queued=counts["queued"] or 0,
            running=counts["running"] or 0,
            succeeded=counts["succeeded"] or 0,
            failed=counts["failed"] or 0,
            dead_letter=counts["dead_letter"] or 0,
            oldest_queued_age_seconds=float(age) if age is not None else None,
        )

    def _connect(self) -> Any:
        return self.pool.connection()

    def _job_from_row(self, row: dict[str, Any]) -> AsyncJobRecord:
        return AsyncJobRecord(
            id=row["id"],
            case_id=row["case_id"],
            type=JobType(row["type"]),
            status=JobStatus(row["status"]),
            idempotency_key=row["idempotency_key"],
            attempt_count=row["attempt_count"],
            max_attempts=row["max_attempts"],
            next_run_at=row["next_run_at"],
            payload=row["payload"] or {},
            result=row["result"],
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
