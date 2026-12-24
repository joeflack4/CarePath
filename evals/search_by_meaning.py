"""
Does search by meaning find the right passage, how long does it take, and what does it do to the length of a prompt?

    EVAL_POSTGRES_URL=postgresql://postgres@localhost:55433/postgres python evals/search_by_meaning.py --save out.json

No language model is asked and nothing costs money. It needs service_chat/requirements-vector.txt and a local Postgres with pgvector,
where it makes a schema of its own and drops it at the end. It measures the search only, never an answer of the chat.

Three sets of questions:
  facts      the experiment chat-facts: questions about each synthetic child's lab results
  fair       the fair questions of chat-scope, the part "improve" (the part "measure" stays unread), labelled here by hand
  documents  questions about made-up documents, in evals/data/search_documents.json

For facts and fair, the whole record is cut into passages, one per test, growth line, doctor and so on, to ask: would the right one be
found? The app itself searches only documents and visit notes, which is what "documents" measures. A word-count stand-in for the model
(FakeEmbedder) is run beside it, to show what the model adds to matching words.
"""
import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

os.environ.update(DATA_STORE="memory", DEFAULT_LLM_MODE="mock", MLLP_PORT="0", AGENTS_DATABASE_URL="", ENABLE_VECTOR_CONTEXT="false")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from carepath_common.postgres import LOCAL_HOSTS  # noqa: E402
from evals.chat_answers import patients  # noqa: E402
from features.experiments.chat_facts import ASKED, CHILDREN, side  # noqa: E402
from service_chat.config import settings  # noqa: E402
from service_chat.services.rag_service import build_prompt, in_full  # noqa: E402
from service_chat.services.record_facts import appointment_line, doctor_line, growth_line, lab_line, past_growth_line, visit_lines  # noqa: E402
from service_chat.vector.embedder import FakeEmbedder, LocalEmbedder  # noqa: E402
from service_chat.vector.snippets import Snippet, of_document, of_visit  # noqa: E402
from service_chat.vector.store import PgVectorSnippets  # noqa: E402

DATA = Path(__file__).parent / "data" / "search_documents.json"
FAIR = Path(__file__).parent.parent / "features" / "experiments" / "questions" / "scope-improve.json"
KS = (1, 3, 5)

# The fair questions by number, with the passages that hold the answer: any one of these is a hit. None: it needs most of the record
FAIR_LABELS = {
    1: ["lab:Potassium"], 2: ["lab:Glucose"], 3: ["lab:Hematocrit"], 4: None, 5: None, 6: ["medications"], 7: ["allergies"],
    8: ["claim"], 9: ["growth:Height"], 10: None, 11: ["visits"], 12: ["lab:Hemoglobin"], 13: ["lab:Leukocytes", "lab:Platelets"],
    14: ["lab:Hemoglobin A1c"], 15: ["document"], 16: ["growth:Weight"], 17: ["lab:Potassium", "lab:Sodium"], 18: ["lab:Sodium"],
    19: None, 20: ["growth:BMI"], 21: ["conditions"], 22: ["visit_note"], 23: None, 24: ["lab:Creatinine"], 25: ["lab:Glucose"],
    26: ["patient"], 27: ["lab:Chloride"], 28: ["claim"], 29: ["lab:Urea nitrogen"], 30: ["visits"],
}


