"""Security headers for every HTTP response.

Every response gets nosniff, a referrer policy and a frame ban. HTML pages get a content
security policy whose `script-src` lists the SHA-256 hash of each inline script on the
page, computed when the page is served, so no page needs `'unsafe-inline'` for scripts:

- the built single-page app under /ui (Nuxt writes an import map and a config script inline,
  and the backend injects one with its runtime URLs);
- FastAPI's /docs and /redoc pages, which also load their assets from cdn.jsdelivr.net.

A response that already carries a Content-Security-Policy (the OAuth callback page) keeps it.
`Strict-Transport-Security` is sent only on requests that arrived over HTTPS.
"""

import base64
import hashlib
import re
from collections.abc import Iterable
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import Response

# Inline <script> elements without a src. A type other than a JavaScript or import-map type
# (application/json data blocks) is never executed and needs no hash.
_INLINE_SCRIPT = re.compile(
    r"<script(?P<attrs>(?:\s[^>]*)?)>(?P<body>.*?)</script\s*>", re.IGNORECASE | re.DOTALL
)
_TYPE_ATTR = re.compile(r"""\stype\s*=\s*["']?([^"'\s>]+)""", re.IGNORECASE)
_SRC_ATTR = re.compile(r"\ssrc\s*=", re.IGNORECASE)
_EXECUTABLE_TYPES = {"", "module", "importmap", "text/javascript", "application/javascript"}

API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"

DOCS_PATHS = ("/docs", "/redoc")
DOCS_CDN = "https://cdn.jsdelivr.net"


def inline_script_hashes(html: str) -> list[str]:
    """Return the CSP hash sources of the executable inline scripts in an HTML page."""
    hashes: list[str] = []
    for match in _INLINE_SCRIPT.finditer(html):
        attrs = match.group("attrs") or ""
        if _SRC_ATTR.search(attrs):
            continue
        type_match = _TYPE_ATTR.search(attrs)
        script_type = type_match.group(1).lower() if type_match else ""
        if script_type not in _EXECUTABLE_TYPES:
            continue
        digest = hashlib.sha256(match.group("body").encode("utf-8")).digest()
        source = f"'sha256-{base64.b64encode(digest).decode('ascii')}'"
        if source not in hashes:
            hashes.append(source)
    return hashes


def _origin_of(url: str) -> str | None:
    parsed = urlparse(url)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return None


def connect_sources(urls: Iterable[str]) -> list[str]:
    """Extra connect-src origins for API or WebSocket URLs that point to another origin."""
    sources: list[str] = []
    for url in urls:
        origin = _origin_of(url or "")
        if origin and origin not in sources:
            sources.append(origin)
    return sources


def spa_csp(script_hashes: list[str], extra_connect: list[str]) -> str:
    """Policy for the single-page app.

    - script-src: same-origin bundles plus the hashes of this page's inline scripts.
    - style-src 'unsafe-inline': the UI libraries set inline style attributes and inject
      <style> elements at run time (https://kanchi.io/docs/access/#security-headers).
      Styles cannot run script, and frame-ancestors, base-uri and form-action stay locked
      down.
    - img-src https: sign-in avatars come from the OAuth provider's image hosts.
    - connect-src: same-origin API, the WebSocket on this host (named explicitly because
      older browsers do not let 'self' match ws: and wss:), and any API or WebSocket URL
      configured on another origin.
    """
    connect = " ".join(["'self'", *extra_connect])
    return "; ".join(
        [
            "default-src 'self'",
            f"script-src 'self' {' '.join(script_hashes)}".strip(),
            "style-src 'self' 'unsafe-inline'",
            "font-src 'self' data:",
            "img-src 'self' data: https:",
            f"connect-src {connect}",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        ]
    )


def docs_csp(script_hashes: list[str]) -> str:
    """Policy for FastAPI's Swagger UI and ReDoc pages, which load from cdn.jsdelivr.net."""
    return "; ".join(
        [
            "default-src 'none'",
            f"script-src {DOCS_CDN} {' '.join(script_hashes)}".strip(),
            f"style-src {DOCS_CDN} 'unsafe-inline' https://fonts.googleapis.com",
            "font-src https://fonts.gstatic.com data:",
            "img-src 'self' data: https://fastapi.tiangolo.com https://cdn.redoc.ly",
            "connect-src 'self'",
            "worker-src blob:",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'none'",
        ]
    )


def request_is_https(request: Request) -> bool:
    if request.url.scheme in ("https", "wss"):
        return True
    # Behind a TLS-terminating proxy that uvicorn does not trust for proxy headers. A client
    # that forges this header only sends HSTS to itself.
    forwarded = request.headers.get("x-forwarded-proto", "")
    return forwarded.split(",")[0].strip().lower() == "https"


def _local_path(request: Request) -> str:
    root_path = str(request.scope.get("root_path") or "").rstrip("/")
    path = str(request.scope.get("path", request.url.path))
    if root_path and path.startswith(root_path):
        return path[len(root_path) :] or "/"
    return path


_SAFE_HOST = re.compile(r"^[A-Za-z0-9.\-\[\]:]{1,255}$")


def same_host_websockets(request: Request) -> list[str]:
    host = request.headers.get("host", "")
    if not _SAFE_HOST.match(host):
        return []
    return [f"ws://{host}", f"wss://{host}"]


def install_security_headers(app: FastAPI, *, connect_urls: Iterable[str] = ()) -> None:
    """Register the middleware that adds security headers to every HTTP response."""
    extra_connect = connect_sources(connect_urls)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        headers = response.headers

        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        headers.setdefault("X-Frame-Options", "DENY")
        if request_is_https(request):
            headers.setdefault("Strict-Transport-Security", "max-age=31536000")

        if "content-security-policy" in headers:
            return response

        # A 304 has no body and no content type: the browser keeps its cached page and
        # updates that page's stored headers from this answer. The API's policy here
        # would replace the page's own and block every script after a reload.
        if response.status_code == 304:
            return response

        if "text/html" not in headers.get("content-type", ""):
            headers["Content-Security-Policy"] = API_CSP
            return response

        chunks = [chunk async for chunk in response.body_iterator]
        body = b"".join(chunk if isinstance(chunk, bytes) else chunk.encode() for chunk in chunks)
        html = body.decode("utf-8", errors="replace")
        hashes = inline_script_hashes(html)
        path = _local_path(request)
        if path.startswith(DOCS_PATHS):
            policy = docs_csp(hashes)
        else:
            policy = spa_csp(hashes, [*same_host_websockets(request), *extra_connect])

        rebuilt = Response(content=body, status_code=response.status_code)
        rebuilt.raw_headers = [
            (name, value) for name, value in response.raw_headers if name != b"content-length"
        ] + [(b"content-length", str(len(body)).encode("ascii"))]
        rebuilt.headers["Content-Security-Policy"] = policy
        return rebuilt
