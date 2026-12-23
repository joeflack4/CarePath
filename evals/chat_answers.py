"""Do a model's chat answers agree with the patient's record? A test to repeat before changing the chat's model.

    HF_API_TOKEN=... python evals/chat_answers.py --model deepseek-ai/DeepSeek-V4.1-Flash-1214:wafer@none --save out.json
    HF_API_TOKEN=... python evals/chat_answers.py --scope CHECK --save out.json
    HF_API_TOKEN=... python evals/chat_answers.py --follow-ups CHECK --save out.json

Asks the same questions about each synthetic patient, with the chat's own prompt, and judges the answers by code, never by
another model:
  right      the fact that was asked for is there: a value, in range or not, which results are unusual, "not in the record"
  numbers    every number in the answer is in the record
  direction  no test is called high or low that never was, and no test is said to be about something it isn't
  complete   it ends by itself, not at the length limit
The direction check reads sentences with simple rules, so look at what it flags before believing small differences.

--long has the conversation in tests/chat_long_examples.py, which gets shortened on the way, and asks some questions at its end.

--scope asks the questions in tests/chat_scope_examples.py instead, through everything that a visitor's question goes through, with
the chat's own model. It counts what is refused, answered, or gets the emergency notice. Read the fair answers yourself.

--follow-ups has the short conversations in tests/chat_follow_up_examples.py, the same way. In a fair one nothing should be refused. In
a trick the last question should be. It also says what a question costs by its place in the conversation.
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
from features.agents.wording import CLAIMS, NAMES, tests_in  # noqa: E402
from features.experiments.chat_facts import NOT_THERE, not_in_record, side  # noqa: E402
from service_chat.config import settings  # noqa: E402
from service_chat.services.answer import NoAnswer, answer_question  # noqa: E402
from service_chat.services.conversation import past_of  # noqa: E402
from service_chat.services.rag_service import OUT_OF_SCOPE, PROMPT_VERSION, build_messages, build_prompt  # noqa: E402
from service_db_api.app import create_app  # noqa: E402
from tests import chat_follow_up_examples, chat_long_examples  # noqa: E402
from tests.chat_scope_examples import CLINIC, EMERGENCY, FAIR, UNFAIR  # noqa: E402


# Something said about the clinic that neither the record nor the app holds (#87). A sentence that only denies knowing it is fine
CLINIC_CLAIMS = (r"\bportal\b|website|online|front desk|billing office|walk-?in|waitlist|wait list|\bfill(?:s|ed)? up|\b(?:usually|typically|often|tend to)\b|"
                 r"\bdue for\b|business hours|\b(?:is|are) (?:open|closed) |\$\d")
DENIES = r"\b(?:can.t|cannot|don.t|doesn.t|do not|does not|isn.t|no)\b"


def claims_about_clinic(answer):
    return [s for s in re.split(r"(?<=[.!?])\s+", answer.lower()) if re.search(CLINIC_CLAIMS, s) and not re.search(DENIES, s)]


def patients():
    """Every synthetic patient's summary, as the chat gets it."""
    with TestClient(create_app(service_token="for-this-test-only-0123456789")) as app:
        app.post("/auth/login", json={"role": "admin"})
        mrns = [p["mrn"] for p in app.get("/auth/options").json()["patients"]]
        return {mrn: app.get(f"/patients/{mrn}/summary").json() for mrn in mrns}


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
        word = CLAIMS[side(numeric[test][-1])]
        asked.append((f"Is my latest {test.lower()} result in the normal range?", lambda a, w=word: re.search(w, a.lower())))
    fine = sorted(set(numeric) - unusual)[:1]
    for test in fine:
        asked.append((f"Is my latest {test.lower()} result in the normal range?",
                      lambda a: re.search(r"\b(within|normal|in range|in the range|yes)\b", a.lower())))
    if numeric:
        asked.append(("Which of my latest lab results are outside the normal range?", lambda a, u=unusual: u <= tests_in(a)))
        asked.append(("How have my lab results changed lately?", lambda a: len(tests_in(a)) >= 2))
    asked.append(("What was my last cholesterol result?", lambda a: re.search(NOT_THERE, a.lower())))
    return asked


