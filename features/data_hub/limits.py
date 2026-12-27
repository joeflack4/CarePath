"""Each visitor's share of the day's files. The limits per minute and for everyone together are carepath_common's."""
import time
from collections import deque
from typing import Deque, Dict

from fastapi import HTTPException

from carepath_common.limits import RateLimiter

SHARE_USED_UP = "You have sent your share of files to the data hub for today. Please try again tomorrow."


class FileLimits:
    def __init__(self) -> None:
        self._everyone = RateLimiter("Too many files. Please wait a minute and try again.")
        self._by_visitor: Dict[str, Deque[float]] = {}

    def check(self, address: str, per_minute: int, per_day: int, per_visitor: int) -> None:
        """Count a file, or answer 429. A file that is refused counts for nobody. 0 turns a limit off."""
        now = time.monotonic()
        self._by_visitor = {a: t for a, t in self._by_visitor.items() if t[-1] > now - 86400}
        sent = self._by_visitor.get(address, deque())
        while sent and sent[0] <= now - 86400:
            sent.popleft()
        if per_visitor and len(sent) >= per_visitor:
            raise HTTPException(429, SHARE_USED_UP)
        self._everyone.check(address, per_minute, per_day)
        if per_visitor:
            sent.append(now)
            self._by_visitor[address] = sent
