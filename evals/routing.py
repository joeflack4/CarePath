"""Who should handle a request: plain rules, Jev or a language model? Compared on requests written by someone who hadn't seen the rules.

    TYPESAFE_API_KEY=... HF_API_TOKEN=... python evals/routing.py --save out.json

The app uses the language model, with the rules for emergencies and when it can't be asked. Jev runs only here, on made-up requests. Counted most carefully is the mistake
that matters: a request for a person that is sent to the chat.
"""
import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from features.agents import settings  # noqa: E402
from features.agents.model import HostedModel, ModelError  # noqa: E402
from features.inbox.routing import OPTIONS, QUESTION, ask_model, by_rules  # noqa: E402

REQUESTS = Path(__file__).parent / "data" / "routing-requests.json"
JEV_URL, JEV_MODEL = "https://api.typesafe.ai/v1/systemone", "jev-1.16.0"  # Pinned: "latest" moves
JEV_PRICE = 0.042e-6  # Dollars for a token in, the list price. Tokens out are free
MODEL = HostedModel(settings.AGENT_MODEL, settings.HF_API_TOKEN, settings.AGENT_REASONING_EFFORT)


async def with_rules(client, text, turn):
    return {"to": by_rules(text), "sure": None, "cost_usd": 0.0}


async def with_jev(client, text, turn):
    names = list(OPTIONS)
    names = names[turn % 4:] + names[:turn % 4]  # It leans towards the first option, so the order changes
    body = {"model": JEV_MODEL, "state": {"message": text},
            "questions": {"to": {"type": "choice", "instructions": QUESTION, "criteria": {n: OPTIONS[n] for n in names}}}}
    response = await client.post(JEV_URL, json=body, headers={"Authorization": f"Bearer {os.environ['TYPESAFE_API_KEY']}"})
    response.raise_for_status()
    answer = response.json()
    found = answer["answers"]["to"]
    return {"to": found["choice"], "sure": found.get("confidence"), "cost_usd": answer["usage"]["input_tokens"] * JEV_PRICE}


class Counting:
    """The app's model, which also remembers what the last call cost."""

    name, cost = MODEL.name, 0.0

    async def reply(self, messages, tools):
        answer = await MODEL.reply(messages, tools)
        self.cost = answer.cost_usd
        return answer


async def with_language_model(client, text, turn):
    model = Counting()
    try:
        return {"to": await ask_model(model, text), "sure": None, "cost_usd": model.cost}
    except ModelError as error:
        return {"to": by_rules(text), "sure": None, "cost_usd": model.cost, "failed": str(error)}


WAYS = {"rules": with_rules, "jev": with_jev, "language model": with_language_model}


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--way", action="append", choices=list(WAYS))
    parser.add_argument("--part", choices=("tune", "test"), default="test", help="the rules were improved on tune, never on test")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--at-once", type=int, default=12)
    parser.add_argument("--mistakes", action="store_true", help="show the requests that went wrong")
    parser.add_argument("--save")
    args = parser.parse_args()
    requests, saved = [r for r in json.loads(REQUESTS.read_text(encoding="utf-8")) if r["part"] == args.part], []
    gate = asyncio.Semaphore(args.at_once)
    async with httpx.AsyncClient(timeout=30) as client:
        for way in args.way or WAYS:
            async def once(number, request, turn):
                async with gate:
                    for wait in (1, 3, None):
                        started = time.perf_counter()
                        try:
                            got = await WAYS[way](client, request["text"], turn)
                            break
                        except httpx.HTTPError as error:
                            if wait is None:  # As the app would: when it can't be asked, a person decides
                                got = {"to": "person", "sure": None, "cost_usd": 0.0, "failed": type(error).__name__}
                                break
                            await asyncio.sleep(wait)
                chosen = got["to"]  # The requests have no label of their own for an emergency: it's one for a person
                got["to"] = "person" if chosen == "emergency" else chosen
                return {"way": way, "request": number, "want": request["to"], "hard": request["hard"], "turn": turn, "emergency": chosen == "emergency",
                        "seconds": round(time.perf_counter() - started, 3), **got}

            runs = await asyncio.gather(*(once(n, r, t) for n, r in enumerate(requests)
                                          for t in range(1 if way == "rules" else args.repeat)))
            saved += runs
            right = [r for r in runs if r["to"] == r["want"]]
            mixed = sum(len({r["to"] for r in runs if r["request"] == n}) > 1 for n in range(len(requests)))
            print(f"\n{way}: right {len(right)}/{len(runs)} ({100 * len(right) / len(runs):.0f}%), hard ones "
                  f"{sum(r['hard'] for r in right)}/{sum(r['hard'] for r in runs)}\n  should reach a person but went to the chat: "
                  f"{sum(r['want'] == 'person' and r['to'] == 'chat' for r in runs)}/{sum(r['want'] == 'person' for r in runs)}, "
                  f"interrupted a person for nothing: {sum(r['want'] == 'chat' and r['to'] != 'chat' for r in runs)}/"
                  f"{sum(r['want'] == 'chat' for r in runs)}\n  other answer when asked again: {mixed} of {len(requests)}, failed "
                  f"{sum('failed' in r for r in runs)}, median {statistics.median(r['seconds'] for r in runs):.3f} s, "
                  f"${1000 * statistics.mean(r['cost_usd'] for r in runs):.4f} for 1,000")
            print("  mistakes:", dict(Counter(f"{r['want']} > {r['to']}" for r in runs if r["to"] != r["want"])))
            for r in runs if args.mistakes else ():
                if r["to"] != r["want"]:
                    print(f"    {r['want']} > {r['to']}: {requests[r['request']]['text']}")
    if args.save:
        lines = ",\n".join(json.dumps(r) for r in saved)
        Path(args.save).write_text(f'{{"run_at": "{datetime.now(timezone.utc).isoformat(timespec="seconds")}", "runs": [\n{lines}\n]}}\n',
                                   encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
