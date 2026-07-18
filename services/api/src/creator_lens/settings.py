from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../../.env", ".env"),
        env_prefix="CREATOR_LENS_",
        extra="ignore",
    )

    env: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8020
    database_url: str = "sqlite+aiosqlite:///./data/creator_lens.db"
    redis_url: str = "redis://localhost:6380/0"
    s3_endpoint: str = "http://localhost:9000"
    s3_access_key: str = "creator_lens"
    s3_secret_key: str = "creator_lens_dev_only"
    s3_bucket: str = "creator-lens"
    max_active_videos: int = Field(default=5, ge=1, le=5)
    max_gpu_asr_jobs: int = Field(default=1, ge=1, le=1)
    max_upload_files: int = Field(default=100, ge=1, le=500)
    max_upload_file_bytes: int = Field(default=2 * 1024**3, ge=1024)
    max_upload_total_bytes: int = Field(default=8 * 1024**3, ge=1024)
    asr_model: str = "Qwen/Qwen3-ASR-1.7B"
    aligner_model: str = "Qwen/Qwen3-ForcedAligner-0.6B"
    asr_fallback_model: str = "Qwen/Qwen3-ASR-0.6B"
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_model: str = "qwen-plus"
    llm_api_key: str | None = None
    llm_timeout_seconds: float = Field(default=90, ge=10, le=180)
    embedding_model: str = "qwen3.7-text-embedding"
    embedding_dimensions: int = Field(default=256, ge=64, le=2048)
    content_review_enabled: bool = True
    content_review_min_knowledge_value: float = Field(default=0.55, ge=0, le=1)
    cloud_asr_model: str = "qwen3-asr-flash-filetrans"
    cloud_asr_poll_interval_seconds: float = Field(default=5, ge=1, le=30)
    cloud_asr_timeout_seconds: float = Field(default=7200, ge=60, le=21600)
    oss_endpoint: str = "https://oss-cn-beijing.aliyuncs.com"
    oss_bucket: str | None = None
    oss_access_key_id: str | None = None
    oss_access_key_secret: str | None = None
    cloud_audio_url_ttl_seconds: int = Field(default=86400, ge=3600, le=172800)
    data_dir: str = "./data"


@lru_cache
def get_settings() -> Settings:
    return Settings()