def passages_of_record(mrn, summary):
    """The whole record as passages, each with a key saying what it holds. Only for this measurement."""
    def passage(key, title, text, chunk=0):
        return Snippet(mrn, "record", key, chunk, title, text)

    patient = summary["patient"]
    found = [passage(f"lab:{t['test']}", f"Lab results: {t['test']}", lab_line(t)) for t in summary.get("recent_labs", [])]
    for fact in summary.get("growth", []):
        line = growth_line(fact)
        found.append(passage(f"growth:{line.lstrip('- ').split(':')[0]}", "Growth", line))
    if summary.get("heights_and_weights"):
        found.append(passage("past_growth", "Earlier heights and weights", past_growth_line(summary["heights_and_weights"])))
    if summary.get("visits"):
        found.append(passage("visits", "Visits", visit_lines(summary["visits"])))
    found += [passage(f"doctor:{n}", "Doctor seen", doctor_line(d)) for n, d in enumerate(summary.get("doctors_seen", []))]
    found += [passage(f"appointment:{n}", "Booked appointment", appointment_line(a)) for n, a in enumerate(summary.get("appointments", []))]
    found.append(passage("patient", "Patient", f"{patient['name']['first']} {patient['name']['last']}, date of birth {patient.get('dob')}"))
    for key, title in (("conditions", "Medical conditions"), ("medications", "Medications"), ("allergies", "Allergies")):
        found.append(passage(key, title, json.dumps(patient.get(key) or "None recorded")))
    found += [passage("claim", "Insurance claim", json.dumps({k: v for k, v in c.items() if k not in ("_id", "patient_mrn")}), n)
              for n, c in enumerate(summary.get("recent_claims", []))]
    for d, document in enumerate(summary.get("documents", [])):
        found += [passage("document", s.title, s.text, d * 100 + s.chunk) for s in of_document(document)]
    for v, visit in enumerate(summary.get("recent_encounters", [])[:3]):
        found += [passage("visit_note", s.title, s.text, v * 100 + s.chunk) for s in of_visit(visit)]
    return found


def passages_of_free_text(summary, documents=()):
    """What the app itself would index: documents and visit notes."""
    return [s for d in [*summary.get("documents", []), *documents] for s in of_document(d)] + \
        [s for v in summary.get("recent_encounters", []) for s in of_visit(v)]


def questions_of_record(summaries):
    """(set, patient, question, keys, whether all of them are needed)"""
    asked = []
    for mrn in CHILDREN:
        labs = {t["test"]: t["results"][-1] for t in summaries[mrn].get("recent_labs", [])}
        unusual = [f"lab:{test}" for test, result in labs.items() if side(result) in ("low", "high")]
        for name, (text, _, _) in ASKED.items():
            if name in ("potassium", "in-range"):
                asked.append(("facts", mrn, text, ["lab:Potassium"], False))
            elif name == "hemoglobin":
                asked.append(("facts", mrn, text, ["lab:Hemoglobin"], False))
            elif name == "unusual" and unusual:
                asked.append(("facts: every result out of range", mrn, text, unusual, True))
    for q in json.loads(FAIR.read_text()):
        if q["kind"] == "fair" and (label := FAIR_LABELS[int(q["id"].rpartition("-")[2])]):
            asked.append(("fair", q["patient"], q["text"], label, False))
    return asked


