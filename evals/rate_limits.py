"""Does the app limit questions as its settings say? The `rate_limit_enforced` measure of agent-metrics.yaml.

    python evals/rate_limits.py --save evals/results/rate-limits.json
    python scripts/check_metrics.py evals/results/rate-limits.json

Generated visitors ask the real app (combined, mock model, memory store), with a clock that only this script moves. It costs nothing,
never touches the live site, and the same seed asks the same questions.

What should happen comes from `Statement` below, written from docs/design-rate-limits.md, never from features/limits or
carepath_common/limits. A request is handled right if it is let through or refused as the statement says, and the time the app tells
is right too. Mistakes:
  let through      answered, though a limit says to refuse it
  refused wrongly  refused, though it's within every limit
  wrong time       rightly answered or refused, but with the wrong wait, or for the wrong limit
"""
import argparse
import importlib.util
import json
import math
import os
import random
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Settings are read on import. Run as a script, nothing from the environment or .env may reach a real model or database
if __name__ == "__main__":
    os.environ.update(
        DATA_STORE="memory", AGENTS_DATABASE_URL="", DEFAULT_LLM_MODE="mock", ALLOWED_LLM_MODES="", HF_API_TOKEN="",
        TYPESAFE_API_KEY="", APP_URL="", ENVIRONMENT="", LOGIN_MAX_PER_MINUTE="0", MLLP_PORT="0", SAMPLE_PAUSE_SECONDS="0",
        AGENT_CASES_PER_MINUTE="0", EXPERIMENT_OPEN="false", EXPERIMENT_WORKFLOWS="", MATCH_CHECK_WORKFLOWS="", LANGSMITH_TRACING="false",
    )

from fastapi.testclient import TestClient  # noqa: E402

from carepath_common import limits as address_limits  # noqa: E402
from features.agents import settings as agent_settings  # noqa: E402
from features.limits import settings as account_settings  # noqa: E402
from features.patient_record.synthetic import CHILDREN  # noqa: E402
from service_chat.config import settings as chat_settings  # noqa: E402
from service_combined.app import create_app  # noqa: E402
from service_combined.config import settings as combined_settings  # noqa: E402

METRIC = "rate_limit_enforced"
HOUR, MINUTE, DAY = 3600, 60, 86400
EDGES = (-1, 0, 1)  # Seconds: just before a boundary, at it and just after
MISTAKES = ("let through", "refused wrongly", "wrong time")


class Config(NamedTuple):
    name: str
    limit: int = 20  # CHAT_MAX_PER_HOUR
    hours: Tuple[float, ...] = (1, 2, 6, 24)  # CHAT_BLOCK_HOURS
    per_minute: int = 0  # TRIAGE_MAX_PER_MINUTE
    per_day: int = 0  # TRIAGE_MAX_PER_DAY


CONFIGS = (
    Config("defaults"),
    Config("small", limit=3),
    Config("short blocks", limit=5, hours=(0.5, 0.25, 1.5)),  # A later block may be shorter
    Config("one block", limit=4, hours=(1,)),
    Config("one question", limit=1, hours=(2, 3)),
    Config("off", limit=0),
    Config("per minute", limit=0, per_minute=5),
    Config("per day", limit=0, per_day=30),
    Config("all three", limit=8, hours=(1, 2), per_minute=6, per_day=80),
    Config("live site", per_minute=10, per_day=500),
)


class Person(NamedTuple):
    mrn: Optional[str]  # None: the admin
    address: str


class Expected(NamedTuple):
    by: Optional[str]  # None: let through. Otherwise the limit that refuses it: account, minute or day
    state: str = "ok"
    wait: Optional[int] = None  # Seconds: until the block ends, or for one let through, until the hour does


def place_of(person):
    """Where someone is. For IPv6, the /64 network is one address."""
    if ":" in person.address:
        return ":".join(person.address.split(":")[:4])  # The addresses here are all written out in full
    return person.address


def account_of(person):
    """An account at an address."""
    return person.mrn, place_of(person)


