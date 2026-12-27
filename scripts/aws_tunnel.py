#!/usr/bin/env python3
"""
The app on AWS, on this computer only: for a deployment without a public address (make aws-up public=0).

    make frontend-build && make aws-tunnel        then http://localhost:8090. Ctrl+C ends it

The page is the one built here. /api goes to the cluster through kubectl's private tunnels, to the same services and with the
same paths as in infra/terraform/modules/front_door. Temporal's own page is at http://localhost:8233.
"""
import http.client
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "frontend_chat" / "dist"
PORT, NAMESPACE = 8090, "carepath-demo"
TUNNELS = {"db-api-service": (18001, 8001), "chat-api-service": (18002, 8002), "temporal-ui": (8233, 8080)}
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


def tunnel(name: str) -> subprocess.Popen:
    here, there = TUNNELS[name]
    return subprocess.Popen(["kubectl", "-n", NAMESPACE, "port-forward", "--address", "127.0.0.1", f"service/{name}", f"{here}:{there}"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> None:
    if not (PAGE / "index.html").exists():
        sys.exit("The page isn't built yet: make frontend-build")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"The app: http://localhost:{PORT}   Temporal: http://localhost:{TUNNELS['temporal-ui'][0]}   Ctrl+C ends it", flush=True)
    running = {name: tunnel(name) for name in TUNNELS}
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
