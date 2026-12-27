"""deploy/targets.json, the on/off switches."""
import json
import re
from pathlib import Path

from features.agents import Settings as AgentSettings
from features.experiments import Settings as ExperimentSettings
from features.auth import Settings as AuthSettings
from features.limits import Settings as LimitSettings
from carepath_common.gate import checked_password
from carepath_common.settings import file_values
from service_chat.config import LLM_MODES
from service_chat.config import Settings as ChatSettings
from service_combined.config import Settings as CombinedSettings
from carepath_common.telemetry import Settings as TraceSettings
from service_db_api.config import Settings as DbSettings
from service_hub.settings import Settings as HubSettings

TARGETS = json.loads((Path(__file__).parent.parent / "deploy" / "targets.json").read_text())


def test_switches():
    assert set(TARGETS) == {"aws", "staging", "uat", "cloudrun"}
    assert all(type(target["enabled"]) is bool for target in TARGETS.values())


def test_cloudrun_settings():
    cloudrun = TARGETS["cloudrun"]
    assert re.fullmatch(r"[a-z][a-z0-9-]{0,48}", cloudrun["service"])

    known = set(ChatSettings.model_fields) | set(DbSettings.model_fields) | set(AgentSettings.model_fields) \
        | set(ExperimentSettings.model_fields) | set(TraceSettings.model_fields)
    env, secrets = cloudrun["env"], cloudrun["secrets"]
    assert set(env) | set(secrets) <= known, "misspelled setting"
    assert all(isinstance(value, str) for value in env.values())
    assert env["DEFAULT_LLM_MODE"] in LLM_MODES
    # Runs of experiments cost money. Only our own workflows on main may start them, and the files must exist
    assert "EXPERIMENT_OPEN" not in env
    for workflow in [*env["EXPERIMENT_WORKFLOWS"].split(","), *env["MATCH_CHECK_WORKFLOWS"].split(",")]:
        path = re.fullmatch(r"joeflack4/CarePath/(\.github/workflows/[\w-]+\.yml)@refs/heads/main", workflow)[1]
        assert (Path(__file__).parent.parent / path).exists()
    # Secrets are named here ("secret-name:version"), never written here
    assert not {"HF_API_TOKEN", "MONGODB_URI", "VECTOR_DATABASE_URL", "AGENTS_DATABASE_URL", "TYPESAFE_API_KEY"} & set(env)
    assert all(re.fullmatch(r"[\w-]+:(latest|\d+)", ref) for ref in secrets.values())
    if env["DEFAULT_LLM_MODE"] == "hosted":
        assert "HF_API_TOKEN" in secrets
    if env["DATA_STORE"] == "mongo":
        assert "MONGODB_URI" in secrets


def test_staging_is_closed_and_reaches_nothing_of_the_live_site():
    staging, live = TARGETS["staging"], TARGETS["cloudrun"]
    env = staging["env"]
    assert staging["service"] != live["service"]
    assert env["ENVIRONMENT"] == "staging" and env["DATA_STORE"] == "memory" and env["DEFAULT_LLM_MODE"] == "mock"
    # Its password and its own database, named and never written
    assert staging["secrets"] == {"GATE_PASSWORD": "carepath-staging-password:latest",
                                  "AGENTS_DATABASE_URL": "carepath-staging-database-url:latest"}
    known = set(ChatSettings.model_fields) | set(DbSettings.model_fields) | set(AgentSettings.model_fields) \
        | set(CombinedSettings.model_fields) | set(TraceSettings.model_fields) | set(LimitSettings.model_fields) | set(AuthSettings.model_fields)
    assert set(env) <= known, "misspelled setting"


def test_the_live_site_takes_the_limits_of_config_yaml():
    values = file_values()
    assert not set(TARGETS["cloudrun"]["env"]) & set(values), "one place for each value"
    assert values["TRIAGE_MAX_PER_DAY"] > 0 and values["TRIAGE_MAX_PER_MINUTE"] > 0


def test_every_setting_that_a_target_sets_is_known():
    known = {name for cls in (ChatSettings, DbSettings, AgentSettings, ExperimentSettings, CombinedSettings, TraceSettings, LimitSettings,
                              AuthSettings) for name in cls.model_fields}
    for name, target in TARGETS.items():
        assert set(target.get("env", {})) <= known, f"misspelled setting in {name}"


def test_traces_go_to_google_where_people_use_it():
    assert {name for name, target in TARGETS.items() if target.get("env", {}).get("TRACES") == "gcp"} == {"uat", "cloudrun"}


def test_the_live_site_stays_open():
    live = TARGETS["cloudrun"]
    assert checked_password(live["env"].get("ENVIRONMENT", ""), "") == ""
    assert not {"ENVIRONMENT", "GATE_PASSWORD"} & (set(live["env"]) | set(live["secrets"]))


