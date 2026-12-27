"""config.yaml and the settings classes that read it."""
import importlib
import json
import re
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from carepath_common import settings as shared
from carepath_common.settings import AppSettings, file_values

ROOT = Path(__file__).parent.parent
CODE = [path for folder in ("carepath_common", "evals", "features", "scripts", "service_agents", "service_chat", "service_combined", "service_db_api",
                               "service_guidelines")
        for path in (ROOT / folder).rglob("*.py") if "questions" not in path.parts]
for path in CODE:
    if re.search(r"^class \w+\(AppSettings\)", path.read_text(), re.MULTILINE):
        importlib.import_module(".".join(path.relative_to(ROOT).with_suffix("").parts))
CLASSES = AppSettings.__subclasses__()
KNOWN = {name for cls in CLASSES for name in cls.model_fields}
README = (ROOT / "README.md").read_text()
SECTION = README.split("\n### Configuration\n")[1].split("\n### ")[0]


def test_every_settings_class_reads_the_file():
    assert not [path for path in CODE if path.name != "settings.py" and "(BaseSettings)" in path.read_text()]


def test_every_key_is_a_known_setting_and_is_there_once():
    assert set(file_values()) <= KNOWN, "misspelled or unused setting"
    keys = re.findall(r"^  ([A-Z_0-9]+):", shared.CONFIG_FILE.read_text(), re.MULTILINE)
    assert sorted(keys) == sorted(file_values())


def test_no_secret_is_in_the_file():
    assert not [name for name in file_values() if re.search(r"(TOKEN|KEY|PASSWORD|SECRET|URI|URL)$", name)]


def test_a_setting_of_the_file_has_no_default_in_the_code():
    assert not [f"{cls.__module__}.{name}" for cls in CLASSES for name, field in cls.model_fields.items()
                if name in file_values() and not field.is_required()]


class Example(AppSettings):
    LOGIN_MAX_PER_MINUTE: int


@pytest.fixture
def config(tmp_path, monkeypatch):
    """A config.yaml of the test's own, with no .env and no environment variable around it."""
    path = tmp_path / "config.yaml"
    path.write_text("sign_in:\n  LOGIN_MAX_PER_MINUTE: 7\n")
    monkeypatch.setattr(shared, "CONFIG_FILE", path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LOGIN_MAX_PER_MINUTE", raising=False)
    return path


def test_the_order(config, monkeypatch):
    assert Example().LOGIN_MAX_PER_MINUTE == 7
    (config.parent / ".env").write_text("LOGIN_MAX_PER_MINUTE=8\n")
    assert Example().LOGIN_MAX_PER_MINUTE == 8
    monkeypatch.setenv("LOGIN_MAX_PER_MINUTE", "9")
    assert Example().LOGIN_MAX_PER_MINUTE == 9
    assert Example(LOGIN_MAX_PER_MINUTE=10).LOGIN_MAX_PER_MINUTE == 10


def test_a_missing_key_or_file_fails_and_says_what(config):
    config.write_text("sign_in: {}\n")
    with pytest.raises(ValidationError, match=r"Not set: LOGIN_MAX_PER_MINUTE\. The place for it is .*config\.yaml"):
        Example()
    config.unlink()
    with pytest.raises(FileNotFoundError, match=r"config\.yaml"):
        Example()


def test_every_setting_is_documented():
    targets = json.loads((ROOT / "deploy" / "targets.json").read_text())
    written = set(file_values()) | {name for target in targets.values() for key in ("env", "secrets") for name in target.get(key, {})}
    written |= set(re.findall(r"\b[A-Z][A-Z_0-9]+\b", (ROOT / ".env.example").read_text() + SECTION))
    assert not KNOWN - written, "add these to README.md's Configuration section"


def test_the_readme_shows_the_present_values():
    values = file_values()
    rows = re.findall(r"^\| `([A-Z_0-9]+)` \| `([^`]*)` \|", SECTION, re.MULTILINE)
    shown = {name: value for name, value in rows if name in values}
    assert len(shown) >= 9, "the table of the settings people ask about is gone"
    assert shown == {name: str(values[name]) for name in shown}
