"""
Starts Airflow for the data hub: `start.py <part>`, where the part is api-server, scheduler, dag-processor or
triggerer, `init` (Airflow's tables, once), or `all` (everything in one container, as on Cloud Run).

Settings and secrets are Airflow's own AIRFLOW__... variables. A secret may instead come as HUB_AIRFLOW_DATABASE_URL,
HUB_AIRFLOW_FERNET_KEY, HUB_AIRFLOW_JWT_SECRET or HUB_AIRFLOW_PASSWORD (of the user "admin"), in the environment or in
a file of that name in SECRETS_DIR. The steps and dbt read HUB_DATABASE_URL the same way. Nothing here prints them.
"""
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

PARTS = ("api-server", "scheduler", "dag-processor", "triggerer")
USER = "admin"


def secret(environment: dict, name: str) -> str:
    """The value of `name`, from the environment or its file, or ""."""
    if value := environment.get(name):
        return value
    folder = environment.get("SECRETS_DIR")
    file = Path(folder, name) if folder else None
    return file.read_text(encoding="utf-8").strip() if file and file.is_file() else ""


def settings(environment: dict, part: str) -> dict:
    """The environment that Airflow gets."""
    made = dict(environment)
    port = made.setdefault("HUB_AIRFLOW_PORT", "8080")
    if database := secret(environment, "HUB_AIRFLOW_DATABASE_URL"):
        scheme, _, rest = database.partition("://")
        made["AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"] = (
            f"postgresql+psycopg2://{rest}" if scheme in ("postgres", "postgresql") else database)
    if not made.get("AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"):
        sys.exit("Not set: HUB_AIRFLOW_DATABASE_URL")
    if key := secret(environment, "HUB_AIRFLOW_FERNET_KEY"):
        made["AIRFLOW__CORE__FERNET_KEY"] = key
    jwt = secret(environment, "HUB_AIRFLOW_JWT_SECRET") or made.get("AIRFLOW__API_AUTH__JWT_SECRET")
    if not jwt:
        if part != "all":  # The parts have to agree on it
            sys.exit("Not set: HUB_AIRFLOW_JWT_SECRET")
        jwt = secrets.token_urlsafe(48)
    made["AIRFLOW__API_AUTH__JWT_SECRET"] = jwt
    made.setdefault("AIRFLOW__API__SECRET_KEY", jwt)  # For the logs that one part asks of another
    made.setdefault("AIRFLOW__CORE__EXECUTION_API_SERVER_URL", f"http://127.0.0.1:{port}/execution/")
    return made


def write_password(environment: dict) -> None:
    """The file that Airflow's simple sign-in reads. Without it Airflow would make a password up and print it."""
    if environment.get("AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_ALL_ADMINS", "").lower() == "true":
        return  # No sign-in: only for a deployment that nothing else can reach
    password = secret(environment, "HUB_AIRFLOW_PASSWORD")
    if not password:
        sys.exit("Not set: HUB_AIRFLOW_PASSWORD")
    path = Path(environment["AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_PASSWORDS_FILE"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        json.dump({USER: password}, file)


def migrate(environment: dict) -> None:
    """Airflow's tables. The database may still be starting."""
    for _ in range(30):
        if subprocess.run(["airflow", "db", "migrate"], env=environment).returncode == 0:
            return
        time.sleep(2)
    sys.exit("Airflow's database could not be set up")


def command(part: str, port: str) -> list:
    return ["airflow", part, *(["--port", port] if part == "api-server" else [])]


def supervise(commands: list, environment: dict) -> int:
    """Run them together. When one ends, for whatever reason, end the others: the container is then started again."""
    running, stopping = [], []

    def stop(*_):
        stopping.append(True)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        for one in commands:
            running.append(subprocess.Popen(one, env=environment, start_new_session=True))
        while not stopping and all(process.poll() is None for process in running):
            time.sleep(1)
    finally:
        failed = [process.args for process in running if process.poll() is not None]
        for process in running:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
        for process in running:
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
    if stopping:
        return 0
    print(f"These ended, so everything stops: {failed}", file=sys.stderr, flush=True)
    return 1


def main(arguments: list) -> None:
    part = arguments[0] if arguments else "all"
    if part not in (*PARTS, "init", "all"):
        os.execvp(part, arguments)  # Anything else is a command of its own, such as `airflow dags list`
    environment = settings(dict(os.environ), part)
    if part in ("api-server", "all"):
        write_password(environment)
    if part in ("init", "all"):
        migrate(environment)
    if part == "all":
        sys.exit(supervise([command(one, environment["HUB_AIRFLOW_PORT"]) for one in PARTS], environment))
    if part in PARTS:
        os.execvpe("airflow", command(part, environment["HUB_AIRFLOW_PORT"]), environment)


if __name__ == "__main__":
    main(sys.argv[1:])
