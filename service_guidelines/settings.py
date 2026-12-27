"""The service's settings, from the environment, .env, files in SECRETS_DIR and config.yaml, as for the other services."""
import os

from pydantic import field_validator

from carepath_common.settings import AppSettings

# The embedding model's library would report to Microsoft. It reads this when it's first imported, which is later than here
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")

MIN_KEY = 32  # Characters


class Settings(AppSettings):
    GUIDE_MODEL: str
    GUIDE_FALLBACK_PROVIDERS: str
    GUIDE_REASONING_EFFORT: str
    GUIDE_USD_PER_MILLION_IN: float
    GUIDE_USD_PER_MILLION_OUT: float
    GUIDE_ASKS_PER_MINUTE: int
    GUIDE_ASKS_PER_DAY_PER_VISITOR: int
    GUIDE_ASKS_PER_DAY: int
    GUIDE_SEARCHES_PER_MINUTE: int
    GUIDE_SEARCHES_PER_DAY: int
    GUIDE_MAX_USD_PER_ASK: float
    GUIDE_USD_PER_DAY: float
    GUIDE_KEY_DAYS: int
    GUIDE_KEYS_PER_DAY: int
    GUIDE_KEYS_PER_DAY_PER_VISITOR: int

    GUIDE_DATABASE_URL: str = ""
    GUIDE_SCHEMA: str = "guidelines"  # Another one for tests
    GUIDE_APP_KEY: str = ""  # The service doesn't start without it. The load script has no use for it
    GUIDE_LLM_MODE: str = ""  # "mock": the script, also when there is a token
    GUIDE_PUBLIC_URL: str = "http://localhost:8020"  # Where MCP clients reach this service. Its host is the only one /mcp accepts, with localhost
    HF_API_TOKEN: str = ""
    TRUST_X_FORWARDED_FOR: bool = False  # Only behind a proxy that appends the real client address
    MODEL_CACHE_DIR: str = "./models"

    @field_validator("GUIDE_APP_KEY")
    @classmethod
    def _long_enough(cls, key: str) -> str:
        key = key.strip()
        if key and len(key) < MIN_KEY:  # Better no start than a key that can be guessed. The message never holds the value
            raise ValueError(f"needs at least {MIN_KEY} characters")
        return key

    model_config = {**AppSettings.model_config, "hide_input_in_errors": True}
