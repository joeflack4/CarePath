"""Configuration for service_chat using pydantic-settings."""
from pydantic import field_validator

from carepath_common.settings import AppSettings

LLM_MODES = ("mock", "gguf", "qwen", "Qwen3-4B-Thinking-2507", "hosted")


class Settings(AppSettings):
    """Application settings loaded from environment variables."""

    # API settings
    CHAT_API_PORT: int = 8002
    DB_API_BASE_URL: str = "http://localhost:8001"
    # Shows the DB API that a request is ours. Required, and the same as the DB API's. Not used by service_combined
    SERVICE_TOKEN: str = ""

    CORS_ORIGINS: str = "*"  # Comma-separated

    # Limits on /triage, which has no sign-in. 0 means no limit.
    TRIAGE_MAX_PER_MINUTE: int
    TRIAGE_MAX_PER_DAY: int
    TRUST_X_FORWARDED_FOR: bool = False  # Only behind a proxy that appends the real client address

    # LLM settings
    ALLOWED_LLM_MODES: str = ""  # Comma-separated modes callers may pick, "*" for all, empty for default + mock
    DEFAULT_LLM_MODE: str = "hosted"  # "mock", "gguf", "qwen", "Qwen3-4B-Thinking-2507", or "hosted"
    LLM_BACKEND: str = "auto"  # "auto", "transformers", or "gguf" (auto infers from DEFAULT_LLM_MODE)
    MODEL_CACHE_DIR: str = "./models"  # Directory for downloaded models

    # GGUF model settings (for LLM_BACKEND=gguf or LLM_MODE=gguf). Fields without a default are set in config.yaml
    GGUF_MODEL_REPO: str
    GGUF_MODEL_FILE: str
    GGUF_N_CTX: int
    GGUF_N_THREADS: int = 4  # Number of CPU threads
    GGUF_MAX_TOKENS: int

    # Hugging Face Inference Providers settings (for DEFAULT_LLM_MODE=hosted)
    HF_API_TOKEN: str = ""  # HuggingFace API token
    HF_CHAT_MODEL: str
    HF_FALLBACK_PROVIDERS: str
    USE_SECOND_MODEL: bool  # carepath_common/settings.py puts it in the first one's place
    SECOND_MODEL: str
    SECOND_FALLBACK_PROVIDERS: str
    HF_REASONING_EFFORT: str
    HF_TIMEOUT_SECONDS: int
    HF_ATTEMPT_SECONDS: int
    HF_MAX_NEW_TOKENS: int
    HF_TEMPERATURE: float
    CHAT_CONTEXT_TOKENS: int  # What a conversation may use of the window. At half of it, older turns are summed up (services/shorten.py)

    # Search by meaning in documents and visit notes (docs/design-search.md). Off: nothing of it is loaded
    ENABLE_VECTOR_CONTEXT: bool = False
    VECTOR_DATABASE_URL: str = ""  # Postgres with pgvector. A secret
    VECTOR_TOP_K: int  # The most passages added to a question
    VECTOR_TIMEOUT_SECONDS: float  # After this, the question is answered without them

    # Tools over MCP that read what the prompt leaves out (docs/design-tools.md). Off: nothing of it is loaded
    ENABLE_CHAT_TOOLS: bool = False
    CHAT_TOOL_MAX_STEPS: int  # Rounds of looking up for one question
    CHAT_TOOL_MAX_CALLS: int  # Lookups for one question
    CHAT_TOOL_SECONDS: float  # For all of it. After this, the question is answered without tools
    CHAT_TOOL_ATTEMPT_SECONDS: float  # For one try of a call with tools
    CHAT_TOOL_RESULT_CHARACTERS: int  # Of one result
    CHAT_TOOL_MAX_COST_USD: float  # For the calls that answer one question, with tools and without

    # Logging
    LOG_LEVEL: str = "INFO"

    @field_validator("DEFAULT_LLM_MODE")
    @classmethod
    def rename_old_mode(cls, mode: str) -> str:
        """The hosted mode used to have the name of its first model. Older .env files still say so."""
        return "hosted" if mode == "hf-qwen2.5" else mode

    def allowed_llm_modes(self) -> list[str]:
        """The modes callers may pick. The default mode is always allowed."""
        if self.ALLOWED_LLM_MODES.strip() == "*":
            return list(LLM_MODES)
        extra = self.ALLOWED_LLM_MODES or "mock"
        allowed = {self.DEFAULT_LLM_MODE, *(mode.strip() for mode in extra.split(","))}
        return [mode for mode in LLM_MODES if mode in allowed]


# Global settings instance
settings = Settings()