class Statement:
    """The rules, as plainly as they can be put."""

    def __init__(self, config):
        self.config = config
        self.accounts = {}
        self.minute = {}  # Address: when it was last let in
        self.day = []

    def account(self, person):
        return self.accounts.setdefault(account_of(person), {
            "asked": 0, "hour_ends": 0, "offenses": 0, "blocked_until": 0, "calm_at": 0, "paused": False,
        })

    def ask(self, person, at):
        config = self.config
        # The limits for each address and for everyone come first. What they refuse counts towards nothing
        recent = [t for t in self.minute.get(place_of(person), []) if at < t + MINUTE]
        self.day = [t for t in self.day if at < t + DAY]
        if config.per_minute and len(recent) >= config.per_minute:
            return Expected("minute")
        if config.per_day and len(self.day) >= config.per_day:
            return Expected("day")
        self.minute[place_of(person)] = recent + [at]
        self.day.append(at)

        if not config.limit:
            return Expected(None)
        mine = self.account(person)
        if mine["paused"]:
            return Expected("account", "paused")
        if at < mine["blocked_until"]:
            return Expected("account", "blocked", math.ceil(mine["blocked_until"] - at))
        if mine["offenses"] and at >= mine["calm_at"]:
            mine["offenses"] = 0
        if at >= mine["hour_ends"]:
            mine.update(asked=0, hour_ends=0)
        if mine["asked"] < config.limit:
            mine["asked"] += 1
            mine["hour_ends"] = mine["hour_ends"] or at + HOUR
            return Expected(None, wait=math.ceil(mine["hour_ends"] - at))
        mine.update(asked=0, hour_ends=0, offenses=mine["offenses"] + 1)
        if mine["offenses"] > len(config.hours):
            mine["paused"] = True
            return Expected("account", "paused")
        length = config.hours[mine["offenses"] - 1] * HOUR
        mine.update(blocked_until=at + length, calm_at=at + 2 * length)
        return Expected("account", "blocked", math.ceil(length))

    def unblock(self, person):
        self.accounts.pop(account_of(person), None)


def observe(response):
    if response.status_code == 200:
        usage = response.json().get("usage")
        return Expected(None, wait=usage and usage["resets_in"])
    if response.status_code != 429:
        raise RuntimeError(f"The app answered {response.status_code}: {response.text[:300]}")
    detail = response.json()["detail"]
    if isinstance(detail, str):
        return Expected("day" if "daily" in detail else "minute")
    usage, header = detail["usage"], response.headers.get("retry-after")
    wait = usage["blocked_for"]
    if header != (None if wait is None else str(wait)):  # The header must tell the same time
        wait = f"{wait}, but Retry-After {header}"
    return Expected("account", usage["state"], wait)


def mistake(want, got):
    if want == got:
        return None
    if want.by and not got.by:
        return "let through"
    if got.by and not want.by:
        return "refused wrongly"
    return "wrong time"


class Clock:
    def __init__(self):
        self.now = 1_800_000_000

    def __call__(self):
        return self.now


