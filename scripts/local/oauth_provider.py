"""Loopback OAuth fixture for manual reproduction and real callback browser tests."""

import html
import os
import secrets
from urllib.parse import parse_qs, urlencode

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

app = FastAPI()
codes = set()


@app.get("/health")
def health():
    return {"status": "ok"}


def check_redirect(redirect_uri):
    expected = os.environ["OAUTH_REDIRECT_BASE_URL"] + "/api/auth/oauth/google/callback"
    if redirect_uri != expected:
        raise HTTPException(400, "Unexpected local callback URL")


@app.get("/authorize")
def authorize(redirect_uri: str, state: str):
    check_redirect(redirect_uri)
    query = html.escape(urlencode({"redirect_uri": redirect_uri, "state": state}), quote=True)
    return HTMLResponse(
        f"""<!doctype html><html><head><title>Local OAuth</title></head><body>
<h1>Local OAuth test provider</h1>
<p>This sandbox signs in as developer@example.test. It does not contact Google.</p>
<p><a href="/consent?{query}">Sign in</a></p>
<p><a href="/consent?{query}&amp;detach=true">Sign in without window.opener</a></p>
<p><a href="/isolated?{query}">Sign in with Cross-Origin-Opener-Policy</a></p>
<p><a href="/consent?{query}&amp;deny=true&amp;detach=true">Deny without window.opener</a></p>
</body></html>"""
    )


@app.get("/isolated")
def isolated(redirect_uri: str, state: str):
    check_redirect(redirect_uri)
    query = html.escape(urlencode({"redirect_uri": redirect_uri, "state": state}), quote=True)
    return HTMLResponse(
        f'<h1>Isolated provider</h1><a href="/consent?{query}">Finish sign in</a>',
        headers={"Cross-Origin-Opener-Policy": "same-origin"},
    )


@app.get("/consent")
def consent(redirect_uri: str, state: str, detach: bool = False, deny: bool = False):
    check_redirect(redirect_uri)
    code = secrets.token_urlsafe(24)
    codes.add(code)
    params = {"state": state, "error": "access_denied"} if deny else {"state": state, "code": code}
    target = redirect_uri + "?" + urlencode(params)
    if detach:
        # Use a browser operation to reproduce the lost opener, not a fake callback payload.
        import json

        return HTMLResponse(
            "<script>window.opener = null; location.href = " + json.dumps(target) + ";</script>"
        )
    return RedirectResponse(target, status_code=302)


@app.post("/token")
async def token(request: Request):
    params = parse_qs((await request.body()).decode())
    code = params.get("code", [None])[0]
    if code not in codes:
        raise HTTPException(400, "Invalid or reused local OAuth code")
    codes.remove(code)
    return {"access_token": "local-provider-token", "token_type": "Bearer"}


@app.get("/userinfo")
def userinfo():
    return {
        "sub": "local-developer",
        "email": "developer@example.test",
        "email_verified": True,
        "name": "Local developer",
    }
