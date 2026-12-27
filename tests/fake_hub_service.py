"""
A stand-in for the data hub (service_hub/) that follows docs/design-data-hub.md, in memory. No Kafka, Airflow or database.

For tests it is used in the process. To try the page by hand:
  python -m tests.fake_hub_service 8157
  HUB_URL=http://localhost:8157 HUB_APP_KEY=test-only-hub-key-0123456789abcdef make run-combined PORT=8155 MLLP_PORT=8156
"""
import sys
import time
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

KEY = "test-only-hub-key-0123456789abcdef"
TOPICS = {"hl7": "intake.hl7", "eligibility": "intake.eligibility", "claim": "intake.claims"}
DAGS = {"hl7": "hl7_results", "eligibility": "eligibility", "claim": "claims"}
SECONDS = 1.5  # For each stage a record passes through

_HEADER = "member_id,mrn,first_name,last_name,birth_date,sex,payer_id,payer_name,plan_name,group_number,coverage_start,coverage_end,status"


def _hl7(control: str, mrn: str, name: str, code: str, value: str) -> str:
    return "\r".join([
        f"MSH|^~\\&|LABSYS|DEMOLAB|HUB|DEMO|20260105103000||ORU^R01|{control}|P|2.5.1",
        f"PID|1||{mrn}^^^DEMO^MR||{name}||20190314|M",
        f"OBR|1||ORD-{control}^DEMOLAB|58410-2^CBC^LN|||20260105100000",
        f"OBX|1|NM|{code}^Hemoglobin^LN||{value}|g/dL|11.5-15.5||||F|||20260105100000",
    ])


def _claim(number: str, total: str) -> str:
    return "".join(f"{segment}~" for segment in [
        "ISA*00*          *00*          *ZZ*CLINIC         *ZZ*PAYER          *260105*1030*^*00501*000000001*0*T*:",
        "GS*HC*CLINIC*PAYER*20260105*1030*1*X*005010X222A1", "ST*837*0001", "BHT*0019*00*1*20260105*1030*CH",
        "NM1*85*2*DEMO PEDIATRICS*****XX*1234567893", "NM1*IL*1*RIVERA*MATEO****MI*MEM-1001", "NM1*PR*2*DEMO HEALTH PLAN*****PI*DHP01",
        f"CLM*{number}*{total}***11:B:1*Y*A*Y*Y", "REF*EA*MRN1001", "HI*ABK:J069", "LX*1", "SV1*HC:99213*120.00*UN*1***1",
        "DTP*472*D8*20260104", "LX*2", "SV1*HC:87880*60.00*UN*1***1", "DTP*472*D8*20260104", "SE*16*0001", "GE*1*1", "IEA*1*000000001",
    ])


def samples(kind: str, what: str) -> tuple[str, list[str]]:
    """A sample file's name and its records."""
    mistakes = what == "mistakes"
    if kind == "hl7":
        return f"lab-{what}.hl7", [
            _hl7("LAB001", "MRN1001", "Rivera^Mateo", "718-7", "12.4"),
            _hl7("LAB002", "MRN1003", "Nguyen^Linh", "XX-1" if mistakes else "718-7", "13.1"),
        ]
    if kind == "eligibility":
        birth = "14/03/2019" if mistakes else "2019-03-14"
        rows = [f"MEM-1001,MRN1001,Mateo,Rivera,{birth},M,DHP01,Demo Health Plan,Kids Silver,G-77,2026-01-01,,active",
                "MEM-1002,MRN1002,Chidi,Okafor,2012-07-30,M,DHP01,Demo Health Plan,Kids Silver,,2026-01-01,,active"]
        return f"eligibility-{what}.csv", [f"{_HEADER}\n{row}\n" for row in rows]
    return f"claim-{what}.x12", [_claim("CLM-2002" if mistakes else "CLM-2001", "200.00" if mistakes else "180.00")]


def judge(kind: str, raw: str) -> list[dict]:
    """A few of the hub's rules, enough to reject the mistakes and to accept the corrections."""
    if kind == "hl7" and "|XX-1^" in raw:
        return [{"where": "OBX 1", "text": "XX-1 is not a lab test that this feed knows."}]
    if kind == "eligibility" and "/" in raw.split("\n", 1)[-1]:
        return [{"where": "birth_date", "text": "The birth date has to be written as year-month-day, such as 2019-03-14."}]
    if kind == "claim" and "CLM*CLM-2002*200.00" in raw:
        return [{"where": "CLM", "text": "The claim's total is 200.00, but its lines add up to 180.00."}]
    return []


