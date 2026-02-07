import os
import uuid
from pathlib import Path

import pytest
psycopg_pool = pytest.importorskip("psycopg_pool")
psycopg = pytest.importorskip("psycopg")
from psycopg.rows import dict_row

from app.jobs.postgres import PostgresJobQueueStore
from app.models.schemas import (
    AsyncJobRecord,
    CaseCreateRequest,
    JobStatus,
    JobType,
    ToolCallMetadata,
    VisionResultRequest,
)
from app.repositories.postgres import PostgresRepository
from app.services.orchestrator import OrchestratorService
from app.services.worker import WorkerService


def _database_url() -> str:
    return os.getenv("SHS_TEST_DATABASE_URL", "")


pytestmark = pytest.mark.skipif(
    not _database_url(),
    reason="Set SHS_TEST_DATABASE_URL to run Postgres integration tests.",
)


@pytest.fixture
def postgres_pool():
    database_url = _database_url()
    assert database_url
    pool = psycopg_pool.ConnectionPool(
        conninfo=database_url,
        min_size=1,
        max_size=4,
        kwargs={"autocommit": True, "row_factory": dict_row},
    )
    yield pool
    pool.close()


@pytest.fixture
def orchestrator(postgres_pool) -> OrchestratorService:
    repo = PostgresRepository(postgres_pool)
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    with repo._connect() as conn:
        for migration in sorted(migrations_dir.glob("*.sql")):
            conn.execute(migration.read_text(encoding="utf-8"))
        conn.execute("TRUNCATE TABLE async_jobs, tool_calls, case_events, cases CASCADE")
    return OrchestratorService(repo)


def test_postgres_case_persistence_and_idempotency(orchestrator: OrchestratorService) -> None:
    created = orchestrator.create_case(
        CaseCreateRequest(
            appliance_type="oven",
            issue_description="Not heating",
            zip_code="94107",
        )
    )
    case_id = created.id

    result_payload = VisionResultRequest(
        tool=ToolCallMetadata(
            tool_name="vision_analyze",
            idempotency_key=f"it-{uuid.uuid4()}",
            attempt=1,
        ),
        model_guess="GE-JT3000",
        confidence=0.9,
        visible_symptoms=["heating element discoloration"],
        safety_flags=[],
        requires_human_review=False,
    )

    first = orchestrator.submit_vision_result(case_id, result_payload)
    second = orchestrator.submit_vision_result(case_id, result_payload)

    assert first == second
    timeline = orchestrator.timeline(case_id)
    event_types = [event.type.value for event in timeline.events]
    assert event_types.count("TOOL_SUCCEEDED") == 1


def test_postgres_job_queue_worker_flow(
    orchestrator: OrchestratorService, postgres_pool
) -> None:
    queue = PostgresJobQueueStore(postgres_pool)
    worker = WorkerService(queue=queue, orchestrator=orchestrator)

    created = orchestrator.create_case(
        CaseCreateRequest(
            appliance_type="washer",
            issue_description="Not spinning",
            zip_code="78701",
        )
    )
    job = queue.enqueue(
        AsyncJobRecord(
            case_id=created.id,
            type=JobType.VISION_ANALYZE,
            status=JobStatus.QUEUED,
            idempotency_key=f"pg-job-{uuid.uuid4()}",
            payload={},
        )
    )
    processed = worker.process_next()
    assert processed is not None
    assert processed.id == job.id
    assert processed.status == JobStatus.SUCCEEDED
