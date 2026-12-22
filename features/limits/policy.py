"""
What a question does to an account's record: count it, or block for longer each time. See docs/design-rate-limits.md.

Only values in and values out: nothing here reads a clock, a setting or a store. Times are seconds since 1970.
"""
import math
from datetime import datetime, timezone
from typing import Any, Dict, NamedTuple, Optional, Tuple

HOUR = 3600
EMPTY: Dict[str, Any] = {
    "used": 0, "hour_ends": None,  # The hour starts with the first question
    "step": 0,  # The last offense: 1 for a first one, up to one more than there are blocks, which pauses the account
    "since": None, "blocked_until": None, "block_seconds": 0, "paused": False,
}


class Rules(NamedTuple):
    limit: int  # Questions in an hour
    warn_at: int
    blocks: Tuple[float, ...]  # Seconds. After the last one the account is paused


def current(record: Dict[str, Any], now: float) -> Dict[str, Any]:
    """The record with everything that is over by now taken away."""
    record = dict(record)
    if record["paused"]:
        return record
    if record["hour_ends"] is not None and now >= record["hour_ends"]:
        record.update(used=0, hour_ends=None)
    # Another offense counts as a repeat for as long as the last block was
    if record["blocked_until"] is not None and now >= record["blocked_until"] + record["block_seconds"]:
        record.update(step=0, since=None, blocked_until=None, block_seconds=0)
    return record


def state(record: Dict[str, Any], now: float) -> str:
    if record["paused"]:
        return "paused"
    return "blocked" if record["blocked_until"] is not None and now < record["blocked_until"] else "ok"


def ask(record: Dict[str, Any], rules: Rules, now: float) -> Tuple[Dict[str, Any], bool]:
    """The record after one more question, and whether the question may be answered."""
    record = current(record, now)
    if state(record, now) != "ok":
        return record, False  # Not another offense, so an impatient click doesn't make the block longer
    if record["used"] < rules.limit:
        record["used"] += 1
        record["hour_ends"] = record["hour_ends"] or now + HOUR
        return record, True
    record.update(used=0, hour_ends=None, step=record["step"] + 1, since=now)
    if record["step"] > len(rules.blocks):
        record.update(paused=True, blocked_until=None, block_seconds=0)
    else:
        seconds = rules.blocks[record["step"] - 1]
        record.update(blocked_until=now + seconds, block_seconds=seconds)
    return record, False


def written(moment: Optional[float]) -> Optional[str]:
    if moment is None:
        return None
    # Rounded up, so that it's really over at the time shown
    return datetime.fromtimestamp(math.ceil(moment), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def describe(record: Dict[str, Any], rules: Rules, now: float) -> Dict[str, Any]:
    """What the page shows about the limit."""
    record = current(record, now)
    is_now = state(record, now)
    used = min(record["used"], rules.limit) if is_now == "ok" else rules.limit
    refreshes = {"ok": record["hour_ends"], "blocked": record["blocked_until"], "paused": None}[is_now]
    left = None if refreshes is None else math.ceil(refreshes - now)
    return {
        "limit": rules.limit, "used": used, "left": rules.limit - used, "warn_at": rules.warn_at,
        "resets_at": written(refreshes), "resets_in": left, "state": is_now,
        "blocked_until": written(refreshes) if is_now == "blocked" else None,
        "blocked_for": left if is_now == "blocked" else None,
        "offense": record["step"],
    }
