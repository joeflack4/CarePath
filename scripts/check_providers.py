#!/usr/bin/env python3
"""
Check that every provider the app names still offers its model on the Hugging Face router.

A fallback can hide a provider that has dropped the model, until the fallback is in trouble too. The router's list is public,
so this costs nothing and needs no token. Looks at the defaults in the code and the settings in deploy/targets.json.
"""
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from carepath_common.providers import FALLBACK_PROVIDERS, at_providers  # noqa: E402
from features.agents import Settings as AgentSettings  # noqa: E402
from service_chat.config import Settings as ChatSettings  # noqa: E402

MODELS = "https://router.huggingface.co/v1/models"


def named() -> list[str]:
    """Each "model:provider" that the chat or the agents may ask."""
    env = json.loads((ROOT / "deploy" / "targets.json").read_text())["cloudrun"]["env"]

    def setting(settings, name):
        return env.get(name, settings.model_fields[name].default)

    fallbacks = [name.strip() for name in setting(ChatSettings, "HF_FALLBACK_PROVIDERS").split(",")]
    return sorted({*at_providers(setting(ChatSettings, "HF_CHAT_MODEL"), fallbacks),
                   *at_providers(setting(AgentSettings, "AGENT_MODEL"), FALLBACK_PROVIDERS)})


def missing(wanted: list[str], listed: list[dict]) -> list[str]:
    offered = {f"{model['id']}:{provider['provider']}" for model in listed
               for provider in model.get("providers", []) if provider.get("status") == "live"}
    return [name for name in wanted if name not in offered]


def main():
    wanted = named()
    try:
        response = httpx.get(MODELS, timeout=30)
        response.raise_for_status()
        listed = response.json()["data"]
    except (httpx.HTTPError, ValueError, KeyError) as error:
        print(f"::warning::Could not read the router's list of models ({type(error).__name__}), so nothing was checked")
        return 0
    gone = missing(wanted, listed)
    for name in wanted:
        print(f"{'NOT OFFERED' if name in gone else 'offered'}\t{name}")
    for name in gone:
        model, _, provider = name.partition(":")
        print(f"::warning::{provider} no longer offers {model}. The chat may still answer through another provider.")
    return 1 if gone else 0


if __name__ == "__main__":
    sys.exit(main())
