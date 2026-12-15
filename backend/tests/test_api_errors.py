import asyncio
import json
from uuid import UUID

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.config import read_settings
from app.errors import ApiError
from app.main import create_app
from app.modules.catalog.product_content import ProductContent


ORIGIN = "http://localhost:5173"
CLIENT_VALUE = "sensitive-fixture-value"
SETTINGS = read_settings({
    "DATABASE_URL": "postgresql://app:fixture@127.0.0.1/dev",
    "CORS_ORIGINS": ORIGIN,
})


class Item(BaseModel):
    sequence: int


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[Item]
    batch_code: str = Field(max_length=8, validation_alias="batchCode")
    measurements: dict[str, int]


def call_api(app, method: str, path: str, **kwargs) -> httpx.Response:
    async def send() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(send())


def assert_error(response, status: int, code: str) -> dict:
    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    payload = response.json()
    assert set(payload) == {"code", "message", "details", "request_id"}
    assert payload["code"] == code
    assert payload["message"]
    assert payload["request_id"] == response.headers["X-Request-Id"]
    assert UUID(payload["request_id"]).version == 4
    assert CLIENT_VALUE not in response.text
    return payload


def test_global_validation_preserves_declared_locations_and_hides_inputs():
    app = create_app(SETTINGS)

    @app.post("/api/v1/test-batches")
    async def save(data: BatchRequest):
        return data

    response = call_api(app, "POST", "/api/v1/test-batches", json={
        "items": [{"sequence": CLIENT_VALUE}],
        "batchCode": CLIENT_VALUE,
        "measurements": {CLIENT_VALUE: CLIENT_VALUE},
        CLIENT_VALUE: "unexpected key",
    })

    payload = assert_error(response, 422, "VALIDATION_FAILED")
    assert payload["details"]["fields"] == [
        {"path": "/items/0/sequence", "code": "INT_PARSING"},
        {"path": "/batchCode", "code": "STRING_TOO_LONG"},
        {"path": "/measurements", "code": "INT_PARSING"},
        {"path": "", "code": "EXTRA_FORBIDDEN"},
    ]


def test_form_error_locates_bad_link_without_logging_entered_text(capsys):
    app = create_app(SETTINGS)

    @app.put("/api/v1/test-content")
    async def save(data: ProductContent):
        return data

    response = call_api(app, "PUT", "/api/v1/test-content", json={
        "sections": {"manufacturer": {"fields": {"website": {"value": CLIENT_VALUE}}}},
    })
    payload = assert_error(response, 422, "VALIDATION_FAILED")
    assert "制造商" in payload["message"] and "网址" in payload["message"] and "HTTPS" in payload["message"]
    log = capsys.readouterr().out
    assert "request_validation" in log and payload["request_id"] in log
    assert CLIENT_VALUE not in log


def test_query_error_is_distinct_from_form_error():
    app = create_app(SETTINGS)

    @app.get("/api/v1/test-query")
    async def query(page: int):
        return page

    response = call_api(app, "GET", "/api/v1/test-query", params={"page": CLIENT_VALUE})
    payload = assert_error(response, 422, "VALIDATION_FAILED")
    assert "查询条件" in payload["message"]
    assert payload["details"]["fields"][0]["path"] == "/page"


def test_framework_and_business_errors_preserve_relevant_headers():
    app = create_app(SETTINGS)

    @app.get("/api/v1/conflict")
    async def conflict():
        raise ApiError(409, "BATCH_DUPLICATE", "批次已存在", details={"fields": [{"path": "/batch_code"}]})

    @app.get("/api/v1/login-required")
    async def login_required():
        raise HTTPException(status_code=401, detail=CLIENT_VALUE, headers={"WWW-Authenticate": "Bearer"})

    @app.get("/api/v1/limited")
    async def limited():
        raise HTTPException(status_code=429, detail=CLIENT_VALUE, headers={"Retry-After": "15"})

    response = call_api(app, "GET", "/api/v1/conflict")
    payload = assert_error(response, 409, "BATCH_DUPLICATE")
    assert payload["details"] == {"fields": [{"path": "/batch_code"}]}

    response = call_api(app, "GET", "/api/v1/login-required")
    assert_error(response, 401, "SESSION_REQUIRED")
    assert response.headers["WWW-Authenticate"] == "Bearer"

    response = call_api(app, "PUT", "/api/v1/conflict")
    assert_error(response, 405, "METHOD_NOT_ALLOWED")
    assert response.headers["Allow"] == "GET"

    response = call_api(app, "GET", f"/api/v1/{CLIENT_VALUE}")
    assert_error(response, 404, "RESOURCE_NOT_FOUND")

    response = call_api(app, "GET", "/api/v1/limited")
    assert_error(response, 429, "RATE_LIMITED")
    assert response.headers["Retry-After"] == "15"

    response = call_api(app, "HEAD", "/api/v1/missing")
    assert response.status_code == 404
    assert not response.content
    assert response.headers["X-Request-Id"]


def test_unexpected_exception_has_cors_and_redacted_correlated_log(capsys):
    app = create_app(SETTINGS)

    @app.get("/api/v1/test-hidden/{item_code}")
    async def fail(item_code: str):
        raise RuntimeError(item_code)

    response = call_api(app, "GET", f"/api/v1/test-hidden/{CLIENT_VALUE}", headers={
        "Origin": ORIGIN,
        "X-Request-Id": CLIENT_VALUE,
    })
    assert_error(response, 500, "INTERNAL_ERROR")
    assert response.headers["Access-Control-Allow-Origin"] == ORIGIN
    assert "x-request-id" in response.headers["Access-Control-Expose-Headers"].lower()

    captured = capsys.readouterr()
    assert CLIENT_VALUE not in captured.out + captured.err
    logged = [json.loads(line) for line in captured.out.splitlines()]
    assert [record["event"] for record in logged] == ["http_error", "http"]
    assert all(record["requestId"] == response.headers["X-Request-Id"] for record in logged)
    assert logged[0]["errorType"] == "RuntimeError"
    assert logged[0]["frames"][-1]["function"] == "fail"
    assert logged[1]["route"] == "/api/v1/test-hidden/{item_code}"
    assert logged[1]["status"] == 500
