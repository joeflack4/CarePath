"""The apps feature: running Node, and passing requests to it. The apps have their own tests in apps/."""
import asyncio
import os
import re
import shutil
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import features.apps
from features.apps.config import Settings
from features.apps.node import NodeProcess
from features.apps.proxy import MAX_BODY_BYTES
from service_combined.app import SECURITY_HEADERS
from service_combined.app import create_app as create_combined_app
from service_combined.config import settings as combined_settings
from service_db_api.app import create_app as create_db_app

ROOT = Path(__file__).parent.parent
BUILT = bool(shutil.which("node")) and (ROOT / "apps/lab-feed/dist/web").exists()

# CI must never skip these
needs_node = pytest.mark.skipif(not BUILT and not os.environ.get("CI"), reason="needs `make install-features`")


@pytest.fixture(params=["aws", "cloudrun"])
def shape(request, monkeypatch, tmp_path):
    """Starts either deployment shape with the given settings."""
    monkeypatch.setattr(combined_settings, "FRONTEND_DIST", str(tmp_path))
    create = create_db_app if request.param == "aws" else create_combined_app

    def start(**values):
        monkeypatch.setattr(features.apps, "settings", Settings(_env_file=None, PORT=None, APPS_ENABLED=True, **values))
        return TestClient(create(), base_url="http://localhost:8080", follow_redirects=False)

    start.prefix = "" if request.param == "aws" else "/api"
    return start


class Upstream(BaseHTTPRequestHandler):
    """Stands in for Node: answers with what it was sent."""

    def do_GET(self):
        self.server.seen.append(self)
        self.send_response(302 if self.path.startswith("/apps/growth-chart/launch") else 200)
        self.send_header("Set-Cookie", "a=1; Path=/apps/growth-chart/")
        self.send_header("Set-Cookie", "b=2; Path=/apps/growth-chart/")
        self.send_header("Location", "https://elsewhere.example.test/authorize?x=1")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


@pytest.fixture
def upstream():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    server.seen = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.url = f"http://127.0.0.1:{server.server_port}"
    yield server
    server.shutdown()


def test_passes_on_status_cookies_redirects_and_headers(shape, upstream):
    with shape(APPS_URL=upstream.url) as client:
        response = client.get("/apps/growth-chart/launch?iss=a%2Fb&launch=1", headers={"Cookie": "sid=x"})
        assert response.status_code == 302
        assert response.headers.get_list("set-cookie") == ["a=1; Path=/apps/growth-chart/", "b=2; Path=/apps/growth-chart/"]
        assert response.headers["location"] == "https://elsewhere.example.test/authorize?x=1"
        assert response.headers["content-security-policy"] == "default-src 'none'"
        seen = upstream.seen[-1]
        assert seen.path == "/apps/growth-chart/launch?iss=a%2Fb&launch=1"
        assert (seen.headers["Cookie"], seen.headers["Host"]) == ("sid=x", "localhost:8080")


def test_visitors_never_get_each_others_cookies(shape, upstream):
    with shape(APPS_URL=upstream.url) as client:
        assert client.get("/apps/growth-chart/").headers.get_list("set-cookie")
        client.cookies.clear()  # Now another visitor
        client.get("/apps/growth-chart/")
        assert "Cookie" not in upstream.seen[-1].headers


@pytest.mark.parametrize("path", [
    "/apps/other/", "/apps/http://example.com/", "/apps//example.com/", "/apps/status", "/apps/growth-chartx/",
])
def test_reaches_only_the_apps(shape, upstream, path):
    with shape(APPS_URL=upstream.url) as client:
        response = client.get(path)
        # On AWS the DB API answers /apps/status itself
        assert response.status_code == 404 or (path == "/apps/status" and not shape.prefix)
        assert all(seen.path == "/status" for seen in upstream.seen)


@pytest.mark.parametrize("path", ["//example.com/", "http://example.com/", "@example.com/", "..%2f..%2fstatus"])
def test_a_path_cannot_change_the_destination(shape, upstream, path):
    with shape(APPS_URL=upstream.url) as client:
        client.get(f"/apps/lab-feed/{path}")
        assert upstream.seen[-1].path == f"/apps/lab-feed/{path}"


