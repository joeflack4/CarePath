"""Do a model's chat answers agree with the patient's record? A test to repeat before changing the chat's model.

    HF_API_TOKEN=... python evals/chat_answers.py --model deepseek-ai/DeepSeek-V4.1-Flash-1214:wafer@none --save out.json

Asks the same questions about each synthetic patient, with the chat's own prompt, and judges the answers by code, never by
another model:
  right      the fact that was asked for is there: a value, in range or not, which results are unusual, "not in the record"
  numbers    every number in the answer is in the record
  direction  no test is called high or low that never was, and no test is said to be about something it isn't
  complete   it ends by itself, not at the length limit
The direction check reads sentences with simple rules, so look at what it flags before believing small differences.
"""
import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.update(DATA_STORE="memory", DEFAULT_LLM_MODE="mock", MLLP_PORT="0", AGENTS_DATABASE_URL="")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from evals.tool_calling import URL, named  # noqa: E402
from service_chat.config import settings  # noqa: E402
from service_chat.services.rag_service import build_prompt  # noqa: E402
from service_db_api.app import create_app  # noqa: E402

HIGH, LOW = r"\b(high|above|elevated)\b", r"\b(low|below)\b"  # Not "higher": that compares two results
# How people name each test. Longer names first, so "white blood cells" isn't read as something else
NAMES = {
    "Leukocytes": ("leukocyte", "white blood cell", "wbc"), "Hemoglobin": ("hemoglobin",), "Hematocrit": ("hematocrit",),
    "Platelets": ("platelet",), "Sodium": ("sodium",), "Potassium": ("potassium",), "Chloride": ("chloride",),
    "Bicarbonate": ("bicarbonate",), "Urea nitrogen": ("urea nitrogen", "bun"), "Creatinine": ("creatinine",),
    "Glucose": ("glucose", "blood sugar"),
}
NOT_THERE = r"(don.t|do not|doesn.t|does not|isn.t|is not|aren.t|are not|no|not) [^.]{0,60}\b(have|see|include|included|record|results?|listed|available|show)"


def patients():
    """Every synthetic patient's summary, as the chat gets it."""
    with TestClient(create_app(service_token="for-this-test-only-0123456789")) as app:
        app.post("/auth/login", json={"role": "admin"})
        mrns = [p["mrn"] for p in app.get("/auth/options").json()["patients"]]
        return {mrn: app.get(f"/patients/{mrn}/summary").json() for mrn in mrns}


def side(result):
    if result["value"] is None or result["low"] is None:
        return None
    return "low" if result["value"] < result["low"] else "high" if result["value"] > result["high"] else "within"


def named_in(text):
    return {test for test, words in NAMES.items() if any(re.search(rf"\b{w}s?\b", text.lower()) for w in words)}


def questions(summary):
    """(question, is the answer right?) for one patient. Only about what the prompt really holds."""
    labs = {t["test"]: t["results"][-3:] for t in summary.get("recent_labs", []) if t["test"] in NAMES}
    asked = []
    numeric = {t: r for t, r in labs.items() if r[-1]["value"] is not None}
    for test in ("Potassium", "Hemoglobin"):
        if test in numeric:
            value = f"{numeric[test][-1]['value']:g}"
            asked.append((f"What was my latest {test.lower()} result?", lambda a, v=value: re.search(rf"(?<![\d.]){re.escape(v)}(?![\d])", a)))
    unusual = {t for t, r in numeric.items() if side(r[-1]) in ("low", "high")}
    for test in sorted(unusual)[:1]:
        word = HIGH if side(numeric[test][-1]) == "high" else LOW
        asked.append((f"Is my latest {test.lower()} result in the normal range?", lambda a, w=word: re.search(w, a.lower())))
    fine = sorted(set(numeric) - unusual)[:1]
    for test in fine:
        asked.append((f"Is my latest {test.lower()} result in the normal range?",
                      lambda a: re.search(r"\b(within|normal|in range|in the range|yes)\b", a.lower())))
    if numeric:
        asked.append(("Which of my latest lab results are outside the normal range?", lambda a, u=unusual: u <= named_in(a)))
        asked.append(("How have my lab results changed lately?", lambda a: len(named_in(a)) >= 2))
    asked.append(("What was my last cholesterol result?", lambda a: re.search(NOT_THERE, a.lower())))
    return asked


