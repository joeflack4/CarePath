"""Run the three versions of the growth chart and lab feed features side by side.

    python3 -m tools.compare_demos start    # Or "make compare-demos"
    python3 -m tools.compare_demos stop     # Or "make compare-demos-stop"
    python3 -m tools.compare_demos clean    # Stop, then delete the copies

Each version's branch is checked out in its own folder under .compare-demos/, with its own Python and Node packages.
Needs Python 3.11 or newer, Node 22 or newer, git and make. Uses only the Python standard library.
"""
import argparse
import hashlib
import html
import http.server
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / ".compare-demos"
LOGS = WORK / "logs"
RUNNING = WORK / "running.json"
VERSIONS = json.loads((Path(__file__).parent / "versions.json").read_text())
INDEX_PORT = 8100
PULLS = "https://github.com/joeflack4/CarePath/pulls?q=is%3Apr+head%3A"
START_TIMEOUT = 180


class Failed(Exception):
    """A step that didn't work, with a message for the person running this."""


def run(command, cwd, log):
    """Run a command, adding its output to the log."""
    with open(log, "a") as output:
        output.write(f"\n$ {' '.join(map(str, command))}\n")
        output.flush()
        if subprocess.run(command, cwd=cwd, env=environment(cwd), stdout=output, stderr=output).returncode:
            raise Failed(f"'{' '.join(map(str, command))}' failed. See {log}")


def environment(folder):
    """The version's own Python first, and none of this shell's CarePath settings."""
    env = {name: os.environ[name] for name in ("HOME", "LANG", "PATH", "SHELL", "TMPDIR", "USER") if name in os.environ}
    env["PATH"] = f"{folder / '.venv' / 'bin'}{os.pathsep}{env['PATH']}"
    return env


def port_in_use(port):
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


def started_at(pid):
    """When a process started, or an empty string if it's gone. Tells our process from a later one with the same id."""
    return subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()


def launch(command, cwd, log):
    with open(log, "a") as output:
        process = subprocess.Popen(
            command, cwd=cwd, env=environment(cwd), stdin=subprocess.DEVNULL, stdout=output, stderr=output,
            start_new_session=True,  # Its own group, so stopping it stops its children too
        )
    return process


def check_out(version, ref):
    """Put the version's latest code in its folder."""
    folder = WORK / version["id"]
    if ref is None:
        fetch = subprocess.run(["git", "fetch", "--quiet", "origin", version["branch"]], cwd=ROOT, capture_output=True, text=True)
        if fetch.returncode:
            raise Failed(f"Can't get branch {version['branch']}: {fetch.stderr.strip()}")
        ref = "FETCH_HEAD"
    commit = subprocess.run(["git", "rev-parse", "--verify", f"{ref}^{{commit}}"], cwd=ROOT, capture_output=True, text=True)
    if commit.returncode:
        raise Failed(f"No such commit: {ref}")
    if (folder / ".git").exists():
        command = ["git", "checkout", "--quiet", "--detach", commit.stdout.strip()]
        result = subprocess.run(command, cwd=folder, capture_output=True, text=True)
    else:
        subprocess.run(["git", "worktree", "prune"], cwd=ROOT, check=True)
        command = ["git", "worktree", "add", "--quiet", "--detach", str(folder), commit.stdout.strip()]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        raise Failed(f"Can't check out the code in {folder}: {result.stderr.strip()}")
    return folder


def python_command():
    for name in ("python3.11", "python3.12", "python3.13", "python3"):
        path = shutil.which(name)
        if path and not subprocess.run([path, "-c", "import sys, venv; sys.exit(sys.version_info < (3, 11))"], stderr=subprocess.DEVNULL).returncode:
            return path
    raise Failed("Python 3.11 or newer is needed")


