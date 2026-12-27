import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("aws_tunnel", Path(__file__).parent.parent / "scripts" / "aws_tunnel.py")
tunnel = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tunnel)
DATA, CHAT = 18001, 18002


def test_paths_go_where_the_front_door_sends_them():
    assert tunnel.service("/api/auth/login") == (DATA, "/auth/login")
    assert tunnel.service("/api/triage") == (CHAT, "/triage")
    assert tunnel.service("/api/llm-modes?x=1") == (CHAT, "/llm-modes?x=1")
    assert tunnel.service("/fhir/Patient/1") == (DATA, "/fhir/Patient/1")
    assert tunnel.service("/growth-chart/launch.html") == (DATA, "/growth-chart/launch.html")
    assert tunnel.service("/agents")[0] is None and tunnel.service("/assets/index.js")[0] is None