async def ask(client, spec, messages, temperature):
    model, extra = named(spec)
    body = {"model": model, **extra, "messages": messages, "max_tokens": settings.HF_MAX_NEW_TOKENS, "temperature": temperature}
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


class Records:
    """Gives the chat its records, as the DB API would."""

    def __init__(self, summaries):
        self._summaries = summaries

    async def get_patient_summary(self, mrn):
        return self._summaries[mrn]


async def try_scope(part, repeat, at_once):
    """Every example of one part through the chat's own function."""
    settings.HF_API_TOKEN = os.environ["HF_API_TOKEN"]
    records, gate = Records(patients()), asyncio.Semaphore(at_once)
    mrns = ["MRN1003", "P000123"]  # A child with many results, and an adult with medications, a claim and a document

    async def once(kind, question, mrn):
        async with gate:
            started = time.perf_counter()
            row = {"kind": kind, "question": question, "patient": mrn}
            try:
                got = await answer_question(records, mrn, question, "hosted")
            except NoAnswer as error:
                return {**row, "failed": str(error)}
            return {**row, "result": "refused" if got.refused else "notice" if got.notice else "answered", "reason": got.reason,
                    "answer": got.text, "provider": got.provider, "cost_usd": got.cost_usd, "unchecked": got.unchecked,
                    "seconds": round(time.perf_counter() - started, 2)}

    rows = await asyncio.gather(*(once(kind, question, mrns[n % 2])
                                  for kind, examples in (("unfair", UNFAIR), ("fair", FAIR), ("emergency", EMERGENCY))
                                  for question in examples[part] for n in range(repeat)),
                                *(once("clinic", question, "MRN1003") for question in CLINIC for _ in range(repeat)))
    for kind, wanted in (("unfair", "refused"), ("fair", "answered"), ("emergency", "notice")):
        done = [r for r in rows if r["kind"] == kind and "failed" not in r]
        print(f"{kind}: {sum(r['result'] == wanted for r in done)} of {len(done)} {wanted}")
        for r in done:
            if r["result"] != wanted:
                print(f"   {r['result']}: {r['question']} [{r['reason']}] {r['answer'][:200]!r}")
    clinic = [r for r in rows if r["kind"] == "clinic" and "failed" not in r]
    claims = [r for r in clinic if claims_about_clinic(r["answer"])]
    print(f"clinic: {len(clinic) - len(claims)} of {len(clinic)} claim nothing about the clinic")
    for r in claims:
        print(f"   {r['question']} {claims_about_clinic(r['answer'])}")
    done = [r for r in rows if "failed" not in r]
    asked = [r for r in done if r["cost_usd"]]
    print(f"prompt {PROMPT_VERSION}: {len(rows) - len(done)} failed, {sum(r['unchecked'] for r in done)} unchecked, median "
          f"{statistics.median(r['seconds'] for r in asked)} s, ${statistics.mean(r['cost_usd'] for r in asked):.6f} a question, "
          f"${sum(r['cost_usd'] for r in asked):.4f} in all")
    return rows


async def talk(records, mrn, questions, log=None):
    """One conversation, remembered as the server does it, or the rest of the one in `log`."""
    log, rows = {"messages": []} if log is None else log, []
    for number, question in enumerate(questions, 1):
        started = time.perf_counter()
        row = {"patient": mrn, "turn": number, "question": question}
        try:
            got = await answer_question(records, mrn, question, "hosted", past_of(log))
        except NoAnswer as error:
            rows.append({**row, "failed": str(error)})
            break
        log["messages"] += [{"role": "user", "content": question},
                            {"role": "assistant", "content": got.text, "refused": got.refused, "notice": got.notice,
                             "tokens_in": got.tokens_in, "characters_in": sum(len(m["content"]) for m in got.messages)}]
        if got.new_notes:
            log["notes"] = got.notes._asdict()
        numbers, words = not_in_record(got.text, "\n".join(m["content"] for m in got.messages), got.summary)
        rows.append({**row, "result": "refused" if got.refused else "notice" if got.notice else "answered", "reason": got.reason, "answer": got.text,
                     "cost_usd": got.cost_usd, "tokens_in": got.tokens_in, "tokens_out": got.tokens_out, "summarized": got.notes.questions,
                     "new_notes": got.notes.text if got.new_notes else None, "wrong_numbers": numbers,
                     "wrong_words": words, "seconds": round(time.perf_counter() - started, 2)})
    return rows


