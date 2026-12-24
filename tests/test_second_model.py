"""Changing to the second model with one setting: the app, the agents and the agent service all follow."""
import asyncio
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from carepath_common.providers import at_providers, listed
from carepath_common.settings import file_values
from features.agents import Settings as AgentSettings
from service_chat.config import Settings as ChatSettings
from service_chat.services import scope
from service_chat.services.hf_client import Generated

ROOT = Path(__file__).parent.parent
VALUES = file_values()


@pytest.fixture(autouse=True)
def plain(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # No .env
    for name in ("HF_CHAT_MODEL", "HF_FALLBACK_PROVIDERS", "AGENT_MODEL", "USE_SECOND_MODEL"):
        monkeypatch.delenv(name, raising=False)


def test_the_first_model_is_used_and_the_second_is_from_another_maker():
    assert VALUES["USE_SECOND_MODEL"] is False
    assert ChatSettings().HF_CHAT_MODEL == VALUES["HF_CHAT_MODEL"] and AgentSettings().AGENT_MODEL == VALUES["AGENT_MODEL"]
    makers = {VALUES[name].partition("/")[0] for name in ("HF_CHAT_MODEL", "AGENT_MODEL")}
    assert VALUES["SECOND_MODEL"].partition("/")[0] not in makers
    assert len(at_providers(VALUES["SECOND_MODEL"], listed(VALUES["SECOND_FALLBACK_PROVIDERS"]))) >= 2


def test_one_setting_changes_the_chat_and_the_agents(monkeypatch):
    monkeypatch.setenv("USE_SECOND_MODEL", "true")
    chat, agents = ChatSettings(), AgentSettings()
    assert chat.HF_CHAT_MODEL == agents.AGENT_MODEL == VALUES["SECOND_MODEL"]
    assert chat.HF_FALLBACK_PROVIDERS == agents.HF_FALLBACK_PROVIDERS == VALUES["SECOND_FALLBACK_PROVIDERS"]


@pytest.mark.skipif(not (shutil.which("bash") and shutil.which("jq")), reason="needs bash and jq")
@pytest.mark.parametrize("env", [{}, {"USE_SECOND_MODEL": "true"}], ids=["first", "second"])
def test_the_agent_service_gets_the_same_model_as_the_app(env, tmp_path):
    """The part of scripts/cloudrun.sh that chooses it, with a target of our own."""
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "targets.json").write_text(json.dumps({"t": {"env": env}}))
    shutil.copy(ROOT / "config.yaml", tmp_path)
    script = (ROOT / "scripts" / "cloudrun.sh").read_text()
    setting = re.search(r"^setting\(\) \{.*?^\}", script, re.MULTILINE | re.DOTALL)[0]
    choice = re.search(r'^ *if \[ "\$\(setting USE_SECOND_MODEL.*?^ *BACKUP=[^\n]*', script, re.MULTILINE | re.DOTALL)[0]
    done = subprocess.run(["bash", "-euo", "pipefail", "-c", f'TARGET=t\n{setting}\n{choice}\necho "$MODEL ${{MODEL%:*}}:$BACKUP"'],
                          cwd=tmp_path, capture_output=True, text=True, check=True)
    model, fallbacks = ("SECOND_MODEL", "SECOND_FALLBACK_PROVIDERS") if env else ("AGENT_MODEL", "HF_FALLBACK_PROVIDERS")
    assert done.stdout.split() == at_providers(VALUES[model], listed(VALUES[fallbacks]))[:2]


@pytest.mark.parametrize("text, kind", [("record", "record"), ("**record**\n\nThe user is asking", "record"), ("Other.", "other"), ("I think\nother", None)])
def test_the_check_of_a_question_understands_a_model_that_says_more(text, kind, monkeypatch):
    async def said(*_, **__):
        return Generated(text, "m", "p", 0.0)
    monkeypatch.setattr(scope, "generate_hosted", said)
    check = asyncio.run(scope.check("hosted", "what is this about"))
    assert (check.kind, check.failed) == (kind, kind is None)
