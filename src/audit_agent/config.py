from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="AUDIT_",
        extra="ignore",
    )

    app_name: str = "Agent Audit"
    database_url: str = "sqlite:///./data/audit.db"
    webhook_secret: str = ""
    worker_poll_interval_seconds: float = 2.0
    worker_heartbeat_interval_seconds: int = 30
    run_stale_after_seconds: int = 900
    default_max_attempts: int = 3
    stub_stage_delay_seconds: float = 0.05
    log_level: str = "INFO"

    github_token: str = ""
    github_api_url: str = "https://api.github.com"
    snapshot_max_download_bytes: int = 50 * 1024 * 1024
    snapshot_max_uncompressed_bytes: int = 200 * 1024 * 1024
    snapshot_max_members: int = 10_000
    inventory_max_files: int = 2_000
    inventory_max_file_bytes: int = 200_000
    max_findings_per_scan: int = 200


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
