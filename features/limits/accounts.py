"""Each account's record of questions asked, kept where the agents keep theirs, so that a block survives a restart."""
import asyncio
import hashlib
import hmac
import ipaddress
import logging
import secrets
import time
from typing import Any, Callable, Dict, List, NamedTuple, Optional
from weakref import WeakValueDictionary

from carepath_common.access import User
from features.limits import policy
from service_db_api.db.base import DataStore, DuplicateRecordError

logger = logging.getLogger(__name__)

LIMITS, SALTS = "chat_limits", "chat_limit_salts"
TRIES = 8  # Another copy of the app may change the same record in between


def now() -> float:
    """Tests and evals replace this one to move the time."""
    return time.time()


class Answer(NamedTuple):
    allowed: bool
    usage: Optional[Dict[str, Any]]  # None: there is no limit, or it can't be checked right now


FREE = Answer(True, None)


def network(address: str) -> str:
    """The address, or for IPv6 its /64 network: one connection usually has all of it to choose from."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if ip.version == 6:
        return str(ip.ipv4_mapped or ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


class Accounts:
    def __init__(self, store: DataStore, rules: Callable[[], policy.Rules], keep: int = 5000, timeout: float = 8,
                 clock: Optional[Callable[[], float]] = None):
        self.clock = clock or (lambda: now())  # Looked up at each call
        self._store, self._rules, self._keep, self._timeout = store, rules, keep, timeout
        self._salt: Optional[bytes] = None
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    async def _hash(self, text: str) -> str:
        """Without the salt, which stays in the store, an address could be found by trying them all."""
        if self._salt is None:
            saved = await self._store.find_one(SALTS, {"key": "address"})
            if not saved:
                try:
                    await self._store.insert(SALTS, {"key": "address", "salt": secrets.token_hex(32)})
                except DuplicateRecordError:  # Two at once
                    pass
                saved = await self._store.find_one(SALTS, {"key": "address"})
            self._salt = bytes.fromhex(saved["salt"])
        return hmac.new(self._salt, text.encode(), hashlib.sha256).hexdigest()

    async def _key(self, user: User, address: str) -> str:
        return await self._hash(f"{user.role}:{user.mrn or ''}|{network(address)}")

    async def ask(self, user: User, address: str) -> Answer:
        """Count a question. If the store doesn't answer, it's allowed: the limits per minute and per day still apply."""
        if not self._rules().limit:
            return FREE
        # One at a time for each account, so only the store can be slow, not the wait for others
        name = f"{user.role}:{user.mrn}|{network(address)}"
        lock = self._locks.setdefault(name, asyncio.Lock())
        async with lock:
            return await self._or_free(self._ask(user, address))

    async def usage(self, user: User, address: str) -> Optional[Dict[str, Any]]:
        """Where an account stands, without counting anything."""
        return (await self._or_free(self._look(user, address))).usage if self._rules().limit else None

    async def _or_free(self, work) -> Answer:
        try:
            return await asyncio.wait_for(work, self._timeout)
        except Exception as error:  # Only its type: a message might quote an address
            logger.error("The limit for each account can't be checked: %s", type(error).__name__)
            return FREE

    async def _look(self, user: User, address: str) -> Answer:
        saved = await self._store.find_one(LIMITS, {"key": await self._key(user, address)})
        return Answer(True, policy.describe(saved or policy.EMPTY, self._rules(), self.clock()))

    async def _ask(self, user: User, address: str) -> Answer:
        key = await self._key(user, address)
        for _ in range(TRIES):
            saved, rules, at = await self._store.find_one(LIMITS, {"key": key}), self._rules(), self.clock()
            before = saved or policy.EMPTY
            record, allowed = policy.ask(before, rules, at)
            answer = Answer(allowed, policy.describe(record, rules, at))
            if not allowed and policy.state(before, at) != "ok":
                return answer  # Blocked already, so nothing changes
            changes = {field: record[field] for field in policy.EMPTY}
            changes.update(stopped=not allowed, updated_at=at, limit=rules.limit)
            if saved:
                if await self._store.update_one(
                        LIMITS, {"key": key, "version": saved["version"]}, {**changes, "version": saved["version"] + 1}):
                    return answer
                continue
            about = {"key": key, "version": 1, "role": user.role, "mrn": user.mrn,
                     "visitor": (await self._hash(network(address)))[:6]}
            try:
                await self._store.insert(LIMITS, {**about, **changes})
            except DuplicateRecordError:
                continue
            await self._drop_old(at)
            return answer
        raise RuntimeError("The record kept changing")

    async def _drop_old(self, at: float) -> None:
        for old in await self._store.find(LIMITS, sort_desc="updated_at", skip=self._keep):
            if policy.state(old, at) == "ok":
                await self._store.delete_one(LIMITS, {"key": old["key"], "version": old["version"]})

    async def stopped(self) -> List[Dict[str, Any]]:
        """The blocked and paused accounts: paused first, then the newest."""
        at = self.clock()
        found = [r for r in await self._store.find(LIMITS, {"stopped": True}) if policy.state(r, at) != "ok"]
        return sorted(found, key=lambda r: (not r["paused"], -r["since"]))

    async def unblock(self, key: str) -> bool:
        """Forget the questions and offenses of a blocked or paused account. False if there is none."""
        saved = await self._store.find_one(LIMITS, {"key": key})
        if not saved or policy.state(saved, self.clock()) == "ok":
            return False
        return bool(await self._store.delete_one(LIMITS, {"key": key, "version": saved["version"]}))
