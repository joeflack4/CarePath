"""The CloudFront functions of the AWS front door, run under node with a few requests. Skipped without node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

FUNCTIONS = Path(__file__).parent.parent / "infra" / "terraform" / "modules" / "front_door" / "functions"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

# Loads a function's file as CloudFront does (it defines "handler"), and gives it each request
RUN = """
const [code, events] = JSON.parse(require("fs").readFileSync(0, "utf8"));
const handler = new Function(code + "; return handler;")();
process.stdout.write(JSON.stringify(events.map((request) => handler({ request }))));
"""


def answers(name, *uris, headers=None):
    requests = [{"method": "GET", "uri": uri, "headers": headers or {}, "querystring": {}} for uri in uris]
    done = subprocess.run(["node", "-e", RUN], input=json.dumps([(FUNCTIONS / f"{name}.js").read_text(), requests]),
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def uris(name, *asked):
    return [answer.get("uri", answer.get("statusCode")) for answer in answers(name, *asked)]


def test_the_api_loses_its_prefix():
    assert uris("api", "/api/patients", "/api/triage", "/api", "/api/", "/apix") == ["/patients", "/triage", "/", "/", "/apix"]


def test_the_way_back_for_the_agents_is_not_under_api():
    assert uris("api", "/api/agent-tools/read", "/api/agent-model/v1/chat/completions", "/api/agent-tools", "/api//agent-tools/x",
                "/api/agent%2Dtools/x", "/api/%61gent-model/x", "/api/agent-tools%2Fx", "/api/%zz") == [404] * 8
    assert uris("api", "/api/agents/cases", "/api/agent-toolsmith") == ["/agents/cases", "/agent-toolsmith"]


@pytest.mark.parametrize("name", ["api", "plain"])
def test_the_service_token_never_comes_from_outside(name):
    [request] = answers(name, "/api/chat-logs", headers={"x-service-token": {"value": "guess"}, "cookie": {"value": "kept"}})
    assert request["headers"] == {"cookie": {"value": "kept"}}


def test_the_agent_service_loses_its_prefix():
    assert uris("agents", "/agents-service/v1/runs", "/agents-service/api/health", "/agents-service") == ["/v1/runs", "/api/health", "/"]


def test_a_page_that_is_not_a_file_gets_the_app():
    assert uris("page", "/", "/patients/P1", "/assets/index-1a.js", "/favicon.ico") == ["/index.html", "/index.html", "/assets/index-1a.js",
                                                                                      "/favicon.ico"]


def test_nothing_is_a_404():
    assert uris("nothing", "/anything", "/api/health") == [404, 404]
