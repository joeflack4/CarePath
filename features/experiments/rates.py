"""Rates with their counts and range."""
import statistics
from collections import Counter
from math import sqrt
from typing import Any, Dict, List, Optional, Tuple

Z = 1.96  # For a range that holds the true rate 95 times in 100
MOST_FAILED = 0.05  # Of a run's sessions. With more, the ones that did answer may not be typical


def likely_range(successes: int, total: int) -> Optional[Tuple[float, float]]:
    """
    Where the true rate probably lies (the Wilson score interval).

    It stays sensible for small sets and for 0% and 100%: 30 of 30 is "89% to 100%", not "100% to 100%".
    """
    if not total:
        return None
    rate, square = successes / total, Z * Z
    middle = (rate + square / (2 * total)) / (1 + square / total)
    half = Z * sqrt(rate * (1 - rate) / total + square / (4 * total * total)) / (1 + square / total)
    low = 0.0 if successes == 0 else round(middle - half, 4)
    return low, 1.0 if successes == total else round(middle + half, 4)


def against(target: float, measure: Dict[str, Any]) -> Optional[str]:
    """
    A noisy rate beside its target. "reached": the rate is at least the target. "missed": even the top of its range is below it.
    "unclear": the rate is below, but chance could explain that.
    """
    if measure["rate"] is None:
        return None
    return "reached" if measure["rate"] >= target else "missed" if measure["high"] < target else "unclear"


def _measure(about: Dict[str, Any], sessions: List[Dict[str, Any]]) -> Dict[str, Any]:
    found = [s["results"][about["id"]]["success"] for s in sessions if about["id"] in s["results"]]
    successes, failures = found.count(True), found.count(False)
    limits = likely_range(successes, successes + failures)
    return {
        **about, "successes": successes, "failures": failures, "not_judged": found.count(None),
        "rate": round(successes / (successes + failures), 4) if limits else None,
        "low": limits[0] if limits else None, "high": limits[1] if limits else None,
    }


def totals(measures: List[Dict[str, Any]], sessions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Everything a run says about its sessions. Only judged ones count for a rate."""
    done = [s for s in sessions if s["state"] == "done"]
    return {
        "measures": [_measure({k: m[k] for k in ("id", "title", "success", "judged_by")}, done) for m in measures],
        "sessions_done": len(done),
        "sessions_failed": sum(s["state"] == "failed" for s in sessions),
        "cost_usd": round(sum(s["cost_usd"] for s in sessions), 6),
        "cost_estimated": any(s["cost_estimated"] for s in sessions),
        "providers": dict(Counter(s["provider"] or "not recorded" for s in done)),
        "median_seconds": round(statistics.median(s["seconds"] for s in done), 2) if done else None,
    }
