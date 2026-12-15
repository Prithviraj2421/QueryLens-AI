"""FastAPI entrypoint. Serves the JSON API and (if built) the React frontend from the same origin."""
from __future__ import annotations

import logging
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.agent.factory import build_services
from app.api.routes import build_router
from app.config import get_settings

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("querylens")


def create_app(mode: str = "auto") -> FastAPI:
    settings = get_settings()
    svc = build_services(settings, mode=mode)
    app = FastAPI(title="QueryLens AI", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["GET", "POST", "PATCH", "DELETE"],
                       allow_headers=["Content-Type", "X-Session-Id"])

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        # Bound payload size: questions are <=500 chars, so 16 KB is generous.
        try:
            declared = int(request.headers.get("content-length") or 0)
        except ValueError:
            return JSONResponse({"detail": "Invalid Content-Length header."}, status_code=400)
        if declared > 16_384:
            return JSONResponse({"detail": "Request body too large."}, status_code=413)
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        return resp

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:  # safe error message, details only in logs
        log.exception("unhandled error")
        return JSONResponse({"detail": "Internal server error."}, status_code=500)

    app.include_router(build_router(svc))
    app.state.services = svc

    dist = settings.frontend_dist
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                return JSONResponse({"detail": "Not found."}, status_code=404)
            f = (dist / path).resolve()
            if path and f.is_file() and dist.resolve() in f.parents:
                return FileResponse(f)
            return FileResponse(dist / "index.html")
    log.info("QueryLens ready: mode=%s provider=%s model=%s", svc.provider.mode, svc.provider.name, svc.provider.model)
    return app


app = create_app()