class World:
    """The app under one set of settings, its statement of what should happen, and what did."""

    def __init__(self, client, clock, sessions, config, results, rng):
        self.client, self.clock, self.sessions, self.config, self.results, self.rng = client, clock, sessions, config, results, rng
        self.expect = Statement(config)
        self.story, self.visitors = "", 0

    def start(self, story):
        """Every story begins with no questions asked by anyone."""
        self.story = story
        self.expect = Statement(self.config)
        self.client.app.state.rate_limiter = address_limits.RateLimiter()

    def someone(self, mrn=...):
        """A visitor at an address that no one has used."""
        self.visitors += 1
        number = CONFIGS_USED.setdefault(self.config, len(CONFIGS_USED))
        mrn = self.rng.choice(list(self.sessions)) if mrn is ... else mrn
        return Person(mrn, f"10.{number}.{self.visitors // 250}.{self.visitors % 250 + 1}")

    def wait(self, seconds):
        self.clock.now += seconds

    def until(self, moment):
        self.clock.now = max(self.clock.now, moment)

    def send(self, person):
        headers = {"Authorization": f"Bearer {self.sessions[person.mrn]}", "X-Forwarded-For": person.address}
        body = {"query": "What are my medications?", **({} if person.mrn else {"patient_mrn": "P000123"})}
        return observe(self.client.post("/api/triage", json=body, headers=headers))

    def record(self, want, got):
        self.results.append((self.config.name, self.story, want.by is not None, mistake(want, got)))

    def ask(self, person, times=1):
        for _ in range(times):
            want = self.expect.ask(person, self.clock.now)
            self.record(want, self.send(person))

    def at_once(self, people):
        """
        Requests of one account that arrive together. Which of them is refused is chance, so the answers are matched as a whole.
        """
        wants = [self.expect.ask(person, self.clock.now) for person in people]
        with ThreadPoolExecutor(8) as pool:
            gots = list(pool.map(self.send, people))
        others = []
        for got in gots:
            if got in wants:
                wants.remove(got)
                self.record(got, got)
            else:
                others.append(got)
        for want, got in zip(wants, others):
            self.record(want, got)

    def offend(self, person):
        """Ask until refused for it, all at this moment."""
        self.ask(person, self.config.limit + 1)

    # For the admin

    def admin(self, method, path):
        headers = {"Authorization": f"Bearer {self.sessions[None]}"}
        return self.client.request(method, "/api/limits" + path, headers=headers)

    def stopped(self):
        return {item["id"] for item in self.admin("GET", "/accounts").json()["items"]}


CONFIGS_USED = {}  # So that no two sets of settings share an address


# The stories. Each takes a world, and is skipped where its limit is off