def test_other_methods_and_large_bodies_are_refused(shape, upstream):
    with shape(APPS_URL=upstream.url) as client:
        assert client.put("/apps/lab-feed/x").status_code == 405
        assert client.post("/apps/lab-feed/x", content=b"x" * (MAX_BODY_BYTES + 1)).status_code == 413
        assert upstream.seen == []


def test_carepath_works_without_the_apps(shape):
    with shape(APPS_URL="http://127.0.0.1:9") as client:
        assert client.get(f"{shape.prefix}/apps/status").json() == {"available": False}
        assert client.get("/apps/lab-feed/api/patients").json()["error"] == "app_unavailable"
        page = client.get("/apps/lab-feed/", headers={"Accept": "text/html"})
        assert page.status_code == 503
        assert "App not running" in page.text
        assert client.get(f"{shape.prefix}/patients").status_code == 200


@needs_node
def test_a_launch_and_the_feed(shape):
    with shape() as client:
        status = client.get(f"{shape.prefix}/apps/status").json()
        assert status["labFeed"] == {"processed": 51, "rejected": 5, "duplicate": 1}
        assert client.get("/apps/lab-feed").headers["location"] == "/apps/lab-feed/"
        assert client.post("/apps/lab-feed/api/sample-messages").status_code == 202

        iss = status["growthChart"]["iss"]
        assert iss == "http://localhost:8080/apps/growth-chart/mock/fhir"
        url = f"/apps/growth-chart/launch?iss={iss}&launch=demo-boy"
        for _ in range(3):
            url = client.get(url).headers["location"]
        assert url == "/apps/growth-chart/"
        assert client.get("/apps/growth-chart/api/growth").json()["patient"]["name"] == "Jordan Sample"
        assert client.post("/apps/growth-chart/api/logout").status_code == 204
        assert client.get("/apps/growth-chart/api/growth").status_code == 401


@needs_node
def test_apps_are_as_strict_as_the_rest_of_the_service(shape):
    with shape() as client:
        for name in ("growth-chart", "lab-feed"):
            headers = client.get(f"/apps/{name}/").headers
            policy = headers["content-security-policy"]
            assert "unsafe-" not in policy
            for directive in ("default-src 'self'", "object-src 'none'", "form-action 'self'", "frame-ancestors 'none'"):
                assert directive in policy
            expected = set(SECURITY_HEADERS) if shape.prefix else {"X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy"}
            assert all(header in headers for header in expected)


@needs_node
def test_node_is_restarted_and_stopped(monkeypatch):
    monkeypatch.setenv("HF_API_TOKEN", "not-for-node")

    async def scenario():
        node = NodeProcess(Settings(_env_file=None, PORT=None))
        assert "HF_API_TOKEN" not in node._environment()
        node.start()
        first_url, first_pid = await node.url(15), node.pid
        assert first_url
        os.kill(first_pid, signal.SIGKILL)
        deadline = time.monotonic() + 15
        while node.pid == first_pid:
            assert time.monotonic() < deadline, "Node wasn't restarted"
            await asyncio.sleep(0.05)
        assert await node.url(15)
        last_pid = node.pid
        await node.stop()
        with pytest.raises(ProcessLookupError):
            os.kill(last_pid, 0)

    asyncio.run(scenario())


def test_node_that_cannot_start_does_not_stop_carepath(tmp_path):
    broken = tmp_path / "broken.mjs"
    broken.write_text("process.exit(3)")

    async def scenario():
        node = NodeProcess(Settings(_env_file=None, PORT=None, APPS_SERVER=str(broken)), max_delay=0.5)
        node.start()
        started = time.monotonic()
        assert await node.url(1.2) is None
        assert time.monotonic() - started < 3
        await node.stop()

    asyncio.run(scenario())


def test_internal_ports_follow_the_web_port():
    env = NodeProcess(Settings(_env_file=None, PORT=8120))._environment()
    assert (env["MLLP_PORT"], env["APPS_PORT"]) == ("8121", "8122")
    env = NodeProcess(Settings(_env_file=None, PORT=8120, MLLP_PORT=8129, APPS_PORT=8128))._environment()
    assert (env["MLLP_PORT"], env["APPS_PORT"]) == ("8129", "8128")


def test_the_heap_limit_is_the_same_everywhere():
    limits = re.findall(r"--max-old-space-size=(\d+)", (ROOT / "Dockerfile").read_text())
    assert limits == [str(Settings.model_fields["NODE_HEAP_MB"].default)]
