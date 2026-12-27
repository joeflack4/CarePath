"""The hub's settings, from the environment, .env and files in SECRETS_DIR, as for the other services."""
from pydantic import field_validator

from carepath_common.settings import AppSettings

MIN_KEY = 32  # Characters


class Settings(AppSettings):
    HUB_DATABASE_URL: str
    HUB_APP_KEY: str = ""  # Only the API needs it: the steps have no use for it
    HUB_KAFKA: str = "localhost:9092"
    HUB_MLLP_PORT: int = 0  # 0: off
    HUB_KAFKA_KEEPS: bool = False  # False: Kafka starts empty, so what was queued is queued again at a start
    HUB_AIRFLOW_URL: str = ""
    HUB_MAX_FILE_BYTES: int  # In config.yaml, as the app has the same limit
    HUB_MAX_RECORDS_PER_FILE: int = 200
    HUB_MAX_RECORDS_PER_WORKSPACE: int = 1000
    HUB_KEEP_DAYS: int = 7
    HUB_DBT_TARGET: str = "service_hub/dbt/target"  # Where dbt leaves run_results.json and manifest.json

    @field_validator("HUB_APP_KEY")
    @classmethod
    def _long_enough(cls, key: str) -> str:
        key = key.strip()
        if key and len(key) < MIN_KEY:  # Better no start than a key that can be guessed. The message never holds the value
            raise ValueError(f"needs at least {MIN_KEY} characters")
        return key

    model_config = {**AppSettings.model_config, "hide_input_in_errors": True}
