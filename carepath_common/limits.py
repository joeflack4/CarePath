"""Request limits for public routes, which have no sign-in. Counts are kept per process."""
import ipaddress
import time
from collections import deque
from typing import Deque, Dict

from fastapi import HTTPException, Request


class RateLimiter:
    """Sliding-window limits per client per minute, and in total per day. 0 turns a limit off."""

    def __init__(self, busy_message: str = "Too many questions. Please wait a minute and try again.") -> None:
        self._busy_message = busy_message
        self._by_client: Dict[str, Deque[float]] = {}
        self._today: Deque[float] = deque()

    def check(self, client: str, per_minute: int, per_day: int) -> None:
        """Count a request, or answer 429 if it's over a limit."""
        now = time.monotonic()
        while self._today and self._today[0] <= now - 86400:
            self._today.popleft()
        self._by_client = {c: t for c, t in self._by_client.items() if t[-1] > now - 60}

        recent = self._by_client.get(client, deque())
        while recent and recent[0] <= now - 60:
            recent.popleft()

        if per_minute and len(recent) >= per_minute:
            raise HTTPException(429, self._busy_message)
        if per_day and len(self._today) >= per_day:
            raise HTTPException(429, "This demo has reached its daily limit. Please try again tomorrow.")

        if per_minute:
            recent.append(now)
            self._by_client[client] = recent
        if per_day:
            self._today.append(now)


def network(address: str) -> str:
    """The address, or for IPv6 its /64 network: one connection usually has all of it to choose from."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if ip.version == 6:
        return str(ip.ipv4_mapped or ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


def client_address(request: Request, trust_forwarded: bool) -> str:
    """Who a limit counts: where the request comes from, as `network` puts it."""
    if trust_forwarded:
        # The host's proxy appends the real address last. Callers can fake the earlier ones.
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return network(forwarded.split(",")[-1].strip())
    return network(request.client.host) if request.client else "unknown"
