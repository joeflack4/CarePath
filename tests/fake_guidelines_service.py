"""
A stand-in for the guideline search (service_guidelines/) that follows the contract in docs/design-guidelines.md, in memory.
No database, embedding model or language model. The passages are made up for tests: they aren't what the documents say.

For tests it is used in the process. To try the page by hand:
  python -m tests.fake_guidelines_service 8097
  GUIDE_SERVICE_URL=http://localhost:8097 GUIDE_APP_KEY=test-only-guide-key-0123456789abcdef make run-combined PORT=8095 MLLP_PORT=8096
"""
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

KEY = "test-only-guide-key-0123456789abcdef"
NOTICE = "A demo, not medical advice."

_LONG = ("The use of CPAP is covered for adults with obstructive sleep apnea. Coverage at first is limited to 12 weeks, to see "
         "whether the person is helped. After that, it is covered for those who benefit from it during those 12 weeks. ") * 3

DOCUMENTS = [
    {"id": "ncd-240.4", "collection": "coverage", "source": "CMS", "number": "240.4",
     "title": "Continuous Positive Airway Pressure (CPAP) Therapy for Obstructive Sleep Apnea", "published": "2008-03-13",
     "url": "https://www.cms.gov/medicare-coverage-database/view/ncd.aspx?NCDId=226", "version": "Version 3",
     "sections": [{"heading": "Indications and limitations", "text": _LONG},
                  {"heading": "Trial period", "text": "A clinical evaluation and a sleep test come first."}]},
    {"id": "uspstf-colorectal", "collection": "guideline", "source": "USPSTF", "number": None,
     "title": "Colorectal Cancer: Screening", "published": "2021-05-18",
     "url": "https://www.ahrq.gov/uspstf/colorectal-cancer-screening", "version": "2021",
     "sections": [{"heading": "Recommendation", "text": "Screen all adults aged 45 to 75 years for colorectal cancer."}]},
    {"id": "cdc-adult-vaccines", "collection": "guideline", "source": "CDC", "number": None,
     "title": "Adult Immunization Schedule", "published": None,
     "url": "https://www.cdc.gov/vaccines/schedules/adult.html", "version": "2026",
     "sections": [{"heading": "Influenza", "text": "One dose each year. <img src=x onerror=alert(1)> is text here."}]},
]


def _document(d: dict) -> dict:
    return {**{k: v for k, v in d.items() if k != "sections"}, "retrieved": "2026-12-20", "passages": len(d["sections"])}


def _passage(d: dict, section: int, n: int, score: float) -> dict:
    s = d["sections"][section]
    return {"n": n, "id": f"{d['id']}#{section}", "document_id": d["id"], "section": s["heading"], "text": s["text"].strip(), "score": score,
            **{k: d[k] for k in ("collection", "source", "number", "title", "url", "published", "version")}, "retrieved": "2026-12-20"}


def answer(question: str) -> dict:
    lower = question.lower()
    found = [_passage(DOCUMENTS[0], 0, 1, 0.82), _passage(DOCUMENTS[0], 1, 2, 0.61)]
    if "colorectal" in lower:
        found = [_passage(DOCUMENTS[1], 0, 1, 0.9)]
    unanswered = "dollars" in lower
    sentences = [] if unanswered else (
        [{"text": "Screening starts at age 45. [1]", "passages": [1]}] if "colorectal" in lower else
        [{"text": "Yes, Medicare covers CPAP for adults with obstructive sleep apnea. [1]", "passages": [1]},
         {"text": "Coverage is limited to 12 weeks at first, after an evaluation and a sleep test. [1][2]", "passages": [1, 2]}])
    tool = "search_guidelines" if "colorectal" in lower else "search_coverage"
    trace = [
        {"node": "decide", "seconds": 0.8, "summary": "Asked for one search.", "detail": {}},
        {"node": "look_up", "seconds": 0.3, "summary": f"Found {len(found)} passages.", "detail": {
            "tool": tool, "arguments": {"query": question},
            "found": [{"id": p["id"], "title": p["title"], "section": p["section"], "score": p["score"]} for p in found]}},
        {"node": "write", "seconds": 1.4, "summary": "Wrote from the passages.", "detail": {}},
        {"node": "check", "seconds": 0.0, "summary": "Nothing fits." if unanswered else "Every sentence names a passage.",
         "detail": {"passed": not unanswered, "problems": ["The passages give no price."] if unanswered else []}},
    ]
    return {"id": str(uuid.uuid4()), "question": question, "answered": not unanswered, "sentences": sentences,
            "passages": [] if unanswered else found, "reason": "The passages say when it is covered, but no price." if unanswered else None,
            "trace": trace, "model": "fake-model", "calls": 3, "cost_usd": 0.0012, "seconds": 2.5, "notice": NOTICE}


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)


def create_app(seconds: float = 0) -> FastAPI:
    """`seconds` is how long a question takes."""
    app = FastAPI()
    app.state.calls = []  # (method, path, headers, query, body) of every call

    @app.middleware("http")
    async def note_and_check(request: Request, call_next):
        body = await request.body()
        app.state.calls.append((request.method, request.url.path, dict(request.headers), dict(request.query_params), body.decode()))
        if not request.url.path.startswith("/api/") and request.headers.get("authorization") != f"Bearer {KEY}":
            return JSONResponse({"detail": "Wrong key"}, 401)
        return await call_next(request)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "service": "guidelines", "documents": len(DOCUMENTS), "passages": 4, "revision": "fake"}

    @app.post("/v1/ask")
    def ask(body: Question):
        time.sleep(seconds)
        return answer(body.question)

    @app.get("/v1/search")
    def search(q: str, collection: Optional[Literal["guideline", "coverage"]] = None, limit: int = Query(6, ge=1, le=10)):
        words = q.lower().split()
        found = [(d, i) for d in DOCUMENTS for i, s in enumerate(d["sections"])
                 if collection in (None, d["collection"]) and any(w in f"{d['title']} {s['text']}".lower() for w in words)]
        return {"passages": [_passage(d, i, n, 1 / n) for n, (d, i) in enumerate(found[:limit], 1)]}

    @app.get("/v1/documents")
    def documents():
        return {"documents": [_document(d) for d in DOCUMENTS], "revision": "fake",
                "counts": {"documents": len(DOCUMENTS), "passages": sum(len(d["sections"]) for d in DOCUMENTS)}}

    @app.get("/v1/documents/{id}")
    def document(id: str):
        found = next((d for d in DOCUMENTS if d["id"] == id), None)
        if not found:
            raise HTTPException(404, "There is no such document.")
        return {**_document(found), "sections": found["sections"]}

    @app.post("/v1/keys")
    def keys():
        ends = datetime.now(timezone.utc) + timedelta(days=7)
        return {"key": "gk_fake-personal-key-for-tests", "expires_at": ends.isoformat(), "url": "https://guidelines.example.com/mcp"}

    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(seconds=2), port=int(sys.argv[1]), log_level="warning")
