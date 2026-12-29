import argparse
import contextlib
import ctypes
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Mapping
from typing import Any, NamedTuple

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from . import tls
from .domain import maps
from .providers.flightstatus import DEMO_KEY
from .storage import demo_database

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "artifacts", "verify")
IMAGES = os.path.join(ROOT, "docs", "src", "assets", "screenshots")
FROZEN_NOW = "2026-06-15 12:00:00"
FROZEN_NOW_ISO = "2026-06-15T12:00:00Z"
FAKETIME_LIBRARIES = (
    "/usr/lib/x86_64-linux-gnu/faketime/libfaketime.so.1",
    "/usr/lib/aarch64-linux-gnu/faketime/libfaketime.so.1",
    "/usr/lib/faketime/libfaketime.so.1",
    "/usr/local/lib/faketime/libfaketime.so.1",
)
FAKETIME_INSTALL = "sudo apt-get install libfaketime"
SIGNED_IN_AS = ("jane", "sam")
SIGNED_IN_ENV = "WAYPOINT_VERIFY_AS"
SIGNED_PAGES = ("trip",)
MAPKIT_KEY_FILE = "mapkit-key.p8"
MAPKIT_KEY_ID = "VERIFYKEY1"
MAPKIT_TEAM_ID = "VERIFYTEAM"
DEMO_MARKER = ".waypoint-verify-demo"
FLOWS = os.path.join(ROOT, "frontend", "verify", "flows")


