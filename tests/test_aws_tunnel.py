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


def test_the_data_hub_gets_a_tunnel_only_when_it_is_on_eks():
    def wanted(app, ingestion, enabled=True):
        return set(tunnel.tunnels({"runs_on": {"app": app, "ingestion": ingestion}, "ingestion": {"enabled": enabled}}))

    app = {"db-api-service", "chat-api-service", "temporal-ui"}
    assert wanted("eks", "eks") == app | {"hub"} and wanted("cloudrun", "eks") == {"hub"}
    assert wanted("eks", "eks", enabled=False) == app and wanted("eks", "cloudrun") == app
    assert tunnel.HUB["hub"] == (8010, 8010)
