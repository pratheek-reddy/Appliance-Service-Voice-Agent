from fastapi import APIRouter, Depends

from app.dependencies import get_worker
from app.models.schemas import QueueMetricsResponse
from app.services.worker import WorkerService

router = APIRouter(tags=["metrics"])


@router.get("/metrics/queue", response_model=QueueMetricsResponse)
def queue_metrics(worker: WorkerService = Depends(get_worker)) -> QueueMetricsResponse:
    return worker.queue.queue_metrics()
