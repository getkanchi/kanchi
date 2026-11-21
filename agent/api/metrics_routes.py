"""Prometheus metrics endpoint."""

import hmac

from fastapi import APIRouter, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from config import Config


def create_router(app_state) -> APIRouter:
    """Expose Prometheus metrics, behind METRICS_AUTH_TOKEN when it is set."""
    router = APIRouter()

    def check_token(request: Request) -> None:
        config = app_state.config or Config.from_env()
        expected = config.metrics_auth_token
        if not expected:
            return
        header = request.headers.get("authorization", "")
        supplied = header[len("Bearer ") :].strip() if header.startswith("Bearer ") else ""
        if not hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
            raise HTTPException(
                status_code=401,
                detail="Metrics token required",
                headers={"WWW-Authenticate": "Bearer"},
            )

    @router.get("/metrics")
    def metrics(request: Request):
        check_token(request)
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return router