def install(folder, log):
    """Install packages, unless nothing about them changed since last time."""
    files = subprocess.run(["git", "ls-files", "*requirements*.txt", "*package-lock.json", "Makefile"], cwd=folder, capture_output=True, text=True, check=True)
    digest = hashlib.sha256(b"".join((folder / name).read_bytes() for name in sorted(files.stdout.split()))).hexdigest()
    done = folder / ".venv" / "installed"
    if not done.exists() or done.read_text() != digest:
        if not (folder / ".venv" / "bin" / "python").exists():
            run([python_command(), "-m", "venv", ".venv"], folder, log)
        run([folder / ".venv" / "bin" / "python", "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", "requirements-dev.txt"], folder, log)
        run(["npm", "ci", "--no-audit", "--no-fund"], folder / "frontend_chat", log)
    # Not skipped: a version may build its own code here, not just install packages
    if any(line.startswith("install-features:") for line in (folder / "Makefile").read_text().splitlines()):
        run(["make", "install-features"], folder, log)
    done.write_text(digest)


def serve(version, folder):
    port = version["port"]
    log = LOGS / f"{version['id']}.log"
    log.write_text("")
    return launch(
        ["make", "run-combined", f"PORT={port}", f"MLLP_PORT={port + 1}", f"APP_URL=http://localhost:{port}",
         "DATA_STORE=memory", "DEFAULT_LLM_MODE=mock"],
        folder, log,
    )


