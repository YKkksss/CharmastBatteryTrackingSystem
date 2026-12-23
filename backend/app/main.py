import asyncio
import json
import sys
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import ConfigurationError, Settings, get_settings
from app.database import Database
from app.errors import (
    ApiError, UnexpectedErrorMiddleware, http_error_handler,
    validation_error_handler,
)
from app.modules.audit_routes import router as audit_router
from app.modules.auth.login_event_routes import router as login_event_router
from app.modules.auth.login_events import load_login_countries
from app.modules.auth.member_routes import router as member_router
from app.modules.auth.super_admin_transfer import router as transfer_router
from app.modules.auth.profile_routes import router as profile_router
from app.modules.auth.platform_routes import router as platform_router
from app.modules.auth.backup_routes import router as backup_router
from app.modules.auth.notice_routes import router as notice_router
from app.modules.auth.notice_delivery import run_notices
from app.modules.auth.registration import router as registration_router
from app.modules.auth.password_reset import router as password_reset_router
from app.modules.auth.routes import password_router, router as auth_router, staff_api_error_handler
from app.modules.catalog.batch_link_routes import router as batch_link_router
from app.modules.catalog.batch_publication_routes import router as batch_publication_router
from app.modules.catalog.batch_review_routes import router as batch_review_router
from app.modules.catalog.bulk_routes import router as bulk_router
from app.modules.catalog.bulk_exchange_routes import router as bulk_exchange_router
from app.modules.catalog.content_routes import router as content_router
from app.modules.catalog.model_qr_routes import router as model_qr_router
from app.modules.catalog.model_qr_history import router as model_qr_history_router
from app.modules.catalog.model_qr_review_center import router as model_qr_review_center_router
from app.modules.catalog.qr_routes import router as qr_router
from app.modules.catalog.entry_routes import router as entry_router
from app.modules.catalog.model_import_routes import router as model_import_router
from app.modules.catalog.quick_model_import_routes import router as quick_model_import_router
from app.modules.catalog.publication_history_routes import router as publication_history_router
from app.modules.catalog.logos import router as logo_router
from app.modules.catalog.management_requests_routes import router as management_requests_router
from app.modules.catalog.routes import router as catalog_router
from app.modules.catalog.scan_template_routes import review_router as scan_template_review_router
from app.modules.catalog.visit_settings_routes import router as visit_settings_router
from app.modules.catalog.visit_report_routes import router as visit_report_router
from app.modules.files.routes import router as files_router


SECURITY_HEADERS = {
    "content-security-policy": (
        "default-src 'self';base-uri 'self';font-src 'self' https: data:;form-action 'self';"
        "frame-ancestors 'self';img-src 'self' data:;object-src 'none';script-src 'self';"
        "script-src-attr 'none';style-src 'self' https: 'unsafe-inline';upgrade-insecure-requests"
    ),
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "origin-agent-cluster": "?1",
    "referrer-policy": "no-referrer",
    "strict-transport-security": "max-age=31536000; includeSubDomains",
    "x-content-type-options": "nosniff",
    "x-dns-prefetch-control": "off",
    "x-download-options": "noopen",
    "x-frame-options": "SAMEORIGIN",
    "x-permitted-cross-domain-policies": "none",
    "x-robots-tag": "noindex",
    "x-xss-protection": "0",
}


class Cors(CORSMiddleware):
    def preflight_response(self, request_headers: Headers) -> Response:
        response = super().preflight_response(request_headers)
        if response.status_code == 200:
            response.headers["content-length"] = "0"
            response.headers["access-control-expose-headers"] = "X-Request-Id"
            return Response(status_code=204, headers=response.headers)
        return response


