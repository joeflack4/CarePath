"""Storage for sessions, sign-in codes and tokens, so that visitors can't fill the memory."""
import time


class ExpiringDict:
    """Items disappear after a fixed time. When it's full, the oldest is dropped."""

    def __init__(self, seconds: float, max_items: int) -> None:
        self._seconds = seconds
        self._max_items = max_items
        self._items: dict = {}  # Oldest first: key -> (expiry time, value)

    def __len__(self) -> int:
        self._drop_expired()
        return len(self._items)

    def __setitem__(self, key: str, value) -> None:
        self._items.pop(key, None)
        self._drop_expired()
        while len(self._items) >= self._max_items:
            del self._items[next(iter(self._items))]
        self._items[key] = (time.monotonic() + self._seconds, value)

    def get(self, key):
        self._drop_expired()
        return self._items.get(key, (None, None))[1]

    def pop(self, key):
        self._drop_expired()
        return self._items.pop(key, (None, None))[1]

    def _drop_expired(self) -> None:
        now = time.monotonic()
        while self._items:
            oldest = next(iter(self._items))
            if self._items[oldest][0] > now:
                break
            del self._items[oldest]
