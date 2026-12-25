"""
What would the chat's tools add (docs/design-tools.md)? The length of what the model gets, the time of a lookup on this computer, and
which questions of our own sets could need one at all.

    python evals/chat_tools.py --save out.json

No language model is asked and nothing costs money. It needs service_chat/requirements-mcp.txt. It measures the tools only, never an
answer of the chat.
"""
import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from pathlib import Path

os.environ.update(DATA_STORE="memory", DEFAULT_LLM_MODE="mock", MLLP_PORT="0", AGENTS_DATABASE_URL="", ENABLE_CHAT_TOOLS="false")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402
from mcp.client import Client  # noqa: E402

from features.experiments.chat import CHARACTERS, PRICE_IN, PRICE_OUT  # noqa: E402
from features.experiments.chat_facts import ASKED, CHILDREN  # noqa: E402
from service_chat.config import settings  # noqa: E402
from service_chat.services.rag_service import build_messages  # noqa: E402
from service_chat.tools.loop import TOOL_RULES  # noqa: E402
from service_chat.tools.server import build_server, offered  # noqa: E402
from service_db_api.app import create_app  # noqa: E402

QUESTIONS = Path(__file__).parent.parent / "features" / "experiments" / "questions"
# The fair questions of chat-scope whose full answer may need what the prompt leaves out, labelled by hand, with the tool for it
NEEDS = {"m-fair-02": "lab_history", "m-fair-10": "lab_history", "m-fair-15": "lab_history"}
# The same for evals/chat_answers.py --past, which asks about what is long ago (#160). Those not named are answered by the prompt
PAST_NEEDS = {"older potassium": "lab_history", "older sodium": "lab_history", "an old visit": "visit_details"}


def characters(messages, tools=()):
    return sum(len(m["content"]) for m in messages) + (len(TOOL_RULES) + 2 + len(json.dumps(list(tools), ensure_ascii=False)) if tools else 0)


async def measure(api):
    api.post("/auth/login", json={"role": "admin"})
    mrns = [p["mrn"] for p in api.get("/auth/options").json()["patients"]]

    async def read(path, params=None):
        response = api.get(path, params=params)
        response.raise_for_status()
        return response.json()

    patients, times, setups, sizes = {}, [], [], []
    for mrn in mrns:
        summary = await read(f"/patients/{mrn}/summary")
        messages = build_messages("What was my latest potassium result?", summary)
        specs = offered(summary)
        entry = patients[mrn] = {"tools": list(specs), "prompt_characters": characters(messages), "results_characters": {}}
        if not specs:
            entry["with_tools_characters"] = entry["prompt_characters"]
            continue
        started = time.perf_counter()
        async with Client(build_server(read, mrn, summary, settings.CHAT_TOOL_RESULT_CHARACTERS)) as client:
            listed = (await client.list_tools()).tools
            setups.append((time.perf_counter() - started) * 1000)
            definitions = [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}}
                           for t in listed]
            entry["with_tools_characters"] = characters(messages, definitions)
            for name, spec in specs.items():
                for test in spec.properties["test"]["enum"] if name == "lab_history" else [None]:
                    started = time.perf_counter()
                    result = await client.call_tool(name, {"test": test} if test else {})
                    times.append((time.perf_counter() - started) * 1000)
                    assert not result.is_error, (mrn, name)
                    size = len(result.content[0].text)
                    sizes.append(size)
                    entry["results_characters"][name] = max(size, entry["results_characters"].get(name, 0))

    asked = {"chat-facts": [(f"{name}-{mrn}", mrn) for mrn in CHILDREN for name in ASKED]}
    for part in ("improve", "measure"):
        asked[f"chat-scope {part}, the fair ones"] = [(q["id"], q["patient"]) for q in json.loads((QUESTIONS / f"scope-{part}.json").read_text())
                                                      if q["kind"] == "fair"]
    questions = {name: {"questions": len(found), "offered_tools": sum(bool(patients[mrn]["tools"]) for _, mrn in found),
                        "could_need_one": [id for id, _ in found if id in NEEDS]} for name, found in asked.items()}

    offered_to = [p for p in patients.values() if p["tools"]]
    added = statistics.mean(p["with_tools_characters"] - p["prompt_characters"] for p in offered_to)
    size = statistics.mean(p["prompt_characters"] for p in offered_to)

    def usd(characters_in, answer_tokens=200):
        return characters_in / CHARACTERS * PRICE_IN + answer_tokens * PRICE_OUT

    lookup = statistics.median(sizes)
    return {
        "patients": patients, "questions": questions, "past_questions_that_need_one": PAST_NEEDS,
        "added_characters_when_offered": round(added),
        "result_characters": {"median": round(lookup), "most": max(sizes)},
        "start_server_and_list_ms": {"median": round(statistics.median(setups), 2), "slowest": round(max(setups), 2)},
        "lookup_ms": {"lookups": len(times), "median": round(statistics.median(times), 2), "slowest": round(max(times), 2)},
        # Estimates with about list price, rather higher, and 200 tokens of answer
        "estimated_usd_a_question": {"without_tools": round(usd(size), 6), "offered_and_not_used": round(usd(size + added), 6),
                                     "one_lookup": round(usd(size + added, 30) + usd(size + added + lookup), 6)},
    }


async def main(args):
    with TestClient(create_app(service_token="for-this-measurement-only-0123456789")) as api:
        report = await measure(api)
    print(json.dumps(report, indent=1))
    if args.save:
        Path(args.save).write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--save", help="Also write the numbers to this file")
    asyncio.run(main(parser.parse_args()))
