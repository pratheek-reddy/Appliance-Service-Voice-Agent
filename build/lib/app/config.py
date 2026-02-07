from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "SHS Agent API"
    api_prefix: str = "/v1"
    default_vision_confidence_threshold: float = 0.65

    model_config = SettingsConfigDict(env_prefix="SHS_", env_file=".env")


settings = Settings()
