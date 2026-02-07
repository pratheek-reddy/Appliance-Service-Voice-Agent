from functools import lru_cache
from typing import Optional

from app.config import settings
from app.jobs.base import JobQueueStore
from app.jobs.in_memory import InMemoryJobQueueStore
from app.jobs.postgres import PostgresJobQueueStore
from app.repositories.base import CaseRepository
from app.repositories.in_memory import InMemoryRepository
from app.repositories.postgres import PostgresRepository
from app.services.background_worker import BackgroundWorkerRunner
from app.services.handoff import HandoffService
from app.services.llm_rewriter import OpenAIResponseRewriter, ResponseRewriter
from app.services.orchestrator import OrchestratorService
from app.services.voice_agent import VoiceAgentService
from app.services.worker import WorkerService
from app.voice.base import VoiceSessionStore
from app.voice.audio_store import InMemoryAudioStore
from app.voice.in_memory import InMemoryVoiceSessionStore
from app.voice.providers import DeepgramElevenLabsProvider, MockSpeechProvider, SpeechProvider
from app.voice.providers import DeepgramOpenAIProvider

try:
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool
except ImportError:  # pragma: no cover
    dict_row = None
    ConnectionPool = None


@lru_cache(maxsize=1)
def get_db_pool() -> ConnectionPool:
    if ConnectionPool is None or dict_row is None:
        raise RuntimeError(
            "psycopg-pool is required for postgres backend. Install dependencies."
        )
    if not settings.database_url:
        raise RuntimeError("SHS_DATABASE_URL must be set for postgres backend.")
    return ConnectionPool(
        conninfo=settings.database_url,
        min_size=settings.db_pool_min_size,
        max_size=settings.db_pool_max_size,
        kwargs={"autocommit": True, "row_factory": dict_row},
    )


@lru_cache(maxsize=1)
def get_repository() -> CaseRepository:
    backend = settings.repository_backend.lower()
    if backend == "postgres":
        if not settings.database_url:
            raise RuntimeError(
                "SHS_DATABASE_URL must be set when SHS_REPOSITORY_BACKEND=postgres."
            )
        return PostgresRepository(get_db_pool())
    return InMemoryRepository()


@lru_cache(maxsize=1)
def _get_orchestrator() -> OrchestratorService:
    return OrchestratorService(get_repository())


def get_orchestrator() -> OrchestratorService:
    return _get_orchestrator()


@lru_cache(maxsize=1)
def get_job_queue() -> JobQueueStore:
    backend = settings.job_queue_backend.lower()
    if backend == "auto":
        backend = "postgres" if settings.repository_backend == "postgres" else "memory"
    if backend == "postgres":
        if not settings.database_url:
            raise RuntimeError(
                "SHS_DATABASE_URL must be set when SHS_JOB_QUEUE_BACKEND=postgres."
            )
        return PostgresJobQueueStore(get_db_pool())
    return InMemoryJobQueueStore()


@lru_cache(maxsize=1)
def _get_worker() -> WorkerService:
    return WorkerService(
        get_job_queue(),
        get_orchestrator(),
        retry_base_delay_seconds=settings.worker_retry_base_delay_seconds,
        retry_max_delay_seconds=settings.worker_retry_max_delay_seconds,
    )


def get_worker() -> WorkerService:
    return _get_worker()


@lru_cache(maxsize=1)
def get_background_worker_runner() -> BackgroundWorkerRunner:
    return BackgroundWorkerRunner(
        worker=get_worker(),
        poll_interval_seconds=settings.worker_poll_interval_seconds,
    )


@lru_cache(maxsize=1)
def get_voice_session_store() -> VoiceSessionStore:
    return InMemoryVoiceSessionStore()


@lru_cache(maxsize=1)
def get_voice_agent() -> VoiceAgentService:
    return VoiceAgentService(
        store=get_voice_session_store(),
        orchestrator=get_orchestrator(),
        response_rewriter=get_response_rewriter(),
        handoff_service=get_handoff_service(),
    )


@lru_cache(maxsize=1)
def get_audio_store() -> InMemoryAudioStore:
    return InMemoryAudioStore()


@lru_cache(maxsize=1)
def get_speech_provider() -> SpeechProvider:
    if settings.deepgram_api_key and settings.openai_api_key:
        return DeepgramOpenAIProvider(
            deepgram_api_key=settings.deepgram_api_key,
            deepgram_model=settings.deepgram_model,
            openai_api_key=settings.openai_api_key,
            openai_base_url=settings.openai_base_url,
            openai_tts_model=settings.openai_tts_model,
            openai_tts_voice=settings.openai_tts_voice,
        )
    if (
        settings.deepgram_api_key
        and settings.elevenlabs_api_key
        and settings.elevenlabs_voice_id
    ):
        return DeepgramElevenLabsProvider(
            deepgram_api_key=settings.deepgram_api_key,
            deepgram_model=settings.deepgram_model,
            elevenlabs_api_key=settings.elevenlabs_api_key,
            elevenlabs_voice_id=settings.elevenlabs_voice_id,
            elevenlabs_model_id=settings.elevenlabs_model_id,
        )
    return MockSpeechProvider()


@lru_cache(maxsize=1)
def get_response_rewriter() -> Optional[ResponseRewriter]:
    if not settings.openai_api_key:
        return None
    return OpenAIResponseRewriter(
        api_key=settings.openai_api_key,
        model=settings.openai_model,
        base_url=settings.openai_base_url,
        timeout_seconds=4.0,
    )


@lru_cache(maxsize=1)
def get_handoff_service() -> HandoffService:
    return HandoffService(settings.escalation_webhook_url)


def close_cached_resources() -> None:
    if get_db_pool.cache_info().currsize:
        pool = get_db_pool()
        pool.close()
    get_background_worker_runner.cache_clear()
    _get_worker.cache_clear()
    get_job_queue.cache_clear()
    _get_orchestrator.cache_clear()
    get_repository.cache_clear()
    get_db_pool.cache_clear()
    get_voice_agent.cache_clear()
    get_voice_session_store.cache_clear()
    get_audio_store.cache_clear()
    get_speech_provider.cache_clear()
    get_response_rewriter.cache_clear()
    get_handoff_service.cache_clear()
