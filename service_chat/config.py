"""Configuration for service_chat using pydantic-settings."""
from pydantic import field_validator
from pydantic_settings import BaseSettings

LLM_MODES = ("mock", "gguf", "qwen", "Qwen3-4B-Thinking-2507", "hosted")


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # API settings
    CHAT_API_PORT: int = 8002
    DB_API_BASE_URL: str = "http://localhost:8001"
    # Shows the DB API that a request is ours. Required, and the same as the DB API's. Not used by service_combined
    SERVICE_TOKEN: str = ""

    CORS_ORIGINS: str = "*"  # Comma-separated

    # Limits on /triage, which has no sign-in. 0 means no limit.
    TRIAGE_MAX_PER_MINUTE: int = 0  # Per client address
    TRIAGE_MAX_PER_DAY: int = 0  # All clients together
    TRUST_X_FORWARDED_FOR: bool = False  # Only behind a proxy that appends the real client address

    # LLM settings
    ALLOWED_LLM_MODES: str = ""  # Comma-separated modes callers may pick, "*" for all, empty for default + mock
    DEFAULT_LLM_MODE: str = "hosted"  # "mock", "gguf", "qwen", "Qwen3-4B-Thinking-2507", or "hosted"
    LLM_BACKEND: str = "auto"  # "auto", "transformers", or "gguf" (auto infers from DEFAULT_LLM_MODE)
    MODEL_CACHE_DIR: str = "./models"  # Directory for downloaded models

    # GGUF model settings (for LLM_BACKEND=gguf or LLM_MODE=gguf)
    GGUF_MODEL_REPO: str = "Qwen/Qwen2.5-1.5B-Instruct-GGUF"  # HuggingFace repo
    GGUF_MODEL_FILE: str = "qwen2.5-1.5b-instruct-q4_k_m.gguf"  # Specific GGUF file
    GGUF_N_CTX: int = 4096  # Context window size
    GGUF_N_THREADS: int = 4  # Number of CPU threads
    GGUF_MAX_TOKENS: int = 256  # Max tokens to generate

    # Hugging Face Inference Providers settings (for DEFAULT_LLM_MODE=hosted)
    HF_API_TOKEN: str = ""  # HuggingFace API token
    # Any chat model on the HF router, pinned to a provider. Run evals/chat_answers.py before changing it
    HF_CHAT_MODEL: str = "deepseek-ai/DeepSeek-V4.1-Flash-1214:fireworks-ai"
    HF_FALLBACK_PROVIDERS: str = "cloudflare,fireworks-ai"  # Other providers of the same model, tried in this order. Comma-separated
    HF_REASONING_EFFORT: str = "none"  # Hidden thinking is paid for too. Empty for a model that can't switch it off
    HF_TIMEOUT_SECONDS: int = 30  # For one question, with every try
    HF_ATTEMPT_SECONDS: int = 15  # For one try, so that a slow provider leaves time for another
    HF_MAX_NEW_TOKENS: int = 500  # Max tokens to generate. The prompt asks for less, so this is headroom
    # The window that a conversation may use, in tokens. The model's own is many times larger, but nobody needs that here and every
    # question pays for it. At half of this, older turns are summed up (services/shorten.py)
    CHAT_CONTEXT_TOKENS: int = 12000
    HF_TEMPERATURE: float = 0.3  # Low, because answers are about facts in the record

    # Vector DB settings
    VECTOR_MODE: str = "mock"  # "mock" or "pinecone"

    # Pinecone settings (for future use)
    PINECONE_API_KEY: str = ""
    PINECONE_ENVIRONMENT: str = ""
    PINECONE_INDEX_NAME: str = "carepath-documents"

    # Logging
    LOG_LEVEL: str = "INFO"

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"  # Ignore extra env vars from shared .env file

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
