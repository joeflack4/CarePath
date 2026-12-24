#!/usr/bin/env python3
"""
Check that every provider the app names still offers its model on the Hugging Face router, and that no model is about to be retired.

A fallback can hide a provider that has dropped the model, until the fallback is in trouble too. Looks at the first and the second
model, from config.yaml and the settings in deploy/targets.json. Both lists are public, so this costs nothing and needs no token.

The router's own list has no end dates. OpenRouter's has, and the router passes requests on through it. A date there means that
OpenRouter stops then, and usually everybody else soon. What to do: docs/runbook.md
"""
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from carepath_common.providers import at_providers, listed  # noqa: E402
from carepath_common.settings import file_values  # noqa: E402

MODELS = "https://router.huggingface.co/v1/models"
END_DATES = "https://openrouter.ai/api/v1/models"
SOON = 14  # Days. The daily run fails each day from then on, and before that only on Mondays, since each failure sends an email


def named() -> list[str]:
    """Each "model:provider" that the chat or the agents may ask."""
    env = json.loads((ROOT / "deploy" / "targets.json").read_text())["cloudrun"]["env"]

    values = file_values()

    def setting(name):
        return env.get(name, values[name])

    first, second = listed(setting("HF_FALLBACK_PROVIDERS")), listed(setting("SECOND_FALLBACK_PROVIDERS"))
    return sorted({*at_providers(setting("HF_CHAT_MODEL"), first), *at_providers(setting("AGENT_MODEL"), first),
                   *at_providers(setting("SECOND_MODEL"), second)})


def missing(wanted: list[str], models: list[dict]) -> list[str]:
    offered = {f"{model['id']}:{provider['provider']}" for model in models
               for provider in model.get("providers", []) if provider.get("status") == "live"}
    return [name for name in wanted if name not in offered]


def ending(wanted: list[str], models: list[dict]) -> dict[str, date]:
    """The models among these that have an end date. A model can be there more than once, for example also in a free version."""
    names, found = {name.partition(":")[0].lower() for name in wanted}, {}
    for model in models:
        name = (model.get("hugging_face_id") or "").lower()
        if name in names and ":" not in model["id"] and model.get("expiration_date"):
            found[model["hugging_face_id"]] = date.fromisoformat(model["expiration_date"][:10])
    return found


def fetch(url: str) -> list[dict] | None:
    try:
        response = httpx.get(url, timeout=30)
        response.raise_for_status()
        return response.json()["data"]
    except (httpx.HTTPError, ValueError, KeyError) as error:
        print(f"::warning::Could not read {url} ({type(error).__name__}), so that part wasn't checked")
        return None


def check_end_dates(wanted: list[str], today: date) -> bool:
    """Warns about each model that will be retired. Returns whether that should fail the run today."""
    models = fetch(END_DATES)
    if models is None:
        return False
    try:
        ends = ending(wanted, models)
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        print(f"::warning::The list with end dates can't be read ({type(error).__name__})")
        return False
    for model, day in ends.items():
        print(f"::warning::{model} will be retired on {day}, in {(day - today).days} days. What to do: docs/runbook.md, 'When a model goes away'")
    if not ends:
        print("no end date is known for any of them")
    return any((day - today).days <= SOON or today.weekday() == 0 for day in ends.values())


def main():
    wanted = named()
    retired = check_end_dates(wanted, datetime.now(timezone.utc).date())
    models = fetch(MODELS)
    if models is None:
        return int(retired)
    gone = missing(wanted, models)
    for name in wanted:
        print(f"{'NOT OFFERED' if name in gone else 'offered'}\t{name}")
    for name in gone:
        model, _, provider = name.partition(":")
        print(f"::warning::{provider} no longer offers {model}. If it's the model in use, it may still answer through another provider.")
    return int(bool(gone) or retired)


if __name__ == "__main__":
    sys.exit(main())
