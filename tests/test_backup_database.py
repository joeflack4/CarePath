"""The nightly backup of the agents' and experiments' database: whole, readable again, and without anything that leads to an address."""
import asyncio
import gzip
import hashlib
import json

import pytest

from scripts import backup_database
from scripts.backup_database import BackupError, load, restore, save
from scripts.copy_to_uat import LEFT_OUT, CopyError
from tests.test_copy_to_uat import databases, rows  # noqa: F401


def test_the_secret_behind_the_address_hashes_is_never_in_a_backup():
    assert set(backup_database.LEFT_OUT) == LEFT_OUT - {"experiment_days"}


@pytest.mark.parametrize("damage", [
    lambda lines: lines[:-1],  # Cut off
    lambda lines: lines[1:],
    lambda lines: [lines[0].replace("finished", "running"), *lines[1:]],
    lambda lines: [],
])
def test_a_damaged_file_is_refused(tmp_path, damage):
    doc = json.dumps({"id": "run", "state": "finished"})
    digest = hashlib.sha256(json.dumps(["experiment_runs", doc]).encode()).hexdigest()
    lines = [json.dumps(["experiment_runs", doc]), json.dumps({"records": 1, "sha256": digest})]
    path = tmp_path / "backup.jsonl.gz"
    path.write_bytes(gzip.compress("\n".join(lines).encode()))
    assert load(path)[0] == [["experiment_runs", doc]]
    path.write_bytes(gzip.compress("\n".join(damage(lines)).encode()))
    with pytest.raises(BackupError, match="whole"):
        load(path)
    path.write_bytes(gzip.compress("\n".join(lines).encode())[:-12])
    with pytest.raises(BackupError, match="whole"):
        load(path)


@pytest.mark.parametrize("action, name", [("save", "SOURCE_DATABASE_URL"), ("restore", "TARGET_DATABASE_URL")])
def test_a_failure_shows_no_address(monkeypatch, capsys, tmp_path, action, name):
    path = tmp_path / "backup.jsonl.gz"
    path.write_bytes(gzip.compress(json.dumps({"records": 0, "sha256": hashlib.sha256().hexdigest()}).encode()))
    monkeypatch.setenv(name, "postgresql://u:s3cret@127.0.0.1:1/x")
    monkeypatch.setattr("sys.argv", ["backup_database.py", action, str(path)])
    assert backup_database.main() == 1
    shown = "".join(capsys.readouterr())
    assert "::error::" in shown and "s3cret" not in shown and "127.0.0.1" not in shown


# With a real Postgres

def test_a_backup_brings_everything_back(databases, tmp_path):  # noqa: F811
    path, before = tmp_path / "backup.jsonl.gz", rows(databases["owner"])
    asyncio.run(save(databases["reader"], path))
    assert b'"salt"' not in gzip.decompress(path.read_bytes())
    with pytest.raises(BackupError, match="isn't empty"):
        asyncio.run(restore(databases["uat"], path))
    assert rows(databases["uat"])[0][1]["id"] == "made in UAT"
    assert asyncio.run(restore(databases["uat"], path, replace=True)) == {"agent_queue": 1, "experiment_runs": 1}
    assert rows(databases["uat"]) == [row for row in before if row[0] != "chat_limit_salts"]
    assert rows(databases["owner"]) == before


def test_only_a_user_that_can_only_read_is_used(databases, tmp_path):  # noqa: F811
    with pytest.raises(CopyError, match="only read"):
        asyncio.run(save(databases["owner"], tmp_path / "backup.jsonl.gz"))
