import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import cases, health, jobs, metrics, voice
from app.config import settings, validate_runtime_settings
from app.dependencies import close_cached_resources, get_background_worker_runner
from app.middleware import ApiKeyMiddleware, MaxBodySizeMiddleware, RequestContextMiddleware, ToolRateLimitMiddleware

def _setup_logging() -> None:
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(message)s")

    os.makedirs("logs", exist_ok=True)
    log_path = os.path.join("logs", "voice_agent.log")

    has_stream = any(isinstance(h, logging.StreamHandler) for h in root_logger.handlers)
    has_file = any(
        isinstance(h, logging.FileHandler) and getattr(h, "baseFilename", "") == os.path.abspath(log_path)
        for h in root_logger.handlers
    )
    if not has_stream:
        stream_handler = logging.StreamHandler()
        stream_handler.setLevel(logging.INFO)
        stream_handler.setFormatter(formatter)
        root_logger.addHandler(stream_handler)
    if not has_file:
        file_handler = logging.FileHandler(log_path, mode="w")
        file_handler.setLevel(logging.INFO)
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)


_setup_logging()


@asynccontextmanager
async def lifespan(_: FastAPI):
    validate_runtime_settings()
    runner = None
    if settings.enable_background_worker:
        runner = get_background_worker_runner()
        await runner.start()
    yield
    if runner:
        await runner.stop()
    close_cached_resources()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(RequestContextMiddleware)
app.add_middleware(MaxBodySizeMiddleware)
app.add_middleware(ToolRateLimitMiddleware)
app.add_middleware(ApiKeyMiddleware)
app.include_router(health.router)
app.include_router(cases.router, prefix=settings.api_prefix)
app.include_router(jobs.router, prefix=settings.api_prefix)
app.include_router(metrics.router, prefix=settings.api_prefix)
app.include_router(voice.router, prefix=settings.api_prefix)
