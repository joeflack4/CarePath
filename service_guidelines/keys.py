"""Personal keys for /mcp. A key names its visitor and when it ends, and is signed, so nothing about keys is stored."""
import base64
import hashlib
import hmac
import json
import time
from typing import Optional, Tuple

PREFIX = "cpg_"
LABEL = b"carepath-guidelines-mcp-key"  # So that the app key itself signs nothing


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _signature(payload: str, app_key: str) -> str:
    key = hmac.new(app_key.encode(), LABEL, hashlib.sha256).digest()
    return _b64(hmac.new(key, payload.encode(), hashlib.sha256).digest())


def make(visitor: str, days: int, app_key: str, now: Optional[float] = None) -> Tuple[str, int]:
    """(the key, when it ends as a Unix time)."""
    expires = int((time.time() if now is None else now) + days * 86400)
    payload = _b64(json.dumps({"v": visitor, "e": expires}, separators=(",", ":")).encode())
    return f"{PREFIX}{payload}.{_signature(payload, app_key)}", expires


def visitor_of(key: str, app_key: str, now: Optional[float] = None) -> Optional[str]:
    """The key's visitor, or None for a key that is wrong or has ended."""
    if not key.startswith(PREFIX) or len(key) > 600 or not key.isascii():
        return None
    payload, _, signature = key[len(PREFIX):].partition(".")
    if not hmac.compare_digest(signature.encode(), _signature(payload, app_key).encode()):
        return None
    said = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))  # Ours, as the signature shows
    return said["v"] if said["e"] > (time.time() if now is None else now) else None