class RequestMetadata:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        start = perf_counter()
        status = 500

        async def send_response(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers.update(SECURITY_HEADERS)
                headers["x-request-id"] = request_id
            await send(message)

        path = scope["path"].lower().removesuffix("/")
        is_probe = path in {"/health/live", "/health/ready"}
        if is_probe and path != scope["path"]:
            scope = {**scope, "path": path}
        try:
            await self.app(scope, receive, send_response)
        finally:
            if status >= 400 or not is_probe:
                print(json.dumps({
                    "event": "http", "requestId": request_id, "method": scope["method"],
                    "route": getattr(scope.get("route"), "path", None),
                    "status": status, "durationMs": round((perf_counter() - start) * 1000),
                }), flush=True)


def create_app(settings: Settings | None = None, database: Database | None = None) -> FastAPI:
    config = settings if settings is not None else get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.login_countries = await asyncio.to_thread(load_login_countries)
        service = database if database is not None else Database(config.database_url)
        await service.open()
        app.state.database = service
        sender = asyncio.create_task(run_notices(service.pool, config.file_root)) if database is None else None
        try:
            yield
        finally:
            if sender:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)
            await service.close()

    app = FastAPI(lifespan=lifespan, openapi_url=None, redirect_slashes=False)
    app.state.settings = config
    app.state.logo_workers = asyncio.Semaphore(2)
    app.state.model_import_workers = asyncio.Semaphore(2)
    app.add_exception_handler(ApiError, staff_api_error_handler)
    app.add_exception_handler(HTTPException, http_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_middleware(UnexpectedErrorMiddleware)
    if config.cors_origins:
        app.add_middleware(
            Cors, allow_origins=config.cors_origins, allow_credentials=True,
            allow_methods=["GET", "HEAD", "PUT", "PATCH", "POST", "DELETE"],
            allow_headers=["*"], expose_headers=["Content-Disposition", "ETag", "Location", "X-Request-Id"],
        )
    app.add_middleware(RequestMetadata)
    app.include_router(auth_router)
    if config.email_login:
        from app.modules.auth.email_login import router as email_router

        app.include_router(email_router)
    app.include_router(password_router)
    app.include_router(login_event_router)
    app.include_router(member_router)
    app.include_router(transfer_router)
    app.include_router(profile_router)
    app.include_router(platform_router)
    app.include_router(backup_router)
    app.include_router(notice_router)
    app.include_router(registration_router)
    app.include_router(password_reset_router)
    app.include_router(audit_router)
    app.include_router(catalog_router)
    app.include_router(management_requests_router)
    app.include_router(scan_template_review_router)
    app.include_router(entry_router)
    app.include_router(model_import_router)
    app.include_router(quick_model_import_router)
    app.include_router(content_router)
    app.include_router(model_qr_router)
    app.include_router(model_qr_history_router)
    app.include_router(model_qr_review_center_router)
    app.include_router(batch_link_router)
    app.include_router(batch_publication_router)
    app.include_router(batch_review_router)
    app.include_router(publication_history_router)
    app.include_router(bulk_router)
    app.include_router(bulk_exchange_router)
    app.include_router(qr_router)
    app.include_router(visit_report_router)
    app.include_router(logo_router)
    app.include_router(files_router)
    app.include_router(visit_settings_router)

    @app.api_route("/health/live", methods=["GET", "HEAD"])
    async def live() -> JSONResponse:
        return JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})

    @app.api_route("/health/ready", methods=["GET", "HEAD"])
    async def ready(request: Request) -> JSONResponse:
        if await request.app.state.database.is_ready():
            return JSONResponse({"status": "ready"}, headers={"Cache-Control": "no-store"})
        return JSONResponse({"status": "unavailable"}, status_code=503, headers={"Cache-Control": "no-store"})

    return app


def main() -> None:
    try:
        settings = get_settings()
        config = uvicorn.Config(
            create_app(settings), host=settings.host, port=settings.port, access_log=False,
            server_header=False, timeout_keep_alive=5, timeout_graceful_shutdown=30,
        )
        loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
        with asyncio.Runner(loop_factory=loop_factory) as runner:
            runner.run(uvicorn.Server(config).serve())
    except ConfigurationError as error:
        print(json.dumps({"level": "error", "event": "startup_failed", "message": str(error)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