def under_the_limit(world):
    for _ in range(4):
        person = world.someone()
        for _ in range(world.config.limit):
            world.ask(person)
            world.wait(world.rng.randint(0, HOUR // world.config.limit))
        world.wait(HOUR)
        world.ask(person, world.rng.randint(1, world.config.limit))


def hour_boundary(world):
    for edge in EDGES:
        person, started = world.someone(), world.clock.now
        world.ask(person)
        world.wait(world.rng.randint(1, HOUR // 2))
        world.ask(person, world.config.limit - 1)
        world.until(started + HOUR + edge)
        world.ask(person, 2)


def bursts(world):
    for extra in (0, 1, 7):
        person = world.someone()
        world.at_once([person] * (world.config.limit + extra))
        world.ask(person)


def repeat_offenses(world):
    """Each one just inside the time that counts as a repeat, up to the pause."""
    person = world.someone()
    for hours in world.config.hours:
        length = int(hours * HOUR)
        world.offend(person)
        ends = world.clock.now + length
        for moment in (world.clock.now + 1, world.clock.now + length // 2, ends - 1):  # Asking during a block
            world.until(moment)
            world.ask(person, 3)
        world.until(ends + length - 1)
    world.offend(person)
    for later in (0, HOUR, DAY, 365 * DAY):
        world.wait(later)
        world.ask(person, 2)


def block_boundaries(world):
    for step, hours in enumerate(world.config.hours):
        for edge in EDGES:
            person = world.someone()
            for before in world.config.hours[:step]:
                world.offend(person)
                world.wait(int(before * HOUR))
            world.offend(person)
            world.wait(int(hours * HOUR) + edge)
            world.ask(person, 2)


def calm_periods(world):
    for step, hours in enumerate(world.config.hours):
        for edge in EDGES:
            person = world.someone()
            for before in world.config.hours[:step]:
                world.offend(person)
                world.wait(int(before * HOUR))
            world.offend(person)
            world.wait(2 * int(hours * HOUR) + edge)
            world.offend(person)  # The next step if it's still a repeat, otherwise the first
            world.ask(person)


def unblocking(world):
    """An admin unblocks a blocked and a paused account. Someone else's block stays."""
    for steps in (1, len(world.config.hours) + 1):
        person, other = world.someone(), world.someone()
        world.offend(other)
        before = world.stopped()
        for step in range(steps):
            if step:
                world.wait(int(world.config.hours[step - 1] * HOUR))
            world.offend(person)
        # The list shows no address, so the new entry is found by what wasn't there before
        for id in world.stopped() - before:
            world.admin("POST", f"/accounts/{id}/unblock")
        world.expect.unblock(person)
        world.offend(person)  # It starts over, at the first block
        world.ask(other)


def several_visitors(world, rounds=60):
    """Visitors who share addresses and accounts, asking in any order, with time passing in odd and in telling amounts."""
    mrn, another = list(world.sessions)[1:3]
    n = world.someone().address.split(".", 1)[1]
    network = f"2001:db8:{world.rng.randrange(1, 0xffff):x}:1"
    people = [
        Person(mrn, f"11.{n}"), Person(another, f"11.{n}"), Person(None, f"11.{n}"),  # One office
        Person(mrn, f"12.{n}"),  # The same patient, elsewhere
        Person(mrn, f"{network}:0:0:0:1"), Person(mrn, f"{network}:ffff:0:0:9"),  # One IPv6 connection
    ]
    telling = [int(h * HOUR) for h in world.config.hours] + [MINUTE, HOUR, DAY]
    for _ in range(rounds):
        move = world.rng.random()
        if move < 0.45:
            world.ask(world.rng.choice(people), world.rng.randint(1, max(2, min(world.config.limit, 8))))
        elif move < 0.6:
            person = world.rng.choice(people)
            world.ask(person, (world.config.limit or world.config.per_minute or 3) + 1)
        elif move < 0.7:
            person = world.rng.choice(people)
            same = [p for p in people if account_of(p) == account_of(person)]
            world.at_once([world.rng.choice(same) for _ in range(8)])
        elif move < 0.85:
            world.wait(world.rng.choice(telling) + world.rng.choice(EDGES))
        else:
            world.wait(world.rng.randint(1, 2 * HOUR))


def minute_boundary(world):
    for edge in EDGES:
        world.start("minute boundary")
        person, started = world.someone(), world.clock.now
        neighbour = Person(None if person.mrn else list(world.sessions)[1], person.address)
        world.ask(person)
        world.wait(30)
        world.ask(person, world.config.per_minute - 1)
        world.ask(neighbour)  # The limit is for the address, whoever signs in
        world.ask(world.someone(), 2)
        network = f"2001:db8:{world.rng.randrange(1, 0xffff):x}"
        for last in range(1, world.config.per_minute + 2):  # One IPv6 connection that changes its address each time
            world.ask(Person(person.mrn, f"{network}:1:0:0:0:{last:x}"))
        world.ask(Person(person.mrn, f"{network}:2:0:0:0:1"))  # Another connection
        world.until(started + MINUTE + edge)
        world.ask(person, 3)


def day_boundary(world):
    for edge in EDGES:
        world.start("day boundary")
        started, asked = world.clock.now, 0
        while asked < world.config.per_day:
            times = min(world.config.per_minute or 4, world.config.limit or 4, 4, world.config.per_day - asked)
            world.ask(world.someone(), times)
            asked += times
            world.wait(20)
        world.ask(world.someone(), 2)  # Everyone together is over
        world.until(started + DAY + edge)
        world.ask(world.someone(), 2)


def under_the_limit_off(world):
    """Without a limit for accounts, many questions are no offense."""
    for _ in range(3):
        person = world.someone()
        for _ in range(8):
            world.ask(person, 4)
            world.wait(world.rng.randint(MINUTE, 10 * MINUTE))


def stories(config):
    if config.limit and not config.per_day:
        yield from (under_the_limit, hour_boundary, bursts, repeat_offenses, block_boundaries, calm_periods)
        if not config.per_minute:
            yield unblocking
    if not config.limit:
        yield under_the_limit_off
    yield several_visitors
    if config.per_minute:
        yield minute_boundary
    if config.per_day:
        yield day_boundary


@contextmanager
def replaced(changes):
    """Set attributes, and put back what was there."""
    before = [(target, name, getattr(target, name)) for target, name, _ in changes]
    try:
        for target, name, value in changes:
            setattr(target, name, value)
        yield
    finally:
        for target, name, value in before:
            setattr(target, name, value)


def settings_for(config):
    return [
        (account_settings, "CHAT_MAX_PER_HOUR", config.limit),
        (account_settings, "CHAT_BLOCK_HOURS", ",".join(str(h) for h in config.hours)),
        (chat_settings, "TRIAGE_MAX_PER_MINUTE", config.per_minute),
        (chat_settings, "TRIAGE_MAX_PER_DAY", config.per_day),
    ]


def run(seed=1, configs=CONFIGS, only=None):
    """Ask everything, and return (settings, story, should be refused, mistake or None) for each request."""
    results, clock = [], Clock()
    CONFIGS_USED.clear()
    with tempfile.TemporaryDirectory() as page:
        (Path(page) / "index.html").write_text("<title>CarePath</title>")
        safe = [
            (account_settings, "TRUST_X_FORWARDED_FOR", True), (chat_settings, "TRUST_X_FORWARDED_FOR", True),
            (chat_settings, "DEFAULT_LLM_MODE", "mock"), (chat_settings, "ALLOWED_LLM_MODES", ""),
            (agent_settings, "AGENTS_DATABASE_URL", ""), (combined_settings, "FRONTEND_DIST", page),
            (combined_settings, "ENVIRONMENT", ""), (address_limits, "time", SimpleNamespace(monotonic=clock)),
        ]
        with replaced(safe), TestClient(create_app(), base_url="http://localhost") as client:
            if client.get("/api/health").json()["data_store"] != "memory":
                raise RuntimeError("This runs on the memory store only. Set DATA_STORE=memory")
            client.app.state.chat_accounts.clock = clock
            sessions = {}
            for mrn in [None, *(child.mrn for child in CHILDREN)]:
                who = {"role": "patient", "mrn": mrn} if mrn else {"role": "admin"}
                client.post("/api/auth/login", json=who).raise_for_status()
                sessions[mrn] = client.cookies["carepath_session"]
                client.cookies.clear()  # So that each request says who it is from
            for config in configs:
                world = World(client, clock, sessions, config, results, random.Random(f"{seed} {config}"))
                with replaced(settings_for(config)):
                    for story in stories(config):
                        if only and story.__name__ not in only:
                            continue
                        for _ in range(3 if story is several_visitors else 1):
                            world.start(story.__name__.replace("_", " "))
                            story(world)
                            world.wait(2 * DAY)
    return results


def likely_range(rate, samples):
    spec = importlib.util.spec_from_file_location("check_metrics", ROOT / "scripts" / "check_metrics.py")
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    return [round(x, 4) for x in checker.likely_range(rate, samples)]


def count(rows):
    wrong = [row[3] for row in rows if row[3]]
    return {"successes": len(rows) - len(wrong), "failures": len(wrong), "mistakes": {kind: wrong.count(kind) for kind in MISTAKES}}


def summary(results, seed):
    """What --save writes. scripts/check_metrics.py reads `measures`."""
    total = count(results)
    rate = total["successes"] / len(results)
    return {
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "seed": seed,
        "rate": round(rate, 4), "likely_range": likely_range(rate, len(results)),
        "measures": [{"id": METRIC, **total}],
        "within_the_limits": count([r for r in results if not r[2]]),
        "over_a_limit": count([r for r in results if r[2]]),
        "settings": {c.name: {**c._asdict(), **count([r for r in results if r[0] == c.name])}
                     for c in CONFIGS if any(r[0] == c.name for r in results)},
        "stories": {story: count([r for r in results if r[1] == story]) for story in sorted({r[1] for r in results})},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    found = summary(run(args.seed), args.seed)
    total = found["measures"][0]
    low, high = found["likely_range"]
    print(f"Handled as the settings say: {total['successes']}/{total['successes'] + total['failures']} "
          f"({found['rate']:.2%}, likely {low:.2%} to {high:.2%})")
    print("  " + ", ".join(f"{kind}: {n}" for kind, n in total["mistakes"].items()))
    for name, row in found["settings"].items():
        print(f"  {name:14} {row['successes']}/{row['successes'] + row['failures']}")
    if args.save:
        args.save.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
