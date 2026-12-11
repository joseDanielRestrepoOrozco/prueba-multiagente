import os
from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Keep worker/CLI output clean; the banner is informational only.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")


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
    log_level: str = "INFO"

    github_token: str = ""
    github_api_url: str = "https://api.github.com"
    snapshot_max_download_bytes: int = 50 * 1024 * 1024
    snapshot_max_uncompressed_bytes: int = 200 * 1024 * 1024
    snapshot_max_members: int = 10_000
    inventory_max_files: int = 2_000
    inventory_max_file_bytes: int = 200_000
    max_findings_per_scan: int = 200

    # LLM agent. Empty key disables the agent and keeps the deterministic scan.
    llm_model: str = "gpt-6-luna"
    llm_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("OPENAI_API_KEY", "AUDIT_LLM_API_KEY"),
    )
    llm_base_url: str = ""
    llm_reasoning_effort: str = "low"
    llm_request_limit: int = 24
    llm_tool_calls_limit: int = 60
    llm_output_tokens_limit: int = 8_000
    llm_request_timeout_seconds: float = 240.0

    # Telegram completion notification. Empty token or chat disables it.
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_api_url: str = "https://api.telegram.org"
    # Conversational bot. Comma-separated chat ids; empty falls back to telegram_chat_id.
    telegram_allowed_chat_ids: str = ""
    telegram_poll_timeout_seconds: int = 25
    chat_history_messages: int = 12


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
