"""API documentation (/docs, /redoc, /openapi.json) behind authentication when it is on.

A browser opening /docs sends no bearer token (the UI keeps it in local storage), so these
routes also accept HTTP Basic credentials when basic authentication is configured: the browser
asks for them once and resends them to /openapi.json. Basic attempts share the sign-in rate
limiter. With only OAuth configured, fetch /openapi.json with a bearer token instead.
"""

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import JSONResponse

from security.auth import AuthError
from security.dependencies import get_auth_dependency
from security.rate_limit import sign_in_address

DOCS_REALM = 'Basic realm="Kanchi API docs", charset="UTF-8"'


def install_protected_docs(app: FastAPI, app_state) -> None:
    require_user = get_auth_dependency(app_state, require=True)

    def docs_user(request: Request):
        config = app_state.config
        header = request.headers.get("authorization", "")
        basic_on = bool(config and config.auth_basic_enabled and app_state.auth_manager)
        if header.startswith("Bearer "):
            return require_user(request)
        if header.startswith("Basic ") and basic_on:
            manager = app_state.auth_manager
            limiter = app_state.login_limiter
            address, shared = sign_in_address(request)
            try:
                username, password = manager.parse_basic_authorization(header)
            except AuthError:
                username, password = "", ""
            if limiter and limiter.retry_after(address, username, shared_address=shared):
                raise HTTPException(status_code=429, detail="Too many failed attempts")
            try:
                verified = bool(username) and manager.verify_basic_credentials(username, password)
            except AuthError:
                verified = False
            if verified:
                if limiter:
                    limiter.record_success(address, username)
                return username
            if limiter:
                limiter.record_failure(address, username, shared_address=shared)
        raise HTTPException(
            status_code=401,
            detail="Authentication required",
            headers={"WWW-Authenticate": DOCS_REALM if basic_on else "Bearer"},
        )

    def openapi_url(request: Request) -> str:
        return f"{request.scope.get('root_path', '').rstrip('/')}/openapi.json"

    @app.get("/openapi.json", include_in_schema=False)
    def openapi_schema(_user=Depends(docs_user)):
        return JSONResponse(app.openapi())

    @app.get("/docs", include_in_schema=False)
    def swagger_ui(request: Request, _user=Depends(docs_user)):
        return get_swagger_ui_html(openapi_url=openapi_url(request), title=f"{app.title} - Docs")

    @app.get("/redoc", include_in_schema=False)
    def redoc(request: Request, _user=Depends(docs_user)):
        return get_redoc_html(openapi_url=openapi_url(request), title=f"{app.title} - ReDoc")
