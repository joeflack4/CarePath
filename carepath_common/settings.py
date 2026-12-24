"""
Where settings come from, strongest first: arguments, environment variables, .env, files in SECRETS_DIR, then
config.yaml in the root.

SECRETS_DIR is for AWS, where each secret is a file named after its setting (infra/terraform/modules/app/secrets.tf).
"""
import os
from pathlib import Path
from typing import Any, Dict

import yaml
from pydantic import model_validator
from pydantic_settings import BaseSettings, InitSettingsSource, SecretsSettingsSource, SettingsConfigDict

CONFIG_FILE = Path(__file__).resolve().parent.parent / "config.yaml"


def file_values() -> Dict[str, Any]:
    """The settings of config.yaml. Its groups are only for reading."""
    groups = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8"))
    return {name: value for group in groups.values() for name, value in group.items()}


class AppSettings(BaseSettings):
    """A field without a default has its value in config.yaml."""

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True, extra="ignore")  # .env is shared, so ignore the rest

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings):
        secret_files = SecretsSettingsSource(settings_cls, secrets_dir=os.environ.get("SECRETS_DIR") or None)
        return init_settings, env_settings, dotenv_settings, secret_files, InitSettingsSource(settings_cls, file_values())

    @model_validator(mode="before")
    @classmethod
    def nothing_is_missing(cls, values):
        if missing := [name for name, field in cls.model_fields.items() if field.is_required() and name not in values]:
            raise ValueError(f"Not set: {', '.join(missing)}. The place for it is {CONFIG_FILE}")
        return values

    @model_validator(mode="after")
    def second_model(self):
        """With USE_SECOND_MODEL, the second model takes the first one's place everywhere, so nothing else has to know."""
        if getattr(self, "USE_SECOND_MODEL", False):
            for name in {"HF_CHAT_MODEL", "AGENT_MODEL"} & set(type(self).model_fields):
                setattr(self, name, self.SECOND_MODEL)
            self.HF_FALLBACK_PROVIDERS = self.SECOND_FALLBACK_PROVIDERS
        return self
