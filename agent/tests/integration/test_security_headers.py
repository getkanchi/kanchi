"""Security headers on API responses, the served single-page app and the API docs."""

import base64
import hashlib
import re

import pytest

SPA_INDEX = (
    "<!DOCTYPE html><html><head>"
    '<script type="importmap">{"imports":{"#entry":"/ui/_nuxt/entry.js"}}</script>'
    '<script type="module" src="/ui/_nuxt/entry.js"></script>'
    '</head><body><div id="__nuxt"></div>'
    "<script>window.__NUXT__={};</script>"
    '<script type="application/json" id="__NUXT_DATA__">[1]</script>'
    "</body></html>"
)


def sha(body: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'"


@pytest.fixture
def spa_client(make_client, tmp_path):
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text(SPA_INDEX)
    return make_client(frontend_dist_dir=str(ui))


def test_api_responses_carry_basic_headers(make_client):
    response = make_client().get("/api/health")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert "strict-transport-security" not in response.headers


def test_hsts_only_over_https(make_client):
    client = make_client(base_url="https://testserver")

    assert client.get("/api/health").headers["strict-transport-security"].startswith("max-age=")


def test_spa_policy_allows_exactly_its_inline_scripts(spa_client):
    response = spa_client.get("/ui/")
    csp = response.headers["content-security-policy"]
    script_src = re.search(r"script-src ([^;]*)", csp).group(1)

    inline = re.findall(r"<script(?: type=\"importmap\")?>(.*?)</script>", response.text, re.S)
    # The import map, Nuxt's config script and the backend's runtime URL script.
    assert len(inline) == 3
    for body in inline:
        assert sha(body) in script_src
    assert sha("[1]") not in script_src  # JSON data blocks never run
    assert "'unsafe-inline'" not in script_src
    assert "'unsafe-eval'" not in script_src
    assert "frame-ancestors 'none'" in csp
    assert "object-src 'none'" in csp
    assert "ws://testserver" in csp


def test_spa_loads_styles_and_fonts_only_from_kanchi(spa_client):
    # The UI ships its own fonts; no third-party style or font host is allowed.
    csp = spa_client.get("/ui/").headers["content-security-policy"]

    assert re.search(r"style-src ([^;]*)", csp).group(1) == "'self' 'unsafe-inline'"
    assert re.search(r"font-src ([^;]*)", csp).group(1) == "'self' data:"


def test_a_reload_answered_not_modified_keeps_the_pages_policy(spa_client):
    # Browsers copy a 304's headers onto the cached page. The API's policy there would
    # block every script of the page after a reload.
    page = {"Accept": "text/html"}
    for path in ("/ui/", "/ui/tasks/abc"):
        first = spa_client.get(path, headers=page)
        again = spa_client.get(path, headers={**page, "If-None-Match": first.headers["etag"]})

        assert again.status_code == 304
        assert "content-security-policy" not in again.headers
        assert again.headers["x-content-type-options"] == "nosniff"


def test_spa_connect_src_includes_configured_cross_origin_urls(make_client, tmp_path):
    ui = tmp_path / "ui2"
    ui.mkdir()
    (ui / "index.html").write_text(SPA_INDEX)
    client = make_client(
        frontend_dist_dir=str(ui),
        frontend_api_url="https://api.example.test/base",
        frontend_ws_url="wss://ws.example.test/ws",
    )

    csp = client.get("/ui/").headers["content-security-policy"]

    assert "https://api.example.test" in csp
    assert "wss://ws.example.test" in csp


def test_docs_page_gets_a_policy_for_its_cdn_and_inline_script(make_client):
    response = make_client().get("/docs")
    csp = response.headers["content-security-policy"]

    assert "https://cdn.jsdelivr.net" in csp
    inline = re.findall(r"<script>(.*?)</script>", response.text, re.S)
    assert inline and all(sha(body) in csp for body in inline)
