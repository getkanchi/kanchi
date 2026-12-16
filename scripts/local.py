#!/usr/bin/env python3
"""One-command local sandbox and browser tests.

Requires uv and Node.js, and Redis: from Docker, or a local redis-server when Docker is not
installed (or when KANCHI_LOCAL_REDIS_SERVER names the binary).
"""

import argparse
import hashlib
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".local"
PYTHON = STATE / "venv" / "bin" / "python"


def run(command, **kwargs):
    print("+ " + " ".join(str(arg) for arg in command), flush=True)
    subprocess.run([str(arg) for arg in command], check=True, **kwargs)


def digest(paths):
    return hashlib.sha256(b"".join(path.read_bytes() for path in paths)).hexdigest()


def local_redis():
    """The redis-server binary to run instead of the Docker container, or None for Docker."""
    explicit = os.environ.get("KANCHI_LOCAL_REDIS_SERVER")
    if explicit:
        return explicit
    if not shutil.which("docker"):
        return shutil.which("redis-server")
    return None


def bootstrap():
    required = ("uv", "npm") if local_redis() else ("uv", "npm", "docker")
    for executable in required:
        if not shutil.which(executable):
            raise RuntimeError(
                f"Install {executable} first; see README.md's local sandbox instructions."
            )
    STATE.mkdir(exist_ok=True)
    python_stamp = STATE / "python-dependencies"
    python_hash = digest([ROOT / "agent/pyproject.toml", ROOT / "agent/poetry.lock"])
    if not PYTHON.exists() or not python_stamp.exists() or python_stamp.read_text() != python_hash:
        if not PYTHON.exists():
            run(["uv", "venv", "--python", "3.12", PYTHON.parents[1]])
        requirements = STATE / "requirements.txt"
        run(
            [
                "uv",
                "tool",
                "run",
                "--from",
                "poetry==2.2.1",
                "--with",
                "poetry-plugin-export==1.9.0",
                "poetry",
                "--directory",
                ROOT / "agent",
                "export",
                "--with",
                "dev",
                "--without-hashes",
                "--output",
                requirements,
            ]
        )
        run(["uv", "pip", "sync", "--python", PYTHON, requirements])
        python_stamp.write_text(python_hash)
    npm_stamp = STATE / "node-dependencies"
    npm_hash = digest([ROOT / "frontend/package-lock.json"])
    if (
        not (ROOT / "frontend/node_modules/.bin/nuxt").exists()
        or not npm_stamp.exists()
        or npm_stamp.read_text() != npm_hash
    ):
        run(["npm", "ci"], cwd=ROOT / "frontend")
        npm_stamp.write_text(npm_hash)


def settings(e2e):
    profile = "e2e" if e2e else "dev"
    directory = STATE / profile
    directory.mkdir(parents=True, exist_ok=True)
    offset = 10 if e2e else 0
    ports = {
        name: int(os.environ.get(f"KANCHI_LOCAL_{name.upper()}_PORT", default + offset))
        for name, default in {
            "ui": 13000,
            "api": 18765,
            "oauth": 18766,
            "redis": 16379,
        }.items()
    }
    ui_url = f"http://127.0.0.1:{ports['ui']}"
    env = os.environ.copy()
    # Explicit settings isolate the sandbox from real databases, brokers and credentials.
    env.update(
        {
            "CELERY_BROKER_URL": f"redis://127.0.0.1:{ports['redis']}/0",
            "DATABASE_URL": f"sqlite:///{directory / 'kanchi.db'}",
            "WS_HOST": "127.0.0.1",
            "WS_PORT": str(ports["api"]),
            "DEVELOPMENT_MODE": "true",
            "LOG_FILE": str(directory / "kanchi.log"),
            "AUTH_ENABLED": "true",
            "AUTH_GOOGLE_ENABLED": "true",
            "AUTH_GITHUB_ENABLED": "false",
            "AUTH_BASIC_ENABLED": "false",
            "GOOGLE_CLIENT_ID": "local-fixture",
            "GOOGLE_CLIENT_SECRET": "local-fixture",
            "ALLOWED_EMAIL_PATTERNS": "*@example.test",
            # Exercise postMessage with an unmatched origin sorted before the SPA in E2E.
            "ALLOWED_ORIGINS": f"http://127.0.0.1:1,{ui_url}" if e2e else ui_url,
            "ALLOWED_HOSTS": "127.0.0.1,localhost",
            "OAUTH_REDIRECT_BASE_URL": ui_url,
            "SESSION_SECRET_KEY": secrets.token_urlsafe(32),
            "TOKEN_SECRET_KEY": secrets.token_urlsafe(32),
            "NUXT_PUBLIC_API_URL": "",
            "NUXT_PUBLIC_WS_URL": "/ws",
            "NUXT_PUBLIC_FRONTEND_URL": "/ui",
            "NUXT_PUBLIC_URL_PREFIX": "",
            "KANCHI_ROOT_PATH": "",
            "ASGI_ROOT_PATH": "",
            "NUXT_APP_BASE_URL": "/ui/",
            "KANCHI_LOCAL_BUILD_DIR": str(ROOT / "frontend/.nuxt-local" / profile),
            "KANCHI_LOCAL_BACKEND_URL": f"http://127.0.0.1:{ports['api']}",
            "KANCHI_LOCAL_OAUTH_URL": f"http://localhost:{ports['oauth']}",
            "KANCHI_LOCAL_REDIS_PORT": str(ports["redis"]),
            "PYTHONPATH": os.pathsep.join([str(ROOT / "agent"), str(ROOT / "scripts/local")]),
            "PYTHONUNBUFFERED": "1",
        }
    )
    return directory, ports, env


