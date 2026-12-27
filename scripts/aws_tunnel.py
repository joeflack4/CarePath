#!/usr/bin/env python3
"""
The app on AWS, on this computer only: for a deployment without a public address (make aws-up public=0).

    make frontend-build && make aws-tunnel        then http://localhost:8090. Ctrl+C ends it

With the data hub on EKS (deploy/targets.json), the hub's API is at http://localhost:8010 too, which has no public address
at any time. With the hub alone on EKS, that's the only tunnel.

The page is the one built here. /api goes to the cluster through kubectl's private tunnels, to the same services and with the
same paths as in infra/terraform/modules/front_door. Temporal's own page is at http://localhost:8233.
"""
import http.client
import json
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "frontend_chat" / "dist"
TARGETS = Path(__file__).resolve().parent.parent / "deploy" / "targets.json"
PORT, NAMESPACE = 8090, "carepath-demo"
TUNNELS = {"db-api-service": (18001, 8001), "chat-api-service": (18002, 8002), "temporal-ui": (8233, 8080)}
HUB = {"hub": (8010, 8010)}
HOP = {"connection", "transfer-encoding", "content-length", "keep-alive"}


def service(path: str) -> tuple:
    """Which tunnel a path takes, and what the service calls it. None: it's the page's."""
    if path.startswith(("/fhir/", "/growth-chart/")):
        return TUNNELS["db-api-service"][0], path
    if not path.startswith("/api/"):
        return None, path
    chat = path.startswith("/api/triage") or path.split("?")[0] == "/api/llm-modes"
    return TUNNELS["chat-api-service" if chat else "db-api-service"][0], path[4:]


class Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PAGE), **kwargs)

    def answer(self) -> None:
        port, path = service(self.path)
        if port is None:
            if self.command not in ("GET", "HEAD"):
                return self.send_error(405)
            if "." not in self.path.split("?")[0].rsplit("/", 1)[-1]:
                self.path = "/index.html"
            return super().do_GET() if self.command == "GET" else super().do_HEAD()
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        headers = {name: value for name, value in self.headers.items() if name.lower() not in HOP | {"x-service-token"}}
        try:
            there = http.client.HTTPConnection("127.0.0.1", port, timeout=200)
            there.request(self.command, path, body or None, headers)
            reply = there.getresponse()
            data = reply.read()
        except OSError:
            return self.send_error(502, "The tunnel is down")
        self.send_response(reply.status)
        for name, value in reply.getheaders():
            if name.lower() not in HOP:
                self.send_header(name, value)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = answer

    def log_message(self, *args) -> None:
        pass


def tunnels(target: dict) -> dict:
    """The tunnels that the aws deployment needs: the app's, the hub's, or both."""
    runs_on = target.get("runs_on", {})
    hub = bool(target.get("ingestion", {}).get("enabled")) and runs_on.get("ingestion") == "eks"
    if hub and runs_on.get("app") != "eks":
        return HUB
    return {**TUNNELS, **HUB} if hub else TUNNELS


def tunnel(name: str) -> subprocess.Popen:
    here, there = {**TUNNELS, **HUB}[name]
    return subprocess.Popen(["kubectl", "-n", NAMESPACE, "port-forward", "--address", "127.0.0.1", f"service/{name}", f"{here}:{there}"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> None:
    wanted = tunnels(json.loads(TARGETS.read_text())["aws"])
    said = []
    if "db-api-service" in wanted:
        if not (PAGE / "index.html").exists():
            sys.exit("The page isn't built yet: make frontend-build")
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        said.append(f"The app: http://localhost:{PORT}   Temporal: http://localhost:{TUNNELS['temporal-ui'][0]}")
    if "hub" in wanted:
        said.append(f"The data hub's API: http://localhost:{HUB['hub'][0]}")
    print(f"{'   '.join(said)}   Ctrl+C ends it", flush=True)
    running = {name: tunnel(name) for name in wanted}
    try:
        while True:
            time.sleep(1)
            for name, process in running.items():  # A tunnel ends when its pod does
                if process.poll() is not None:
                    running[name] = tunnel(name)
    except KeyboardInterrupt:
        pass
    finally:
        for process in running.values():
            process.terminate()


if __name__ == "__main__":
    main()
