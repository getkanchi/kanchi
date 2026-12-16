"""KANCHI_ROOT_PATH under the real server (`python app.py`), behind either kind of proxy.

Uvicorn prepends a root_path it is given to every request path, and FastAPI strips the
prefix once, so passing the prefix to both made a proxy that keeps the prefix reach
/kanchi/kanchi/... and get 404. Only FastAPI is told now: it serves a path that carries
the prefix (proxy keeps it) and one that does not (proxy strips it).
"""

import socket
import threading
import time
import urllib.error
import urllib.request

import pytest
import uvicorn

import app as app_module


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def status(url: str) -> int:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


@pytest.fixture
def served(make_client, monkeypatch):
    """The app as start_server() would run it, with KANCHI_ROOT_PATH=/kanchi."""
    client = make_client(asgi_root_path="/kanchi", ws_host="127.0.0.1")
    captured = {}
    monkeypatch.setattr(app_module.uvicorn, "run", lambda app, **kwargs: captured.update(kwargs))
    app_module.start_server()

    port = free_port()
    options = {key: value for key, value in captured.items() if key not in ("host", "port")}
    config = uvicorn.Config(client.app, host="127.0.0.1", port=port, lifespan="off", **options)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)


def test_a_proxy_that_keeps_the_prefix_reaches_the_api(served):
    assert status(f"{served}/kanchi/api/health") == 200


def test_a_proxy_that_strips_the_prefix_reaches_the_api(served):
    assert status(f"{served}/api/health") == 200