def test_uat_is_closed_and_shares_no_secret_with_the_live_site():
    uat, live = TARGETS["uat"], TARGETS["cloudrun"]
    env, names = uat["env"], {ref.split(":")[0] for ref in uat["secrets"].values()}
    assert uat["service"] not in (live["service"], TARGETS["staging"]["service"]) and env["ENVIRONMENT"] == "uat"
    assert set(uat["secrets"]) == {"GATE_PASSWORD", "HF_API_TOKEN", "AGENTS_DATABASE_URL"}
    assert all(name.startswith("carepath-uat-") for name in names)
    assert not names & {ref.split(":")[0] for ref in live["secrets"].values()}
    # Only the copy step gets the address of the live database, and it's one that can only read
    assert uat["copy_from"].endswith("-readonly-database-url") and uat["copy_from"] not in names
    # It uses the paid model, so with much smaller limits than the live site
    assert 0 < int(env["TRIAGE_MAX_PER_DAY"]) <= file_values()["TRIAGE_MAX_PER_DAY"] / 10
    assert int(env["AGENT_CASES_PER_DAY"]) <= file_values()["AGENT_CASES_PER_DAY"] / 5
    assert not {"EXPERIMENT_WORKFLOWS", "EXPERIMENT_OPEN", "MATCH_CHECK_WORKFLOWS"} & set(env)  # No runs of experiments, no scheduled check
    known = set(ChatSettings.model_fields) | set(DbSettings.model_fields) | set(AgentSettings.model_fields) \
        | set(CombinedSettings.model_fields) | set(TraceSettings.model_fields) | set(LimitSettings.model_fields)
    assert set(env) <= known, "misspelled setting"


def test_agent_services_have_their_own_keys_and_low_limits():
    staging = TARGETS["staging"]["agents"]  # It asks the app's scripted model. scripts/cloudrun.sh makes its keys
    assert set(staging) == {"enabled", "service", "env"} and TARGETS["staging"]["env"]["DEFAULT_LLM_MODE"] == "mock"
    assert not {"AGENTS_MODEL", "AGENTS_MODEL_URL", "AGENTS_MODEL_API_KEY", "AGENTS_APP_KEY", "AGENTS_PASS_KEY"} & set(staging["env"])
    seen = set()
    for name in ("uat", "cloudrun"):
        target, agents = TARGETS[name], TARGETS[name]["agents"]
        assert type(agents["enabled"]) is bool and agents["env"]["AGENTS_CLIENT"] == "carepath"
        assert re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", agents["identity"])  # Google allows 6 to 30 characters
        assert set(agents["secrets"]) == {"AGENTS_APP_KEY", "AGENTS_PASS_KEY", "AGENTS_DATABASE_URL", "AGENTS_HELP_DATABASE_URL", "AGENTS_MODEL_API_KEY"}
        assert all(re.fullmatch(r"[\w-]+:(latest|\d+)", ref) for ref in agents["secrets"].values())
        assert agents["secrets"]["AGENTS_DATABASE_URL"] != target["secrets"]["AGENTS_DATABASE_URL"]
        assert not set(agents["secrets"].values()) & seen, "UAT and the live site share a secret"
        seen |= set(agents["secrets"].values())
        # Money: ask Joe before raising these
        assert 0 < float(agents["env"]["AGENTS_USD_PER_RUN"]) <= 0.01
        assert 0 < float(agents["env"]["AGENTS_USD_PER_DAY"]) <= 0.5


def test_the_data_hubs_settings_are_known_and_its_cloud_build_makes_both_images():
    for name, target in TARGETS.items():
        assert set(target["ingestion"]["env"]) <= set(HubSettings.model_fields), f"misspelled setting in {name}"
        assert set(target["ingestion"]["secrets"]) == {"HUB_DATABASE_URL", "HUB_APP_KEY"}
    root = Path(__file__).parent.parent
    built = re.findall(r"--target, ([\w-]+),", (root / "deploy" / "cloudbuild-hub.yaml").read_text())
    assert built == ["hub", "hub-airflow"]
    dockerfile = (root / "Dockerfile").read_text()
    assert all(re.search(rf"^FROM \S+ AS {target}$", dockerfile, re.MULTILINE) for target in built)
    # On EKS the hub's command is written again, after the database's address is made: the same as the image's
    module = re.search(r'CMD \["uvicorn", "(service_hub[\w.]*:app)"', dockerfile)[1]
    assert f"exec uvicorn {module} " in (root / "infra" / "terraform" / "modules" / "ingestion" / "main.tf").read_text()