def healthy(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


def wait_until_up(version, process):
    deadline = time.time() + START_TIMEOUT
    while not healthy(version["port"]):
        if process.poll() is not None or time.time() > deadline:
            raise Failed(f"It didn't start. See {LOGS / (version['id'] + '.log')}")
        time.sleep(0.5)


def record(processes):
    RUNNING.write_text(json.dumps([{"pid": pid, "started": started_at(pid)} for pid in processes]))


def start(refs, open_browser):
    stop(quiet=True)
    busy = [port for port in [INDEX_PORT] + [v["port"] + n for v in VERSIONS for n in (0, 1)] if port_in_use(port)]
    if busy:
        raise Failed(f"Something else is using port {', '.join(map(str, busy))}. Stop it and try again.")
    LOGS.mkdir(parents=True, exist_ok=True)

    print("Getting the three versions ready. The first time takes a few minutes.", flush=True)
    # Git can't add worktrees in parallel reliably, but the slow part, installing, can overlap
    folders, problems = {}, {}
    for version in VERSIONS:
        (LOGS / f"{version['id']}-setup.log").write_text("")
        try:
            folders[version["id"]] = check_out(version, refs.get(version["id"]))
        except Failed as error:
            problems[version["id"]] = str(error)

    def set_up(version):
        try:
            install(folders[version["id"]], LOGS / f"{version['id']}-setup.log")
        except Failed as error:
            problems[version["id"]] = str(error)

    with ThreadPoolExecutor() as pool:
        list(pool.map(set_up, [v for v in VERSIONS if v["id"] in folders]))

    processes = {v["id"]: serve(v, folders[v["id"]]) for v in VERSIONS if v["id"] not in problems}
    index = launch([sys.executable, "-m", "tools.compare_demos", "index"], ROOT, LOGS / "index.log")
    record([index.pid] + [process.pid for process in processes.values()])

    for version in VERSIONS:
        name = f"{version['id'].upper()}  {version['name']:<20}"
        try:
            if version["id"] in problems:
                raise Failed(problems[version["id"]])
            wait_until_up(version, processes[version["id"]])
            print(f"  {name} http://localhost:{version['port']}")
        except Failed as error:
            problems[version["id"]] = str(error)
            print(f"  {name} NOT RUNNING. {error}")
    print(f"\nCompare them at http://localhost:{INDEX_PORT}\nStop them with: make compare-demos-stop")
    if open_browser:
        webbrowser.open(f"http://localhost:{INDEX_PORT}")
    return 1 if problems else 0


def stop(quiet=False):
    running = json.loads(RUNNING.read_text()) if RUNNING.exists() else []
    ours = [p["pid"] for p in running if p["started"] and started_at(p["pid"]) == p["started"]]
    for sign in (signal.SIGTERM, signal.SIGKILL):
        for pid in ours:
            try:
                os.killpg(pid, sign)
            except (ProcessLookupError, PermissionError):  # Already gone
                pass
        deadline = time.time() + 10
        while any(map(started_at, ours)) and time.time() < deadline:
            time.sleep(0.2)
    RUNNING.unlink(missing_ok=True)
    if not quiet:
        print("Stopped." if ours else "Nothing was running.")
    return 0


def clean():
    stop()
    for version in VERSIONS:
        folder = WORK / version["id"]
        if folder.exists():
            subprocess.run(["git", "worktree", "remove", "--force", str(folder)], cwd=ROOT, check=True)
    shutil.rmtree(WORK, ignore_errors=True)
    print("Deleted the copies.")
    return 0


def index_page():
    cards = []
    for version in VERSIONS:
        address = f"http://localhost:{version['port']}"
        up = healthy(version["port"])
        links = "".join(
            f'<li><a href="{html.escape(address + link["path"])}" target="_blank">{html.escape(link["label"])}</a></li>'
            for link in version["links"]
        )
        cards.append(f"""
      <article>
        <h2><span>{version['id'].upper()}</span> {html.escape(version['name'])}</h2>
        <p>{html.escape(version['summary'])}</p>
        <p class="{'up' if up else 'down'}">{'Running' if up else 'Not running'} on port {version['port']}</p>
        <a class="open" href="{address}" target="_blank">Open version {version['id'].upper()}</a>
        <ul>{links}<li><a href="{html.escape(PULLS + version['branch'])}" target="_blank">Pull request and videos</a></li></ul>
      </article>""")
    return PAGE.replace("CARDS", "".join(cards))


PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Compare the CarePath versions</title>
<style>
  body { font: 16px/1.5 system-ui, sans-serif; margin: 0; background: #f9fafb; color: #111827; }
  main { max-width: 68rem; margin: 0 auto; padding: 2rem 1.5rem; }
  h1 { font-size: 1.5rem; margin: 0; }
  section { display: grid; grid-template-columns: repeat(auto-fit, minmax(17rem, 1fr)); gap: 1rem; margin-top: 1.5rem; }
  article { background: #fff; border: 1px solid #e5e7eb; border-radius: .5rem; padding: 1.25rem; }
  h2 { font-size: 1.125rem; margin: 0; }
  h2 span { color: #2563eb; }
  .up { color: #166534; } .down { color: #b91c1c; }
  .open { display: block; text-align: center; background: #2563eb; color: #fff; padding: .6rem; border-radius: .375rem; text-decoration: none; }
  a { color: #1d4ed8; } a:focus-visible { outline: 3px solid #93c5fd; outline-offset: 2px; }
  ul { padding-left: 1.25rem; }
</style>
<main>
  <h1>Growth chart and lab feed: three versions</h1>
  <p>Each version has both features and runs its own copy of CarePath. All patients are synthetic.
     Stop everything with <code>make compare-demos-stop</code>.</p>
  <section>CARDS
  </section>
</main>
</html>
"""


class Index(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = index_page().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(prog="compare_demos", description="Run the three versions side by side.")
    parser.add_argument("action", choices=["start", "stop", "clean", "index"])
    parser.add_argument("--no-browser", action="store_true", help="don't open the page that links to each version")
    parser.add_argument("--ref", action="append", default=[], metavar="ID=COMMIT",
                        help="run a local branch or commit instead of the pull request, such as a=main")
    options = parser.parse_args()
    if options.action == "index":
        http.server.ThreadingHTTPServer(("127.0.0.1", INDEX_PORT), Index).serve_forever()
    try:
        if options.action == "start":
            return start(dict(ref.split("=", 1) for ref in options.ref), not options.no_browser)
        return stop() if options.action == "stop" else clean()
    except Failed as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