MAX_JOBS = 4
JOBS_ENV = "VERIFY_JOBS"
KEPT_ENV = frozenset({"PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "TMPDIR", "LANG", "LANGUAGE", "TZDIR", "VIRTUAL_ENV", "LD_LIBRARY_PATH",
                      "NODE_PATH", "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "SSL_CERT_DIR", "CI"})
KEPT_ENV_PREFIXES = ("LC_", "PYTHON", "PLAYWRIGHT_", "XDG_", "FONTCONFIG_")
NO_OUTSIDE = "http://127.0.0.1:9"
BUSY = 1.5
PR_SET_PDEATHSIG = 1


NEEDS_POSTGRES = ("verify needs a Postgres to make its demo databases in (each server gets one of its own, named "
                  f"{demo_database.PREFIX}*, dropped when it ends): set DATABASE_URL to a Postgres you can create databases on, "
                  "or start a throwaway one with `make db-up` (tools/throwaway-postgres) and export the DATABASE_URL it prints. "
                  "`make verify` starts and stops one by itself when DATABASE_URL isn't set.")


class Instance(NamedTuple):
    data: str
    url: str
    server: subprocess.Popen[bytes]
    log: str


def admin_url() -> str | None:
    return os.environ.get("DATABASE_URL") or None


def new_database_name() -> str:
    return f"{demo_database.PREFIX}{uuid.uuid4().hex[:10]}"


def clean_env(data: str, base: dict[str, str] | None = None, database: str | None = None) -> dict[str, str]:
    env = {k: v for k, v in (os.environ if base is None else base).items() if k in KEPT_ENV or k.startswith(KEPT_ENV_PREFIXES)}
    env.update(WAYPOINT_DATA=data, PYTHONUNBUFFERED="1", HTTPS_PROXY=NO_OUTSIDE, https_proxy=NO_OUTSIDE, WAYPOINT_AERODATABOX_KEY=DEMO_KEY)
    if database:
        env["DATABASE_URL"] = database
    return env


def signed_in_env(env: dict[str, str], who: str | None) -> dict[str, str]:
    if who is None:
        return env
    if who not in SIGNED_IN_AS:
        raise ValueError(f"signed in as {who!r}: choose one of {', '.join(SIGNED_IN_AS)}")
    return {**env, SIGNED_IN_ENV: who}


def mapkit_env(env: dict[str, str], folder: str, url: str | None) -> dict[str, str]:
    if url is None:
        return env
    key = ec.generate_private_key(ec.SECP256R1())
    path = os.path.join(folder, MAPKIT_KEY_FILE)
    with open(path, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return {**env, maps.KEY_FILE_ENV: path, maps.KEY_ID_ENV: MAPKIT_KEY_ID, maps.TEAM_ID_ENV: MAPKIT_TEAM_ID, maps.PUBLIC_URL_ENV: url}


def flows_need_signed_in(pages: list[str] | None = None, only: list[str] | None = None, folder: str = FLOWS) -> bool:
    return flows_asking("signed_in", pages, only, folder)


def pages_need_signed_in(pages: list[str] | None = None, only: list[str] | None = None) -> bool:
    if only and not pages:
        return False
    return any(page in SIGNED_PAGES for page in (pages or SIGNED_PAGES))


def flows_need_no_key(pages: list[str] | None = None, only: list[str] | None = None, folder: str = FLOWS) -> bool:
    return flows_asking("mapkit", pages, only, folder, "none")


def flows_asking(key: str, pages: list[str] | None, only: list[str] | None, folder: str, value: object = None) -> bool:
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json"))
    except OSError:
        return False
    for name in names:
        try:
            with open(os.path.join(folder, name)) as f:
                flow = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(flow, dict) or flow.get(key) in (None, False) or (value is not None and flow.get(key) != value):
            continue
        if only:
            selected = flow.get("name") in only
        elif pages:
            selected = flow.get("page", "upcoming") in pages
        else:
            selected = True
        if selected:
            return True
    return False


def find_faketime(candidates: tuple[str, ...] = FAKETIME_LIBRARIES) -> str | None:
    return next((c for c in candidates if os.path.isfile(c)), None)


def frozen_env(env: dict[str, str], library: str) -> dict[str, str]:
    return {**env, "LD_PRELOAD": library, "FAKETIME": FROZEN_NOW, "FAKETIME_DONT_FAKE_MONOTONIC": "1", "FAKETIME_FORCE_MONOTONIC_FIX": "0", "TZ": "UTC"}


def missing_faketime_message() -> str:
    return (f"verify: libfaketime isn't installed, and verify needs it to freeze the clock so a screenshot changes only when the UI or its data does. "
            f"Install it with: {FAKETIME_INSTALL} (Debian and Ubuntu; verify runs on Linux, as macOS doesn't support LD_PRELOAD)")


def server_command(port: int) -> list[str]:
    return [sys.executable, os.path.join(ROOT, "run.py"), "--host", "127.0.0.1", "--port", str(port)]


def default_jobs(cpus: int | None = None) -> int:
    return max(1, min(MAX_JOBS, (os.cpu_count() or 1) if cpus is None else cpus))


def resolve_jobs(flag: int | None, env: Mapping[str, str] | None = None, cpus: int | None = None) -> int:
    given = os.environ if env is None else env
    if flag is None and not given.get(JOBS_ENV, "").strip():
        return default_jobs(cpus)
    text = str(flag) if flag is not None else given[JOBS_ENV].strip()
    try:
        jobs = int(text)
    except ValueError:
        jobs = 0
    if jobs < 1:
        raise ValueError(f"{'--jobs' if flag is not None else JOBS_ENV} must be a whole number of 1 or more, not {text!r}")
    return jobs


def node_command(node: str, frontend: str, urls: list[str], pages: list[str], flows: list[str], signed_url: str | None = None, no_key_url: str | None = None) -> list[str]:
    command = [node, os.path.join(frontend, "verify", "verify.mjs")]
    for url in urls:
        command += ["--url", url]
    if signed_url:
        command += ["--signed-url", signed_url]
    if no_key_url:
        command += ["--no-key-url", no_key_url]
    for flow in flows:
        command += ["--flow", flow]
    return [*command, "--out", OUT, "--images", IMAGES, "--now", FROZEN_NOW_ISO, *pages]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_ready(url: str, server: subprocess.Popen, timeout: float = 60) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if server.poll() is not None:
            raise RuntimeError(f"the server exited with code {server.returncode} before it was ready")
        try:
            with tls.urlopen(url, 2, allow_http=True, handlers=(urllib.request.ProxyHandler({}),)):
                return
        except (urllib.error.URLError, OSError):
            time.sleep(0.2)
    raise RuntimeError(f"the server wasn't answering at {url} after {timeout:.0f} seconds")


def log_tail(path: str) -> str:
    try:
        with open(path) as f:
            return f.read()[-2000:]
    except OSError:
        return ""


def stop_instances(instances: list[Instance]) -> None:
    for instance in instances:
        instance.server.terminate()
    for instance in instances:
        try:
            instance.server.wait(10)
        except subprocess.TimeoutExpired:
            instance.server.kill()


def seed_demo(folder: str, library: str, admin: str, database: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "demo"],
                          env=frozen_env(clean_env(folder, database=demo_database.url_for(admin, database)), library), cwd=ROOT,
                          capture_output=True, text=True)


def mark_demo(folder: str, database: str) -> None:
    with open(os.path.join(folder, DEMO_MARKER), "w") as f:
        f.write(database)


def marked_database(folder: str) -> str | None:
    try:
        with open(os.path.join(folder, DEMO_MARKER)) as f:
            return f.read().strip() or None
    except OSError:
        return None


def drop_databases(admin: str, names: list[str]) -> None:
    for name in names:
        try:
            demo_database.drop(admin, name)
        except Exception as e:
            print(f"verify: couldn't drop the demo database {name}: {str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__}", file=sys.stderr)


def start_instances(root: str, jobs: int, library: str, admin: str, databases: list[str], signed_in: str | None = None,
                    with_no_key: bool = False) -> list[Instance]:
    folders = [os.path.join(root, f"instance-{i + 1}") for i in range(jobs + (signed_in is not None) + with_no_key)]
    os.mkdir(folders[0])
    template = new_database_name()
    databases.append(template)
    demo_database.create(admin, template)
    seeded = seed_demo(folders[0], library, admin, template)
    if seeded.returncode:
        raise RuntimeError(f"couldn't fill the demo database:\n{seeded.stdout}{seeded.stderr}")
    names = []
    for _ in folders:
        name = new_database_name()
        databases.append(name)
        demo_database.create(admin, name, template)
        names.append(name)
    demo_database.drop(admin, template)
    databases.remove(template)
    for folder in folders[1:]:
        shutil.copytree(folders[0], folder)
    for folder, name in zip(folders, names, strict=True):
        mark_demo(folder, name)
    started: list[Instance] = []
    try:
        for i, folder in enumerate(folders):
            port = free_port()
            log = os.path.join(folder, "server.log")
            asks_signed = signed_in is not None and i == jobs
            keyless = with_no_key and i == len(folders) - 1
            env = signed_in_env(frozen_env(clean_env(folder, database=demo_database.url_for(admin, names[i])), library), signed_in if asks_signed else None)
            env = mapkit_env(env, folder, None if keyless else f"http://127.0.0.1:{port}")
            with open(log, "w") as out:
                server = subprocess.Popen(server_command(port), env=env, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT)
            started.append(Instance(folder, f"http://127.0.0.1:{port}", server, log))
        for instance in started:
            try:
                wait_ready(instance.url, instance.server)
            except RuntimeError as e:
                raise RuntimeError(f"{e}\n{log_tail(instance.log)}") from e
    except BaseException:
        stop_instances(started)
        raise
    return started


def run(pages: list[str], jobs: int | None = None, flows: list[str] | None = None) -> int:
    frontend = os.path.join(ROOT, "frontend")
    if not os.path.isdir(os.path.join(frontend, "node_modules", "@playwright")):
        print("verify: the web app's packages aren't installed. Run: cd frontend && npm ci", file=sys.stderr)
        return 2
    if not os.path.isfile(os.path.join(ROOT, "waypoint", "static", "app", "index.html")):
        print("verify: the web app isn't built. Run: cd frontend && npm run build (make verify does it)", file=sys.stderr)
        return 2
    node = shutil.which("node")
    if not node:
        print("verify: Node isn't installed (the web app needs it too).", file=sys.stderr)
        return 2
    library = find_faketime()
    if not library:
        print(missing_faketime_message(), file=sys.stderr)
        return 2
    try:
        count = resolve_jobs(jobs)
    except ValueError as e:
        print(f"verify: {e}", file=sys.stderr)
        return 2
    admin = admin_url()
    if not admin:
        print(f"verify: {NEEDS_POSTGRES}", file=sys.stderr)
        return 2
    unreachable = demo_database.unreachable(admin)
    if unreachable:
        print(f"verify: the Postgres at DATABASE_URL isn't answering ({unreachable}). {NEEDS_POSTGRES}", file=sys.stderr)
        return 2
    root = tempfile.mkdtemp(prefix="waypoint-verify-")
    instances: list[Instance] = []
    databases: list[str] = []
    try:
        signed = SIGNED_IN_AS[0] if flows_need_signed_in(pages, flows) or pages_need_signed_in(pages, flows) else None
        with_no_key = flows_need_no_key(pages, flows)
        try:
            instances = start_instances(root, count, library, admin, databases, signed, with_no_key)
        except RuntimeError as e:
            print(f"verify: {e}", file=sys.stderr)
            return 2
        urls = [i.url for i in instances[:count]]
        signed_url = instances[count].url if signed else None
        no_key_url = instances[-1].url if with_no_key else None
        print(f"verify: demo data served at {', '.join(urls)}" + (f" ({count} servers, each with its own copy of the data)" if count > 1 else "")
              + ", each with MapKit on, a throwaway key and a stand-in for Apple's script"
              + (f"; signed in as {signed} at {signed_url} for the pages and flows that ask for it" if signed_url else "")
              + (f"; no MapKit key at {no_key_url} for the flows that ask for mapkit none" if no_key_url else ""))
        code = subprocess.run(node_command(node, frontend, urls, pages, flows or [], signed_url, no_key_url), cwd=frontend, env=clean_env(instances[0].data)).returncode
        for instance in instances:
            if instance.server.poll() is not None:
                print(f"verify: the server at {instance.url} exited with code {instance.server.returncode}\n{log_tail(instance.log)}", file=sys.stderr)
                code = code or 1
        return code
    finally:
        stop_instances(instances)
        drop_databases(admin, databases)
        shutil.rmtree(root, ignore_errors=True)


def die_with_parent(parent: int | None = None, sig: int = signal.SIGTERM) -> None:
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_PDEATHSIG, int(sig))
    if parent is not None and os.getppid() != parent:
        os.kill(os.getpid(), sig)


def need_admin() -> str | None:
    admin = admin_url()
    if not admin:
        print(f"verify: {NEEDS_POSTGRES}", file=sys.stderr)
        return None
    unreachable = demo_database.unreachable(admin)
    if unreachable:
        print(f"verify: the Postgres at DATABASE_URL isn't answering ({unreachable}). {NEEDS_POSTGRES}", file=sys.stderr)
        return None
    return admin


def seed(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="python -m waypoint.verify seed")
    p.add_argument("--data", required=True)
    a = p.parse_args(argv)
    library = find_faketime()
    if not library:
        print(missing_faketime_message(), file=sys.stderr)
        return 2
    admin = need_admin()
    if not admin:
        return 2
    try:
        os.makedirs(a.data)
    except OSError as e:
        print(f"verify: couldn't make {a.data} for the demo data: {e.strerror or e}", file=sys.stderr)
        return 2
    name = new_database_name()
    try:
        demo_database.create(admin, name)
        done = seed_demo(a.data, library, admin, name)
    except Exception as e:
        drop_databases(admin, [name])
        shutil.rmtree(a.data, ignore_errors=True)
        print(f"verify: couldn't make the demo database: {e}", file=sys.stderr)
        return 2
    if done.returncode:
        drop_databases(admin, [name])
        shutil.rmtree(a.data, ignore_errors=True)
        print(f"verify: couldn't fill the demo database:\n{done.stdout}{done.stderr}", file=sys.stderr)
        return 2
    mark_demo(a.data, name)
    return 0


def drop(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="python -m waypoint.verify drop")
    p.add_argument("--data", required=True)
    a = p.parse_args(argv)
    name = marked_database(a.data)
    admin = admin_url()
    if name and admin:
        drop_databases(admin, [name])
    return 0


def serve(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="python -m waypoint.verify serve")
    p.add_argument("--parent", type=int, required=True)
    p.add_argument("--seed", required=True)
    p.add_argument("--data", required=True)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--signed-in", choices=SIGNED_IN_AS)
    p.add_argument("--no-key", action="store_true")
    a = p.parse_args(argv)
    made = [False]
    created: list[str] = []
    child: list[subprocess.Popen[bytes]] = []
    stopped = [0]

    def ended(signum: int, _frame: object) -> None:
        stopped[0] = signum
        for server in child:
            server.terminate()
    signal.signal(signal.SIGTERM, ended)
    die_with_parent(a.parent)
    library = find_faketime()
    if not library:
        print(missing_faketime_message(), file=sys.stderr)
        return 2
    admin = need_admin()
    template = marked_database(a.seed)
    if not admin:
        return 2
    if not template:
        print(f"verify: {a.seed} holds no demo database: run seed first", file=sys.stderr)
        return 2
    name = new_database_name()

    def clean_up() -> None:
        drop_databases(admin, created)
        if made[0]:
            shutil.rmtree(a.data, ignore_errors=True)
    try:
        made[0] = not os.path.lexists(a.data)
        shutil.copytree(a.seed, a.data)
        demo_database.create(admin, name, template)
        created.append(name)
        mark_demo(a.data, name)
    except Exception as e:
        clean_up()
        print(f"verify: couldn't make the demo data for {a.data}: {getattr(e, 'strerror', None) or e}", file=sys.stderr)
        return 2
    log = os.open(os.path.join(a.data, "server.log"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.dup2(log, 1)
    os.dup2(log, 2)
    os.close(log)
    os.chdir(ROOT)
    command = server_command(a.port)
    env = mapkit_env(signed_in_env(frozen_env(clean_env(a.data, database=demo_database.url_for(admin, name)), library), a.signed_in), a.data,
                     None if a.no_key else f"http://127.0.0.1:{a.port}")
    server = subprocess.Popen(command, env=env, preexec_fn=die_with_parent)
    child.append(server)
    if stopped[0]:
        server.terminate()
    code = server.wait()
    clean_up()
    return 128 + stopped[0] if stopped[0] else code


def cpu_count() -> int:
    return os.process_cpu_count() or 1


def busy_now() -> float:
    return os.getloadavg()[0] / cpu_count()


def is_verify(argv: list[str]) -> bool:
    names = [os.path.basename(a) for a in argv]
    return "verify.mjs" in names or ("run.py" in names and "verify" in argv)


def verify_running(proc: str = "/proc") -> str | None:
    try:
        pids = sorted(int(n) for n in os.listdir(proc) if n.isdigit())
    except OSError:
        return None
    for pid in pids:
        try:
            with open(f"{proc}/{pid}/cmdline", "rb") as f:
                argv = f.read().decode(errors="replace").split("\0")
        except OSError:
            continue
        if pid != os.getpid() and is_verify(argv):
            return f"pid {pid}: {' '.join(argv).strip()[:120]}"
    return None


def database_status() -> dict[str, Any]:
    admin = admin_url()
    if not admin:
        return {"set": False, "reachable": False, "detail": "DATABASE_URL isn't set"}
    unreachable = demo_database.unreachable(admin)
    return {"set": True, "reachable": unreachable is None, "detail": unreachable or "answers"}


def status() -> dict[str, Any]:
    ratio = busy_now()
    return {"database": database_status(), "libfaketime": find_faketime(), "libfaketime_install": FAKETIME_INSTALL, "frozen_now": FROZEN_NOW, "frozen_now_iso": FROZEN_NOW_ISO,
            "cpus": cpu_count(), "busy_per_cpu": round(ratio, 2), "busy_limit": BUSY, "busy": ratio > BUSY, "verify_running": verify_running()}


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        sys.exit(serve(sys.argv[2:]))
    if sys.argv[1:2] == ["seed"]:
        sys.exit(seed(sys.argv[2:]))
    if sys.argv[1:2] == ["drop"]:
        sys.exit(drop(sys.argv[2:]))
    if sys.argv[1:2] == ["status"]:
        print(json.dumps(status()))
        sys.exit(0)
    sys.exit("usage: python -m waypoint.verify serve --parent PID --seed S --data D --port P [--signed-in jane|sam] [--no-key] (make verify runs it), "
             "or seed --data D, or drop --data D, or status (frontend/verify/control.mjs runs those)")
