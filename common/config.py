"""Central settings, read from environment variables (see .env.example)."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLM
    # Free, open-source models served locally by Ollama (no API cost).
    # "fake" = deterministic offline stand-in for unit tests and CI.
    llm_model: str = "fake"
    llm_api_base: str | None = None  # e.g. http://ollama:11434
    llm_temperature: float = 0.0
    llm_timeout_s: float = 60.0

    # Storage
    data_dir: Path = Path("data")
    max_upload_mb: int = 10
    max_pages: int = 200

    # MCP
    mcp_url: str = "http://localhost:8000/mcp"
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8000
    tool_timeout_s: float = 15.0
    tool_max_retries: int = 2

    # Agent guards
    max_steps: int = 10
    token_budget: int = 30_000
    search_top_k: int = 5

    # Versions (attached to every span)
    app_version: str = "0.1.0"
    prompt_version: str = "v1"

    # Fault injection for demos and the traffic simulator ("", "timeout", "error")
    fault_search: str = ""
    fault_parse: str = ""

    @property
    def db_path(self) -> Path:
        return self.data_dir / "aidoc.sqlite3"

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"


@lru_cache
def get_settings() -> Settings:
    return Settings()
