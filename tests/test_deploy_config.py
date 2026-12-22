"""deploy/targets.json, the on/off switches."""
import json
import re
from pathlib import Path

from features.agents import Settings as AgentSettings
from features.experiments import Settings as ExperimentSettings
from service_chat.config import LLM_MODES
from service_chat.config import Settings as ChatSettings
from service_db_api.config import Settings as DbSettings

TARGETS = json.loads((Path(__file__).parent.parent / "deploy" / "targets.json").read_text())


def test_switches():
    assert set(TARGETS) == {"aws", "cloudrun"}
    assert all(type(target["enabled"]) is bool for target in TARGETS.values())


def test_cloudrun_settings():
    cloudrun = TARGETS["cloudrun"]
    assert re.fullmatch(r"[a-z][a-z0-9-]{0,48}", cloudrun["service"])

    known = set(ChatSettings.model_fields) | set(DbSettings.model_fields) | set(AgentSettings.model_fields) \
        | set(ExperimentSettings.model_fields)
    env, secrets = cloudrun["env"], cloudrun["secrets"]
    assert set(env) | set(secrets) <= known, "misspelled setting"
    assert all(isinstance(value, str) for value in env.values())
    assert env["DEFAULT_LLM_MODE"] in LLM_MODES
    # Runs of experiments cost money. Only our own workflows on main may start them, and the files must exist
    assert "EXPERIMENT_OPEN" not in env
    for workflow in env["EXPERIMENT_WORKFLOWS"].split(","):
        path = re.fullmatch(r"joeflack4/CarePath/(\.github/workflows/[\w-]+\.yml)@refs/heads/main", workflow)[1]
        assert (Path(__file__).parent.parent / path).exists()
    # Secrets are named here ("secret-name:version"), never written here
    assert not {"HF_API_TOKEN", "MONGODB_URI", "PINECONE_API_KEY", "AGENTS_DATABASE_URL", "TYPESAFE_API_KEY"} & set(env)
    assert all(re.fullmatch(r"[\w-]+:(latest|\d+)", ref) for ref in secrets.values())
    if env["DEFAULT_LLM_MODE"] == "hosted":
        assert "HF_API_TOKEN" in secrets
    if env["DATA_STORE"] == "mongo":
        assert "MONGODB_URI" in secrets