def kind_of(text: str) -> str:
    if text.lstrip().startswith("MSH"):
        return "hl7"
    if text.lstrip().startswith("ISA"):
        return "claim"
    if text.lstrip().startswith("member_id,"):
        return "eligibility"
    raise HTTPException(422, "This isn't an HL7 message, an eligibility file or a claim.")


def _now(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


def create_app(seconds: float = SECONDS) -> FastAPI:
    app = FastAPI()
    app.state.calls = []  # (method, path, headers, query, body) of every call
    app.state.records = records = {}
    app.state.ready = {"database": True, "kafka": True, "airflow": True}

    @app.middleware("http")
    async def note_and_check(request: Request, call_next):
        body = await request.body()
        app.state.calls.append((request.method, request.url.path, dict(request.headers), dict(request.query_params), body.decode()))
        if not request.url.path.startswith("/api/") and request.headers.get("authorization") != f"Bearer {KEY}":
            return JSONResponse({"detail": "Wrong key"}, 401)
        return await call_next(request)

    def add(workspace, kind, raw, name, line, who, attempt=1, replay_of=None):
        id = str(uuid.uuid4())
        mine = [r for r in records.values() if r["workspace"] == workspace and r["kind"] == kind]
        records[id] = {"id": id, "workspace": workspace, "kind": kind, "raw": raw, "file_name": name, "line": line, "attempt": attempt,
                       "replay_of": replay_of, "replaced_by": None, "at": time.time(), "who": who, "offset": len(mine), "end": None}
        return id

    def status(r) -> str:
        if r["end"]:
            return r["end"]
        passed = time.time() - r["at"]
        if passed < 3 * seconds:
            return ["queued", "consumed", "mapped"][int(passed // seconds) if seconds else 2]
        if judge(r["kind"], r["raw"]):
            return "rejected"
        same = any(o is not r and o["workspace"] == r["workspace"] and o["raw"] == r["raw"] and o["at"] < r["at"] for o in records.values())
        return "duplicate" if same else "loaded"

    def summary(r) -> str:
        raw = r["raw"]
        if r["kind"] == "hl7":
            segments = {line.split("|")[0]: line.split("|") for line in raw.split("\r")}
            return f"Lab result {segments['MSH'][9]} for {segments['PID'][3].split('^')[0]}"
        if r["kind"] == "eligibility":
            row = raw.split("\n")[1].split(",")
            return f"Coverage of {row[2]} {row[3]} with {row[7]}"
        number, total = raw.split("CLM*", 1)[1].split("*")[:2]
        return f"Claim {number}, {total}"

    def view(r) -> dict:
        now_is = status(r)
        rejected = now_is == "rejected"
        warnings = [{"where": "coverage", "text": "No active coverage from this payer on the day of service."}] if r["kind"] == "claim" and now_is == "loaded" else []
        return {"id": r["id"], "kind": r["kind"], "status": now_is, "summary": summary(r), "file_name": r["file_name"], "line": r["line"],
                "reasons": judge(r["kind"], r["raw"]) if rejected else [], "warnings": warnings, "rejected_by": "validate" if rejected else None,
                "attempt": r["attempt"], "replay_of": r["replay_of"], "replaced_by": r["replaced_by"], "run_id": f"{DAGS[r['kind']]}-1",
                "topic": TOPICS[r["kind"]], "partition": 0, "offset": r["offset"], "received_at": _now(r["at"]), "updated_at": _now(time.time())}

    def mine(request: Request) -> list:
        return [r for r in records.values() if r["workspace"] == request.headers["x-workspace"]]

    def find(request: Request, id: str) -> dict:
        r = records.get(id)
        if not r or r["workspace"] != request.headers["x-workspace"]:
            raise HTTPException(404, "There is no such record.")
        return r

    def take_in(request: Request, kind: str, name: str, raws: list) -> dict:
        ids = [add(request.headers["x-workspace"], kind, raw, name, line, request.headers["x-user"]) for line, raw in enumerate(raws, 1)]
        return {"file_id": str(uuid.uuid4()), "kind": kind, "records": ids}

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    @app.post("/v1/files", status_code=202)
    async def files(request: Request):
        body = await request.json()
        kind = body.get("kind") or kind_of(body["text"])
        return take_in(request, kind, body["name"], [body["text"]])

    @app.post("/v1/samples", status_code=202)
    async def send_sample(request: Request):
        body = await request.json()
        what = "good" if body["what"] == "repeat" else body["what"]
        return take_in(request, body["kind"], *samples(body["kind"], what))

    @app.get("/v1/samples/{kind}/{what}")
    async def sample(kind: str, what: str):
        name, raws = samples(kind, what)
        return {"name": name, "text": "\n".join(raws)}

    @app.get("/v1/overview")
    async def overview(request: Request):
        counts = {kind: {} for kind in TOPICS}
        for r in mine(request):
            now_is = status(r)
            counts[r["kind"]][now_is] = counts[r["kind"]].get(now_is, 0) + 1
        topics = [{"name": name, "kind": kind, "messages": sum(r["kind"] == kind for r in mine(request)), "waiting": counts[kind].get("queued", 0)}
                  for kind, name in TOPICS.items()]
        runs = [{"id": f"{DAGS[kind]}-1", "dag": DAGS[kind], "kind": kind, "status": "running" if moving else "success",
                 "started_at": _now(min(r["at"] for r in mine(request) if r["kind"] == kind)), "finished_at": None if moving else _now(time.time()),
                 "counts": counts[kind], "step": "validate" if moving else "load"}
                for kind in TOPICS if counts[kind]
                for moving in [any(counts[kind].get(s) for s in ("queued", "consumed", "mapped"))]]
        loaded = any(counts[k].get("loaded") for k in counts)
        tests = [{"name": "claim_has_patient", "words": "Every claim has a known patient.", "status": "pass", "failures": 0},
                 {"name": "claim_total", "words": "A claim's total is the sum of its lines.", "status": "pass", "failures": 0},
                 {"name": "covered", "words": "The patient has active coverage from that payer on the day of service.", "status": "warn", "failures": 1}]
        return {"ready": app.state.ready, "counts": counts, "topics": topics, "runs": runs,
                "checks": {"at": _now(time.time()) if loaded else None, "passed": 2 if loaded else 0, "failed": 0, "warned": 1 if loaded else 0,
                           "tests": tests if loaded else []}}

    @app.get("/v1/records")
    async def listing(request: Request, kind: str = None, limit: int = 50):
        wanted = request.query_params.get("status")
        found = [view(r) for r in reversed(mine(request)) if (not kind or r["kind"] == kind)]
        found = [r for r in found if not wanted or r["status"] == wanted]
        return {"records": found[:limit], "more": len(found) > limit}

    @app.get("/v1/records/{id}")
    async def one(id: str, request: Request):
        r = find(request, id)
        v = view(r)
        events = [{"at": _now(r["at"]), "what": "received", "who": r["who"], "detail": {}}]
        if v["status"] != "queued":
            events.append({"at": _now(r["at"] + seconds), "what": v["status"], "who": "airflow", "detail": {}})
        chain = r
        while chain["replay_of"]:
            chain = records[chain["replay_of"]]
        attempts = []
        while chain:
            attempts.append({"id": chain["id"], "attempt": chain["attempt"], "status": status(chain), "received_at": _now(chain["at"])})
            chain = records.get(chain["replaced_by"])
        resources = []
        if v["status"] == "loaded":
            resources = [{"resourceType": {"hl7": "Observation", "eligibility": "Coverage", "claim": "Claim"}[r["kind"]], "id": f"demo-{id[:8]}",
                          "status": "active", "subject": {"reference": "Patient/MRN1001"}}]
        return {**v, "raw": r["raw"], "parsed": None, "resources": resources, "events": events, "attempts": attempts}

    @app.post("/v1/records/{id}/replay", status_code=202)
    async def replay(id: str, request: Request):
        r = find(request, id)
        if status(r) != "rejected":
            raise HTTPException(409, "This record isn't waiting to be fixed any more.")
        new = add(r["workspace"], r["kind"], (await request.json())["raw"], r["file_name"], r["line"], request.headers["x-user"], r["attempt"] + 1, id)
        r.update(end="replayed", replaced_by=new)
        return {"id": new}

    @app.post("/v1/records/{id}/dismiss")
    async def dismiss(id: str, request: Request):
        r = find(request, id)
        if status(r) != "rejected":
            raise HTTPException(409, "This record isn't waiting to be fixed any more.")
        r["end"] = "dismissed"
        return {"ok": True}

    @app.get("/v1/topics/{name}/messages")
    async def messages(name: str, request: Request, limit: int = 10):
        found = [r for r in reversed(mine(request)) if TOPICS[r["kind"]] == name][:limit]
        return {"messages": [{"partition": 0, "offset": r["offset"], "at": _now(r["at"]), "key": f"{r['workspace'][:8]}:{r['id']}",
                              "record_id": r["id"], "raw": r["raw"]} for r in found]}

    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(), host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
