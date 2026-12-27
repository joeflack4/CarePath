"""A small stand-in for the help part of MultiPaaS. It keeps to that API's addresses and shapes, and remembers what it was sent."""
import json

import httpx

APP_KEY, PASS_KEY = "app-key-for-tests-0123456789-0123456789", "pass-key-for-tests-0123456789-0123456789"


class FakeHelp:
    def __init__(self):
        self.asked, self.docs, self.troubles = [], {"revision": None, "articles": 0}, []
        self.part = True  # False: a version of the service without the help part, or with it switched off
        self.transport = httpx.MockTransport(self.answer)

    def calls(self, method, path):
        return [call for call in self.asked if call[:2] == (method, path)]

    def answer(self, request):
        assert request.headers["authorization"] == f"Bearer {APP_KEY}" and request.headers["x-org-id"] == "carepath"
        path, body = request.url.path.removeprefix("/v1/help"), json.loads(request.content or b"null")
        self.asked.append((request.method, path, body, dict(request.url.params), request.headers.get("x-user-id")))
        if self.troubles:
            trouble = self.troubles.pop(0)
            if isinstance(trouble, Exception):
                raise trouble
            return httpx.Response(trouble, json={"error": f"Trouble {trouble}"})
        if not self.part:
            return httpx.Response(404, json={"error": "Not found"})
        if path == "/docs":
            if request.method == "PUT":
                self.docs = {"revision": body["revision"], "articles": len(body["pages"])}
            return httpx.Response(200, json=self.docs)
        if path == "/config":
            return httpx.Response(200, json={"app": "Test", "greeting": "Hi", "suggestions": [], "docs": self.docs})
        if path.startswith("/static/"):
            return httpx.Response(200, content=b"export const stub = 1;", headers={"content-type": "text/javascript"})
        return httpx.Response(200, json={"path": path})
