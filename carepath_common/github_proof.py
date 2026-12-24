"""
Who may start a job: only this repository's own workflow on GitHub, which only its owner can start. Experiments and the check of
code matches use it.

Anyone can sign in to the demo as the admin, so that says nothing here. GitHub signs a short-lived token for a workflow run,
which names the repository, the workflow file and the branch. So there is no key to keep, and none to steal.
"""
import asyncio
import logging
import time
from typing import Any, Dict, Optional, Sequence

import httpx
import jwt

logger = logging.getLogger(__name__)

HEADER = "X-Workflow-Token"
ISSUER = "https://token.actions.githubusercontent.com"
KEYS_AGAIN = 60  # Seconds. Made-up tokens must not make the app ask GitHub again and again


class NotAllowed(Exception):
    pass


class GitHubWorkflows:
    def __init__(self, allowed: Sequence[str], audience: str):
        """
        `allowed` are workflow files with their branch, as in "owner/repo/.github/workflows/x.yml@refs/heads/main".
        `audience` is what the token has to be made for, so that one made for something else is no use here.
        """
        self._allowed, self._keys, self._asked = frozenset(allowed), {}, float("-inf")
        self._audience = audience
        self._lock = asyncio.Lock()

    async def _fetch_keys(self) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(f"{ISSUER}/.well-known/jwks")
        response.raise_for_status()
        return response.json()

    async def _key(self, id: Optional[str]):
        async with self._lock:
            if id not in self._keys and time.monotonic() - self._asked > KEYS_AGAIN:
                self._asked = time.monotonic()
                self._keys = {key.key_id: key for key in jwt.PyJWKSet.from_dict(await self._fetch_keys()).keys}
        if id not in self._keys:
            raise NotAllowed("unknown key")
        return self._keys[id]

    async def check(self, token: str) -> Dict[str, str]:
        """What started the job, for its record. Raises NotAllowed unless GitHub signed this for an allowed workflow."""
        if not self._allowed:
            raise NotAllowed("no workflow is allowed")
        try:
            key = await self._key(jwt.get_unverified_header(token).get("kid"))
            claims = jwt.decode(token, key.key, algorithms=["RS256"], audience=self._audience, issuer=ISSUER,
                                options={"require": ["exp", "iat", "iss", "aud"]})
        except (jwt.PyJWTError, httpx.HTTPError, ValueError) as error:
            raise NotAllowed(type(error).__name__) from error
        if claims.get("workflow_ref") not in self._allowed:
            raise NotAllowed("another workflow")
        return {"kind": "workflow", "event": str(claims.get("event_name")),
                "url": f"https://github.com/{claims.get('repository')}/actions/runs/{claims.get('run_id')}"}
