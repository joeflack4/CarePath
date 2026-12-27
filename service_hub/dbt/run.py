"""
Runs dbt on the hub's database: `python run.py build`. The connection comes from HUB_DATABASE_URL (or a file of that
name in SECRETS_DIR), turned into the variables that profiles.yml reads. It is never printed.

With --findings-ok, tests that fail on the data are not a failure: only a dbt error is (compilation, connection, SQL).
"""
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

PROJECT = Path(__file__).resolve().parent
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def database_url(environment) -> str:
    if url := environment.get("HUB_DATABASE_URL"):
        return url
    folder = environment.get("SECRETS_DIR")
    file = Path(folder, "HUB_DATABASE_URL") if folder else None
    if file and file.is_file():
        return file.read_text(encoding="utf-8").strip()
    sys.exit("HUB_DATABASE_URL is not set")


def connection(url: str) -> dict:
    """The HUB_DBT_* variables for a postgresql:// address. Other computers get TLS unless the address says otherwise."""
    parts = urlsplit(url)
    query = {key: values[-1] for key, values in parse_qs(parts.query).items()}
    host = parts.hostname or query.get("host") or "localhost"
    return {
        "HUB_DBT_HOST": host,
        "HUB_DBT_PORT": str(parts.port or query.get("port") or 5432),
        "HUB_DBT_USER": unquote(parts.username or query.get("user") or "postgres"),
        "HUB_DBT_PASSWORD": unquote(parts.password or query.get("password") or ""),
        "HUB_DBT_DATABASE": unquote(parts.path.lstrip("/") or query.get("dbname") or "postgres"),
        "HUB_DBT_SSLMODE": query.get("sslmode") or ("disable" if host in LOCAL_HOSTS else "require"),
        "HUB_DBT_SSLROOTCERT": query.get("sslrootcert", ""),  # A server with an authority of its own (RDS)
    }


def only_findings(results: Path) -> bool:
    """Whether dbt ran, and all that went wrong is that tests failed on the data."""
    try:
        statuses = {one["status"] for one in json.loads(results.read_text(encoding="utf-8"))["results"]}
    except (OSError, ValueError, KeyError):
        return False
    return "fail" in statuses and not statuses & {"error", "runtime error"}


def main(arguments) -> None:
    findings_ok = "--findings-ok" in arguments
    arguments = [one for one in arguments if one != "--findings-ok"]
    environment = {**os.environ, **connection(database_url(os.environ))}
    environment.setdefault("DBT_TARGET_PATH", str(PROJECT / "target"))  # Where the hub's steps look, unless told otherwise
    environment.setdefault("DBT_LOG_PATH", str(Path(environment["DBT_TARGET_PATH"]).parent / "logs"))
    dbt = os.environ.get("HUB_DBT_EXECUTABLE") or str(Path(sys.executable).with_name("dbt"))
    results = Path(environment["DBT_TARGET_PATH"], "run_results.json")
    results.unlink(missing_ok=True)  # Never those of an earlier run
    code = subprocess.run([dbt, *arguments, "--project-dir", str(PROJECT), "--profiles-dir", str(PROJECT)], env=environment).returncode
    sys.exit(0 if code == 1 and findings_ok and only_findings(results) else code)


if __name__ == "__main__":
    main(sys.argv[1:])
