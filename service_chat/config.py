"""Configuration for service_chat using pydantic-settings."""
from pydantic_settings import BaseSettings

LLM_MODES = ("mock", "gguf", "qwen", "Qwen3-4B-Thinking-2507", "hf-qwen2.5")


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
    DEFAULT_LLM_MODE: str = "hf-qwen2.5"  # "mock", "gguf", "qwen", "Qwen3-4B-Thinking-2507", or "hf-qwen2.5"
    LLM_BACKEND: str = "auto"  # "auto", "transformers", or "gguf" (auto infers from DEFAULT_LLM_MODE)
    MODEL_CACHE_DIR: str = "./models"  # Directory for downloaded models

    # GGUF model settings (for LLM_BACKEND=gguf or LLM_MODE=gguf)
    GGUF_MODEL_REPO: str = "Qwen/Qwen2.5-1.5B-Instruct-GGUF"  # HuggingFace repo
    GGUF_MODEL_FILE: str = "qwen2.5-1.5b-instruct-q4_k_m.gguf"  # Specific GGUF file
    GGUF_N_CTX: int = 4096  # Context window size
    GGUF_N_THREADS: int = 4  # Number of CPU threads
    GGUF_MAX_TOKENS: int = 256  # Max tokens to generate

    # Hugging Face Inference API settings (for DEFAULT_LLM_MODE=hf-qwen2.5)
    HF_API_TOKEN: str = ""  # HuggingFace API token
    HF_QWEN_MODEL_ID: str = "Qwen/Qwen3-30B-A3B-Instruct-2507"  # Any chat model on the HF router
    HF_TIMEOUT_SECONDS: int = 30  # Request timeout
    HF_MAX_NEW_TOKENS: int = 500  # Max tokens to generate. The prompt asks for less, so this is headroom
    HF_TEMPERATURE: float = 0.7  # Sampling temperature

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

    def allowed_llm_modes(self) -> list[str]:
        """The modes callers may pick. The default mode is always allowed."""
        if self.ALLOWED_LLM_MODES.strip() == "*":
            return list(LLM_MODES)
        extra = self.ALLOWED_LLM_MODES or "mock"
        allowed = {self.DEFAULT_LLM_MODE, *(mode.strip() for mode in extra.split(","))}
        return [mode for mode in LLM_MODES if mode in allowed]


# Global settings instance
settings = Settings()