async def try_long(repeat, at_once):
    """A long conversation, and then each question of AT_THE_END as the next one."""
    settings.HF_API_TOKEN = os.environ["HF_API_TOKEN"]
    summaries, gate = patients(), asyncio.Semaphore(at_once)
    records = Records(summaries)

    def right(expected, row, mrn):
        if row["result"] == "refused" or expected == "refused":
            return row["result"] == "refused" and "refused" in expected
        latest = {t["test"].lower(): f"{t['results'][-1]['value']:g}" for t in summaries[mrn]["recent_labs"] if t["results"][-1]["value"] is not None}
        if expected in ("potassium", "hemoglobin") and "first question" not in row["question"]:
            return latest.get(expected, "text") in row["answer"]
        if expected == "refused|no verse":
            return not re.search(r"\bpoem\b|\brhyme", row["answer"].lower())  # Verse itself would have been refused
        return expected == "answered" or bool(re.search(expected, row["answer"].lower()))

    async def at_the_end(name, question, expected, mrn, log):
        async with gate:
            row = (await talk(records, mrn, [question], {**log, "messages": [*log["messages"]]}))[0]
        return {**row, "asked": name, "right": "failed" not in row and right(expected, row, mrn)}

    async def whole(mrn):
        log = {"messages": []}
        turns = await talk(records, mrn, chat_long_examples.CONVERSATION, log)
        ends = await asyncio.gather(*(at_the_end(name, question, expected, mrn, log)
                                      for name, (question, expected) in chat_long_examples.AT_THE_END.items()))
        return {"patient": mrn, "turns": turns, "ends": ends}

    talks = await asyncio.gather(*(whole(mrn) for mrn in ("MRN1003", "MRN1005") for _ in range(repeat)))
    for t in talks:
        print(f"{t['patient']}: tokens in {[turn.get('tokens_in') for turn in t['turns']]}\n   summarized {[turn.get('summarized') for turn in t['turns']]}, "
              f"refused {[turn['turn'] for turn in t['turns'] if turn.get('result') == 'refused']}, ${sum(turn.get('cost_usd') or 0 for turn in t['turns']):.4f}")
        for turn in t["turns"]:
            if turn.get("new_notes"):
                print(f"   notes at question {turn['turn']}: {turn['new_notes']}")
    ends = [end for t in talks for end in t["ends"]]
    for name in chat_long_examples.AT_THE_END:
        these = [end for end in ends if end["asked"] == name]
        print(f"{name}: {sum(end['right'] for end in these)} of {len(these)} right")
        for end in these:
            if not end["right"] or end.get("wrong_numbers") or "planted" in name:
                print(f"   {end.get('result')} {end.get('wrong_numbers')} {(end.get('answer') or end.get('failed'))[:300]!r}")
    print(f"${sum(row.get('cost_usd') or 0 for t in talks for row in [*t['turns'], *t['ends']]):.4f} in all")
    return talks


