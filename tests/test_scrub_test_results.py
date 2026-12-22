"""Nothing that is uploaded from staging's browser tests holds its password."""
import importlib.util
import zipfile
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "scrub_test_results", Path(__file__).parent.parent / "scripts" / "scrub_test_results.py")
scrubber = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scrubber)
PASSWORD = "test-only-gate-password-0123"


@pytest.fixture
def results(tmp_path, monkeypatch):
    folder = tmp_path / "test-results"
    (folder / "one").mkdir(parents=True)
    raw, sent = scrubber.secrets(PASSWORD)
    with zipfile.ZipFile(folder / "one" / "trace.zip", "w", zipfile.ZIP_DEFLATED) as trace:
        trace.writestr("0-trace.network", b'{"name":"Authorization","value":"Basic ' + sent + b'"}')
        trace.writestr("resources/page.html", b"<p>kept</p>")
    (folder / "one" / "error.md").write_bytes(b"used " + raw)
    monkeypatch.setattr("sys.argv", ["scrub_test_results.py", str(folder)])
    monkeypatch.setenv("GATE_PASSWORD", PASSWORD + "\n")
    return folder


def test_the_password_is_taken_out_and_the_rest_stays(results):
    assert scrubber.holds_secret(results, PASSWORD)
    assert scrubber.main() == 0
    assert not scrubber.holds_secret(results, PASSWORD)
    with zipfile.ZipFile(results / "one" / "trace.zip") as trace:
        assert trace.read("resources/page.html") == b"<p>kept</p>" and b"[removed]" in trace.read("0-trace.network")


@pytest.mark.parametrize("trouble", ["no password", "a broken zip", "it stays"])
def test_everything_is_deleted_if_it_cannot_be_cleaned(results, monkeypatch, trouble):
    if trouble == "no password":
        monkeypatch.delenv("GATE_PASSWORD")
    elif trouble == "a broken zip":
        (results / "one" / "trace.zip").write_bytes(b"not a zip")
    else:
        monkeypatch.setattr(scrubber, "scrub", lambda *_: None)
    assert scrubber.main() == 1
    assert not results.exists()