def compose(e2e, directory):
    identity = hashlib.sha256(str(ROOT).encode()).hexdigest()[:8]
    return [
        "docker",
        "compose",
        "--project-directory",
        str(directory),
        "--project-name",
        f"kanchi-local-{identity}-{'e2e' if e2e else 'dev'}",
        "--file",
        str(ROOT / "scripts/local/compose.yaml"),
    ]


def wait_ready(url, processes, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for process in processes:
            if process.poll() is not None:
                raise RuntimeError(
                    f"A sandbox process exited ({process.returncode}); inspect .local logs."
                )
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except (OSError, TimeoutError):
            pass
        time.sleep(0.5)
    raise RuntimeError(f"Timed out waiting for {url}; inspect .local logs.")


def wait_port(port, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", int(port))) == 0:
                return
        time.sleep(0.2)
    raise RuntimeError(f"Nothing answered on port {port}; inspect the logs.")


def stop_processes(processes):
    for process in reversed(processes):
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    for process in processes:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def serve(e2e):
    directory, ports, env = settings(e2e)
    for name in ("ui", "api", "oauth"):
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind(("127.0.0.1", ports[name]))
            except OSError as exc:
                raise RuntimeError(
                    f"Port {ports[name]} is occupied. Set KANCHI_LOCAL_{name.upper()}_PORT."
                ) from exc
    if e2e:
        for suffix in ("", "-shm", "-wal", "-journal"):
            (directory / f"kanchi.db{suffix}").unlink(missing_ok=True)
    processes = []
    logs = []

    def start(name, command, cwd):
        log = (directory / f"{name}.log").open("w")
        logs.append(log)
        processes.append(
            subprocess.Popen(
                [str(arg) for arg in command],
                cwd=cwd,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        )

    def interrupted(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    redis_server = local_redis()
    try:
        if redis_server:
            start(
                "redis",
                [
                    redis_server,
                    "--port",
                    ports["redis"],
                    "--bind",
                    "127.0.0.1",
                    "--save",
                    "",
                    "--appendonly",
                    "no",
                ],
                directory,
            )
            wait_port(ports["redis"])
        else:
            run(compose(e2e, directory) + ["up", "--detach", "--wait"], env=env)
        start(
            "oauth",
            [
                PYTHON,
                "-m",
                "uvicorn",
                "oauth_provider:app",
                "--host",
                "127.0.0.1",
                "--port",
                ports["oauth"],
            ],
            ROOT,
        )
        start(
            "backend",
            [
                PYTHON,
                "-m",
                "uvicorn",
                "backend:app",
                "--host",
                "127.0.0.1",
                "--port",
                ports["api"],
                "--reload",
                "--reload-dir",
                ROOT / "agent",
                "--reload-dir",
                ROOT / "scripts/local",
            ],
            ROOT / "agent",
        )
        wait_ready(f"http://127.0.0.1:{ports['api']}/api/health", processes)
        start(
            "worker",
            [
                PYTHON,
                "-m",
                "celery",
                "-A",
                "tasks",
                "worker",
                "--pool",
                "solo",
                "--concurrency",
                "1",
                "--events",
                "--hostname",
                "kanchi-local@localhost",
                "--loglevel",
                "info",
            ],
            ROOT / "scripts/local",
        )
        start(
            "frontend",
            ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", ports["ui"]],
            ROOT / "frontend",
        )
        wait_ready(f"http://127.0.0.1:{ports['ui']}/ui/login", processes)
        run([PYTHON, ROOT / "scripts/local/tasks.py"], env=env)
        print(
            f"\nKanchi ready: http://127.0.0.1:{ports['ui']}/ui/\n"
            f"Sign in through the local OAuth fixture. Logs: {directory}\n"
            "Frontend and backend reload on edits. Ctrl-C stops the sandbox.\n",
            flush=True,
        )
        while True:
            for process in processes:
                if process.poll() is not None:
                    raise RuntimeError("A sandbox process stopped; inspect the logs.")
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        stop_processes(processes)
        for log in logs:
            log.close()
        if not redis_server:
            run(compose(e2e, directory) + ["down"], env=env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["serve", "test", "tasks", "down"])
    parser.add_argument("--e2e", action="store_true")
    parser.add_argument("--no-bootstrap", action="store_true")
    args = parser.parse_args()
    if args.command in ("serve", "test") and not args.no_bootstrap:
        bootstrap()
    directory, ports, env = settings(args.e2e or args.command == "test")
    if args.command == "serve":
        serve(args.e2e)
    elif args.command == "test":
        run(["npx", "playwright", "install", "chromium"], cwd=ROOT / "frontend")
        env["KANCHI_E2E_BASE_URL"] = f"http://127.0.0.1:{ports['ui']}"
        run(["npm", "run", "test:e2e"], cwd=ROOT / "frontend", env=env)
    elif args.command == "tasks":
        if not PYTHON.exists():
            raise RuntimeError("Run make local first.")
        run([PYTHON, ROOT / "scripts/local/tasks.py"], env=env)
    elif not local_redis():
        run(compose(args.e2e, directory) + ["down"], env=env)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Local sandbox: {error}", file=sys.stderr)
        sys.exit(1)