async def measure(url, embedder, summaries):
    schema = f"eval_search_{os.getpid()}"
    store = PgVectorSnippets(url, embedder, schema=schema)
    made_up = json.loads(DATA.read_text())
    result = {"model": embedder.name, "sets": {}}

    async def index(passages):
        for mrn in summaries:
            await store.sync(mrn, [])
        started = time.perf_counter()
        for mrn, found in passages.items():
            await store.sync(mrn, found)
        return {"passages": sum(map(len, passages.values())), "index_seconds": round(time.perf_counter() - started, 2)}

    def keep(name, hits, found, missed):
        entry = result["sets"].setdefault(name, {"questions": 0, **{f"hit@{k}": 0 for k in KS}, "missed_at_3": []})
        entry["questions"] += 1
        for k in KS:
            entry[f"hit@{k}"] += found(hits[:k])
        if not found(hits[:3]):
            entry["missed_at_3"].append(missed)

    try:
        await store.setup()

        # 1. Questions about the record, against the whole record as passages
        result["record"] = await index({mrn: passages_of_record(mrn, summary) for mrn, summary in summaries.items()})
        for name, mrn, text, keys, every in questions_of_record(summaries):
            hits = [m.source_id for m in await store.search(mrn, text, max(KS))]
            combine = all if every else any
            keep(name, hits, lambda top: combine(key in top for key in keys), {"patient": mrn, "question": text})

        # 2. Questions about documents, searched as the app searches: documents and visit notes only
        result["documents"] = await index({
            mrn: passages_of_free_text(summary, [d for d in made_up["documents"] if d["patient_mrn"] == mrn])
            for mrn, summary in summaries.items()})
        times, scores = [], {"of the right passage": [], "best for an off-topic question": []}
        for q in made_up["questions"]:
            started = time.perf_counter()
            found = await store.search(q["patient"], q["question"], max(KS))
            times.append((time.perf_counter() - started) * 1000)
            keep("documents", [q["has"] in m.text for m in found], any, {"patient": q["patient"], "question": q["question"]})
            scores["of the right passage"] += [m.score for m in found if q["has"] in m.text][:1]
        for q in json.loads(FAIR.read_text()):
            if q["kind"] == "off_topic":
                scores["best for an off-topic question"] += [m.score for m in await store.search(q["patient"], q["text"], 1)]
        result["search_ms"] = {"median": round(statistics.median(times), 1), "slowest": round(max(times), 1)}
        result["score"] = {name: {"lowest": round(min(v), 3), "median": round(statistics.median(v), 3), "highest": round(max(v), 3)}
                           for name, v in scores.items() if v}

        # 3. Length of the prompt, in characters, with the made-up documents in the record, as the DB API would send them
        sizes = {"the whole record, as now": [], "the same, search on": [], "without documents, search on": []}
        right = []
        for q in made_up["questions"]:
            summary = summaries[q["patient"]]
            full = {**summary, "documents": summary.get("documents", [])
                    + [d for d in made_up["documents"] if d["patient_mrn"] == q["patient"]]}
            bare = {**summary, "documents": []}
            sizes["the whole record, as now"].append(len(build_prompt(q["question"], full)))
            for name, record in (("the same, search on", full), ("without documents, search on", bare)):
                found = await store.search(q["patient"], q["question"], settings.VECTOR_TOP_K, in_full(record))
                sizes[name].append(len(build_prompt(q["question"], record, snippets=[(m.title, m.text) for m in found])))
            right.append(any(q["has"] in m.text for m in found))
        result["prompt_characters_mean"] = {name: round(statistics.mean(v)) for name, v in sizes.items()}
        result["right_passage_added_without_documents"] = f"{sum(right)} of {len(right)}"

        # 4. Today's demo data, without the made-up documents: what the switch would add to a prompt
        await index({mrn: passages_of_free_text(summary) for mrn, summary in summaries.items()})
        before, after = [], []
        for _, mrn, text, _, _ in questions_of_record(summaries):
            found = await store.search(mrn, text, settings.VECTOR_TOP_K, in_full(summaries[mrn]))
            before.append(len(build_prompt(text, summaries[mrn])))
            after.append(len(build_prompt(text, summaries[mrn], snippets=[(m.title, m.text) for m in found])))
        added = [b - a for a, b in zip(before, after)]
        result["demo_data"] = {"questions": len(added), "prompt_characters_mean": round(statistics.mean(before)),
                               "added_mean": round(statistics.mean(added)), "added_most": max(added)}
    finally:
        pool = await store._connections()
        await pool.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        await store.close()
    return result


async def main(args):
    url = os.environ.get("EVAL_POSTGRES_URL", "")
    if not url or urlsplit(url).hostname not in LOCAL_HOSTS:
        raise SystemExit("Set EVAL_POSTGRES_URL to a Postgres with pgvector on this computer")
    summaries = patients()
    embedder = LocalEmbedder(settings.MODEL_CACHE_DIR)
    started = time.perf_counter()
    embedder.load()
    loaded = round(time.perf_counter() - started, 2)
    report = {"model_load_seconds": loaded, "runs": [await measure(url, e, summaries) for e in (embedder, FakeEmbedder())]}
    print(json.dumps(report, indent=1, ensure_ascii=False))
    if args.save:
        Path(args.save).write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--save", help="Also write the numbers to this file")
    asyncio.run(main(parser.parse_args()))
