from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "mortgage-agent"

    llm_base_url: str = "http://localhost:1234/v1"
    llm_api_key: str = "lm-studio"
    llm_model: str = "gemma-4-e4b"
    llm_timeout_s: float = 120.0
    llm_max_retries: int = 3
    confidence_threshold: float = Field(default=0.7, ge=0.0, le=1.0)

    database_url: str = "postgresql://mortgage:mortgage@localhost:5432/mortgage"
    db_pool_min_size: int = Field(default=1, ge=0)
    db_pool_max_size: int = Field(default=10, ge=1)
    db_pool_timeout_s: float = Field(default=5.0, gt=0)
    db_ready_timeout_s: float = Field(default=2.0, gt=0)

    # Зарезервировано для воркера workflow; API пока не подключается к Temporal.
    temporal_host: str = "localhost:7233"
    temporal_task_queue: str = "mortgage-queue"

    @model_validator(mode="after")
    def validate_pool_sizes(self) -> "Settings":
        if self.db_pool_max_size < self.db_pool_min_size:
            raise ValueError("DB_POOL_MAX_SIZE must be greater than or equal to DB_POOL_MIN_SIZE")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