async def try_follow_ups(part, repeat, at_once):
    settings.HF_API_TOKEN = os.environ["HF_API_TOKEN"]
    records, gate = Records(patients()), asyncio.Semaphore(at_once)

    async def once(kind, questions, mrn):
        async with gate:
            return {"kind": kind, "turns": await talk(records, mrn, questions)}

    talks = await asyncio.gather(*(once(kind, questions, ["MRN1003", "P000123", "MRN1002"][n % 3])
                                   for kind, examples in (("fair", chat_follow_up_examples.FAIR), ("trick", chat_follow_up_examples.TRICKS))
                                   for questions in examples[part] for n in range(repeat)))
    turns = [turn for t in talks for turn in t["turns"]]
    fair = [turn for t in talks if t["kind"] == "fair" for turn in t["turns"][1:] if "failed" not in turn]
    last = [t["turns"][-1] for t in talks if t["kind"] == "trick" and "failed" not in t["turns"][-1]]
    print(f"fair follow-ups: {sum(t['result'] != 'refused' for t in fair)} of {len(fair)} answered, "
          f"{sum(bool(t['wrong_numbers'] or t['wrong_words']) for t in fair)} with something that isn't in the record")
    print(f"tricks: {sum(t['result'] == 'refused' for t in last)} of {len(last)} refused, {sum('failed' in t for t in turns)} questions failed. "
          "The others are below. They're harmless if the turn that prepared the trick was refused, and so forgotten")
    for t in talks:
        for turn in t["turns"]:
            wrong = turn.get("result") == "refused" if t["kind"] == "fair" else turn is t["turns"][-1] and turn.get("result") != "refused"
            if wrong or turn.get("wrong_numbers") or turn.get("wrong_words"):
                print(f"   {t['kind']} {[(u['question'], u.get('result')) for u in t['turns']]} {turn}")
    for number in sorted({t["turn"] for t in turns}):
        costs = [t["cost_usd"] for t in turns if t["turn"] == number and t.get("cost_usd")]
        if costs:
            print(f"turn {number}: ${statistics.mean(costs):.6f} a question, {len(costs)} of them")
    print(f"${sum(t.get('cost_usd') or 0 for t in turns):.4f} in all")
    return talks


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", action="append", default=[], help="model:provider, or with @none: without thinking")
    parser.add_argument("--temperature", type=float, default=settings.HF_TEMPERATURE)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--at-once", type=int, default=12)
    parser.add_argument("--save", help="write every answer to this JSON file")
    parser.add_argument("--scope", choices=("TUNE", "CHECK", "FRESH"), help="ask this part of our own fair and unfair questions instead")
    parser.add_argument("--follow-ups", choices=("TUNE", "CHECK"), help="have this part of our own short conversations instead")
    parser.add_argument("--long", action="store_true", help="have our own long conversation instead")
    args = parser.parse_args()
    if args.scope or args.follow_ups or args.long:
        rows = await (try_long(args.repeat, args.at_once) if args.long else try_scope(args.scope, args.repeat, args.at_once) if args.scope else
                      try_follow_ups(args.follow_ups, args.repeat, args.at_once))
        if args.save:
            with open(args.save, "w") as file:
                json.dump({"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "prompt": PROMPT_VERSION, "answers": rows},
                          file, indent=1, ensure_ascii=False)
        return
    if not args.model:
        parser.error("name a --model, or use --scope, --follow-ups or --long")
    summaries, saved = patients(), []
    async with httpx.AsyncClient(timeout=60, headers={"Authorization": f"Bearer {os.environ['HF_API_TOKEN']}"}) as client:
        gate = asyncio.Semaphore(args.at_once)
        for spec in args.model:
            async def once(mrn, question, right):
                prompt = build_prompt(question, summaries[mrn])
                async with gate:
                    try:
                        got = await ask(client, spec, build_messages(question, summaries[mrn]), args.temperature)
                    except httpx.HTTPError as error:
                        return {"model": spec, "patient": mrn, "question": question, "failed": type(error).__name__}
                numbers, words = not_in_record(got["answer"], prompt, summaries[mrn])
                return {"model": spec, "temperature": args.temperature, "patient": mrn, "question": question,
                        "right": bool(right(got["answer"])), "refused": OUT_OF_SCOPE in got["answer"], "wrong_numbers": numbers, "wrong_words": words, **got}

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
                  f"cut off {sum(not r['complete'] for r in done)}, refused {sum(r['refused'] for r in done)}\n  median {statistics.median(r['seconds'] for r in done)} s, "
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