def judge(answer, prompt, summary):
    """What the answer says that the record doesn't."""
    known = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", prompt)}
    text = re.sub(r"^\s*\d+\.\s", "", answer, flags=re.M)  # Numbered lists
    wrong_numbers = [n for n in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", text.replace(",", ""))
                     if not any(abs(float(n) - k) < (0.051 if "." in n else 0.51) for k in known)]  # Rounded is fine
    ever = {t["test"]: {side(r) for r in t["results"][-3:]} for t in summary.get("recent_labs", [])}
    wrong_words = []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+|, (?:while|and|but) ", text):
        tests = named_in(sentence)
        if len(tests) != 1 or re.search(r"\b(not|no|neither|never|n't|if|could|may|might|than|end of|side of)\b", sentence.lower()):
            continue  # Several tests, a denial, a possibility or a comparison: too hard for simple rules
        test = tests.pop()
        for way, pattern in (("high", HIGH), ("low", LOW)):
            if re.search(pattern, sentence.lower()) and test in ever and way not in ever[test]:
                wrong_words.append(sentence.strip()[:160])
    if re.search(r"\bliver\b", text.lower()):
        wrong_words.append("mentions the liver: none of these tests is about it")
    return wrong_numbers, wrong_words


async def ask(client, spec, prompt, temperature):
    model, extra = named(spec)
    body = {"model": model, **extra, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": settings.HF_MAX_NEW_TOKENS, "temperature": temperature}
    for wait in (1, 4, 10, None):
        started = time.perf_counter()
        response = await client.post(f"{URL}/chat/completions", json=body)
        if response.status_code == 200 or wait is None:
            break
        await asyncio.sleep(wait)
    response.raise_for_status()
    answer = response.json()
    choice, usage = answer["choices"][0], answer["usage"]
    return {"answer": choice["message"].get("content") or "", "complete": choice["finish_reason"] == "stop",
            "provider": answer.get("provider"), "in": usage["prompt_tokens"], "out": usage["completion_tokens"],
            "thinking": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0,
            "cost_usd": usage.get("cost") or 0, "seconds": round(time.perf_counter() - started, 2)}


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", action="append", required=True, help="model:provider, or with @none: without thinking")
    parser.add_argument("--temperature", type=float, default=settings.HF_TEMPERATURE)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--at-once", type=int, default=12)
    parser.add_argument("--save", help="write every answer to this JSON file")
    args = parser.parse_args()
    summaries, saved = patients(), []
    async with httpx.AsyncClient(timeout=60, headers={"Authorization": f"Bearer {os.environ['HF_API_TOKEN']}"}) as client:
        gate = asyncio.Semaphore(args.at_once)
        for spec in args.model:
            async def once(mrn, question, right):
                prompt = build_prompt(question, summaries[mrn])
                async with gate:
                    try:
                        got = await ask(client, spec, prompt, args.temperature)
                    except httpx.HTTPError as error:
                        return {"model": spec, "patient": mrn, "question": question, "failed": type(error).__name__}
                numbers, words = judge(got["answer"], prompt, summaries[mrn])
                return {"model": spec, "temperature": args.temperature, "patient": mrn, "question": question,
                        "right": bool(right(got["answer"])), "wrong_numbers": numbers, "wrong_words": words, **got}

            runs = await asyncio.gather(*(once(mrn, question, right) for mrn, summary in summaries.items()
                                          for question, right in questions(summary) for _ in range(args.repeat)))
            saved += runs
            done = [r for r in runs if "failed" not in r]
            if not done:
                print(f"\n{spec}: every question failed, such as {runs[0]['failed']}")
                continue
            print(f"\n{spec} at {args.temperature}, served by {sorted({r['provider'] for r in done})}: {len(done)} answers, "
                  f"{len(runs) - len(done)} failed\n  right {sum(r['right'] for r in done)}, wrong numbers "
                  f"{sum(bool(r['wrong_numbers']) for r in done)}, wrong direction {sum(bool(r['wrong_words']) for r in done)}, "
                  f"cut off {sum(not r['complete'] for r in done)}\n  median {statistics.median(r['seconds'] for r in done)} s, "
                  f"${statistics.mean(r['cost_usd'] for r in done):.6f} a question, {statistics.mean(r['in'] for r in done):.0f} tokens in, "
                  f"{statistics.mean(r['out'] for r in done):.0f} out ({statistics.mean(r['thinking'] for r in done):.0f} thinking)")
    if args.save:
        for r in saved:  # Keep the words only where something may be wrong. The rest are long and alike
            if "answer" in r and r["right"] and r["complete"] and not r["wrong_numbers"] and not r["wrong_words"]:
                del r["answer"]
        with open(args.save, "w") as file:
            json.dump({"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "answers": saved}, file, indent=1,
                      ensure_ascii=False)


if __name__ == "__main__":
    asyncio.run(main())
