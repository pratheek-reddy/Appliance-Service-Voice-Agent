from __future__ import annotations

import asyncio
import logging
from typing import Optional

from app.services.worker import WorkerService

logger = logging.getLogger("shs_agent.background_worker")


class BackgroundWorkerRunner:
    def __init__(self, worker: WorkerService, poll_interval_seconds: float) -> None:
        self.worker = worker
        self.poll_interval_seconds = poll_interval_seconds
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()

    async def start(self) -> None:
        if self._task:
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop())
        logger.info('{"event":"background_worker_started"}')

    async def stop(self) -> None:
        if not self._task:
            return
        self._stop_event.set()
        await self._task
        self._task = None
        logger.info('{"event":"background_worker_stopped"}')

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            job = await asyncio.to_thread(self.worker.process_next)
            if not job:
                await asyncio.sleep(self.poll_interval_seconds)
