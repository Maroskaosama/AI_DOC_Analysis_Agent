"""Central settings, read from environment variables (see .env.example)."""
import contextvars
from contextlib import contextmanager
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
    # Local-hardware bounds (evaluation/README.md, "Running on a laptop"). A runaway generation or an
    # oversized prompt can make CPU runs time out, so both are capped instead of raising the timeout.
    llm_max_tokens: int = 1024          # cap on generated tokens per call
    llm_num_ctx: int = 8192             # context window asked from Ollama (fixed, so memory use is predictable)
    llm_max_retries: int = 1            # extra attempts for transient errors (timeout, connection, 5xx)
    llm_retry_backoff_s: float = 2.0    # first backoff; doubles per attempt
    llm_recovery_wait_s: float = 90.0   # how long to wait for the model server to come back before giving up
    llm_retry_repeat_penalty: float = 1.3  # Ollama repeat_penalty for the one retry after a repetition loop

    # Storage
    data_dir: Path = Path("data")
    max_upload_mb: int = 10
    max_pages: int = 200

    # MCP
    mcp_url: str = "http://localhost:8000/mcp"
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8000
    tool_timeout_s: float = 15.0
    llm_tool_timeout_s: float = 120.0   # extract_fields / check_requirements call the model (slow on CPU)
    tool_max_retries: int = 2

    # Business rules for calculate_totals / compare_documents
    price_tolerance: float = 0.005      # currency units; smaller unit price differences are rounding
    amount_tolerance: float = 0.01      # currency units for line totals, subtotals and totals
    total_tolerance_pct: float = 1.0    # total differences above this are critical (escalated)
    extract_max_chars: int = 12_000     # document text sent to the model for extraction
    max_requirements: int = 10          # one model call each; bounded so the tool stays inside its timeout

    # Human approval for record_decision. Empty = a random secret generated in the data volume,
    # shared by the app and MCP containers; nothing secret is committed.
    approval_secret: str = ""
    approval_ttl_s: int = 900

    # Agent guards
    max_steps: int = 10
    token_budget: int = 30_000
    search_top_k: int = 5
    # BM25 indexes each chunk with its document's title line ("INVOICE INV-8792") prepended, so a page-2 chunk
    # still matches the identifier the user asks about (C6: recall@3 0.80 -> 1.00, docs/adr/0004). The returned
    # chunk text and citations are unchanged. false = plain BM25 (the C6 baseline).
    retrieval_title_context: bool = True
    # Input/output guards (common/guards.py, Phase 4). off only for the red-team "before" arm.
    guards: bool = True
    # Parse uploads in a child process with a memory and time limit (POSIX only; on in compose)
    parse_sandbox: bool = False
    parse_timeout_s: float = 60.0
    parse_memory_mb: int = 2048        # address-space cap (virtual); native libraries reserve more than they use

    # Versions (attached to every span)
    app_version: str = "0.1.0"
    prompt_version: str = "v3"

    # Fault injection for demos and the traffic simulator ("", "timeout", "error")
    fault_search: str = ""
    fault_parse: str = ""
    # Extra seconds an injected "timeout" fault sleeps past the tool timeout (the simulator shortens it)
    fault_timeout_extra_s: float = 5.0

    @property
    def db_path(self) -> Path:
        return self.data_dir / "aidoc.sqlite3"

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    def timeout_for(self, tool: str) -> float:
        from common.schemas import LLM_TOOLS

        return self.llm_tool_timeout_s if tool in LLM_TOOLS else self.tool_timeout_s


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Shadow rollout (Phase 3): one task can run with another prompt version than PROMPT_VERSION without
# touching the process-wide settings. agent.prompts and every span read the effective version.
_prompt_override: contextvars.ContextVar[str | None] = contextvars.ContextVar("prompt_override", default=None)


def effective_prompt_version() -> str:
    return _prompt_override.get() or get_settings().prompt_version


@contextmanager
def prompt_version_override(version: str | None):
    token = _prompt_override.set(version)
    try:
        yield
    finally:
        _prompt_override.reset(token)
