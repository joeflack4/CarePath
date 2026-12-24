"""How to connect to Postgres. Used by the data store and by search by meaning, which run in different images."""
import ssl
from typing import Any, Dict
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

LOCAL_HOSTS = (None, "localhost", "127.0.0.1", "::1")


def connect_options(url: str) -> Dict[str, Any]:
    """The arguments for asyncpg. Connections to other computers use TLS and check the certificate."""
    parts = urlsplit(url)
    query = parse_qsl(parts.query)
    # asyncpg would send channel_binding, which Neon's connection strings have, to the server as a setting
    kept = [(key, value) for key, value in query if key != "channel_binding"]
    options: Dict[str, Any] = {"dsn": urlunsplit(parts._replace(query=urlencode(kept)))}
    if parts.hostname not in LOCAL_HOSTS and dict(query).get("sslmode") != "disable":
        options["ssl"] = ssl.create_default_context()
    return options
