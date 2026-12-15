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


class BodyLimitMiddleware:
    """Pure-ASGI request size cap based on the bytes actually RECEIVED (works for chunked bodies too).

    Content-Length is only used as an early reject; the real enforcement counts body chunks as they stream in.
    """
    def __init__(self, app, max_bytes: int) -> None:
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        raw = headers.get(b"content-length")
        if raw is not None:
            try:
                declared = int(raw)
            except ValueError:
                return await self._reject(send, 400, "Invalid Content-Length header.")
            if declared > self.max_bytes:
                return await self._reject(send, 413, "Request body too large.")
        received = 0
        too_big = False

        async def limited_receive():
            nonlocal received, too_big
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    too_big = True
                    return {"type": "http.request", "body": b"", "more_body": False}   # stop reading; handler never sees the rest
            return message

        started = False

        async def guarded_send(message):
            nonlocal started
            if too_big and not started:
                started = True
                return await self._reject(send, 413, "Request body too large.")
            if too_big:
                return
            started = True
            await send(message)

        await self.app(scope, limited_receive, guarded_send)

    @staticmethod
    async def _reject(send, status: int, detail: str) -> None:
        body = ('{"detail":"%s"}' % detail).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


def create_app(mode: str = "auto") -> FastAPI:
    settings = get_settings()
    svc = build_services(settings, mode=mode)
    app = FastAPI(title="QueryLens AI", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["GET", "POST", "PATCH", "DELETE"],
                       allow_headers=["Content-Type", "X-Session-Id"])

    app.add_middleware(BodyLimitMiddleware, max_bytes=16_384)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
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
