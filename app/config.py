from typing import Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "SHS Agent API"
    api_prefix: str = "/v1"
    default_vision_confidence_threshold: float = 0.65
    repository_backend: str = "memory"
    database_url: Optional[str] = None
    api_key: str = "dev-api-key"
    admin_api_key: str = "dev-admin-key"
    max_body_bytes: int = 262144
    tool_rate_limit_max_requests: int = 30
    tool_rate_limit_window_seconds: int = 60
    job_queue_backend: str = "auto"
    enable_background_worker: bool = False
    worker_poll_interval_seconds: float = 1.0
    worker_retry_base_delay_seconds: float = 1.0
    worker_retry_max_delay_seconds: float = 30.0
    db_pool_min_size: int = 2
    db_pool_max_size: int = 20
    twilio_auth_token: Optional[str] = None
    deepgram_api_key: Optional[str] = None
    deepgram_model: str = "nova-3"
    elevenlabs_api_key: Optional[str] = None
    elevenlabs_voice_id: Optional[str] = None
    elevenlabs_model_id: str = "eleven_multilingual_v2"
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com"
    openai_tts_model: str = "gpt-4o-mini-tts"
    openai_tts_voice: str = "alloy"
    escalation_webhook_url: Optional[str] = None

    model_config = SettingsConfigDict(env_prefix="SHS_", env_file=".env")

    @field_validator("repository_backend")
    @classmethod
    def validate_repository_backend(cls, value: str) -> str:
        normalized = value.lower()
        if normalized not in {"memory", "postgres"}:
            raise ValueError("repository_backend must be either 'memory' or 'postgres'")
        return normalized

    @field_validator("max_body_bytes")
    @classmethod
    def validate_max_body_bytes(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("max_body_bytes must be greater than 0")
        return value

    @field_validator("tool_rate_limit_max_requests", "tool_rate_limit_window_seconds")
    @classmethod
    def validate_positive_limits(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("rate limit settings must be greater than 0")
        return value

    @field_validator("job_queue_backend")
    @classmethod
    def validate_job_queue_backend(cls, value: str) -> str:
        normalized = value.lower()
        if normalized not in {"auto", "memory", "postgres"}:
            raise ValueError(
                "job_queue_backend must be one of: 'auto', 'memory', 'postgres'"
            )
        return normalized

    @field_validator("worker_poll_interval_seconds")
    @classmethod
    def validate_worker_poll_interval(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("worker_poll_interval_seconds must be greater than 0")
        return value

    @field_validator("worker_retry_base_delay_seconds", "worker_retry_max_delay_seconds")
    @classmethod
    def validate_retry_delays(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("worker retry delays must be greater than 0")
        return value

    @field_validator("db_pool_min_size", "db_pool_max_size")
    @classmethod
    def validate_pool_size(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("db pool sizes must be greater than 0")
        return value


settings = Settings()


def validate_runtime_settings() -> None:
    if settings.repository_backend == "postgres" and not settings.database_url:
        raise RuntimeError(
            "SHS_DATABASE_URL must be set when SHS_REPOSITORY_BACKEND=postgres."
        )
    if settings.job_queue_backend == "postgres" and not settings.database_url:
        raise RuntimeError(
            "SHS_DATABASE_URL must be set when SHS_JOB_QUEUE_BACKEND=postgres."
        )
    if settings.worker_retry_max_delay_seconds < settings.worker_retry_base_delay_seconds:
        raise RuntimeError(
            "SHS_WORKER_RETRY_MAX_DELAY_SECONDS must be >= SHS_WORKER_RETRY_BASE_DELAY_SECONDS."
        )
    if settings.db_pool_max_size < settings.db_pool_min_size:
        raise RuntimeError(
            "SHS_DB_POOL_MAX_SIZE must be >= SHS_DB_POOL_MIN_SIZE."
        )
