"""The agent service's settings. The model's come from config.yaml and the environment, as the app's do."""
from pathlib import Path

from pydantic import field_validator

from carepath_common.settings import AppSettings

ROOT = Path(__file__).resolve().parent.parent
MIN_KEY = 32  # Characters, as features/agents/service_client.py asks for


class Settings(AppSettings):
    TEMPORAL_ADDRESS: str = "localhost:7233"
    TEMPORAL_NAMESPACE: str = "carepath"
    TASK_QUEUE: str = "carepath-cases"
    AGENTS_APP_KEY: str  # The app shows this to the service
    AGENTS_PASS_KEY: str  # It signs each tool call
    AGENTS_TOOLS_URL: str  # The app's address for tools, ending in /agent-tools
    AGENTS_CLIENT: str = "carepath"
    AGENTS_FILE: str = str(ROOT / "agents" / "agents.json")
    AGENTS_APPROVAL_HOURS: float = 72  # A case that nobody decides on by then stops
    AGENTS_USD_PER_RUN: float = 0.01
    AGENTS_MODEL_CALLS_PER_RUN: int = 12
    AGENTS_RUNS_PER_DAY: int = 100  # Money: ask Joe before raising these
    AGENTS_RUNS_PER_MINUTE: int = 20
    AGENTS_RETRY_SECONDS: float = 1.0  # Before the first retry of a model or tool call. It doubles after that

    # The model, as features/agents/model.py's make_model wants it
    AGENT_MODEL_PROVIDER: str = "huggingface"
    DEFAULT_LLM_MODE: str = "hosted"
    HF_API_TOKEN: str = ""  # Without it (and without Bedrock), the scripted model answers
    AGENT_MODEL: str
    AGENT_REASONING_EFFORT: str
    HF_FALLBACK_PROVIDERS: str
    USE_SECOND_MODEL: bool  # carepath_common/settings.py puts it in the first one's place
    SECOND_MODEL: str
    SECOND_FALLBACK_PROVIDERS: str
    BEDROCK_MODEL: str = ""
    BEDROCK_REGION: str = ""
    BEDROCK_ROLE_ARN: str = ""

    @field_validator("AGENTS_APP_KEY", "AGENTS_PASS_KEY")
    @classmethod
    def _long_enough(cls, key: str) -> str:
        if len(key.strip()) < MIN_KEY:  # Better no start than a key that can be guessed. The message never holds the value
            raise ValueError(f"needs at least {MIN_KEY} characters")
        return key.strip()

    model_config = {**AppSettings.model_config, "hide_input_in_errors": True}
