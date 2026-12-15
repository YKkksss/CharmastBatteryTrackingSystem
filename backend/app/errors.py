import json
from collections.abc import Mapping
from os.path import basename
from traceback import walk_tb
from typing import Any, get_args

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from pydantic_core import ErrorType
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send


HTTP_ERRORS = {
    400: ("BAD_REQUEST", "请求格式无效"),
    401: ("SESSION_REQUIRED", "请先登录"),
    403: ("ACCESS_DENIED", "当前操作未获授权"),
    404: ("RESOURCE_NOT_FOUND", "资源不存在"),
    405: ("METHOD_NOT_ALLOWED", "此资源不支持该请求方法"),
    409: ("STATE_CONFLICT", "当前资源状态不允许此操作"),
    410: ("ARTIFACT_EXPIRED", "资源已过保留期"),
    412: ("VERSION_MISMATCH", "资源版本已变更"),
    413: ("FILE_TOO_LARGE", "请求体超过大小限制"),
    415: ("UNSUPPORTED_MEDIA_TYPE", "不支持此请求格式"),
    416: ("INVALID_RANGE", "下载范围无效"),
    422: ("VALIDATION_FAILED", "提交的数据格式不符合要求"),
    428: ("PRECONDITION_REQUIRED", "需要提供资源版本"),
    429: ("RATE_LIMITED", "请求过于频繁，请稍后重试"),
    500: ("INTERNAL_ERROR", "系统暂时无法处理请求"),
    503: ("SERVICE_UNAVAILABLE", "服务暂时不可用，请稍后重试"),
}

RESPONSE_HEADERS = {
    "allow", "content-range", "etag", "last-modified", "location",
    "proxy-authenticate", "retry-after", "set-cookie", "www-authenticate",
}
VALIDATION_ERROR_TYPES = frozenset(get_args(ErrorType))


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        details: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    *,
    details: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> Response:
    safe_headers = {
        key: value for key, value in (headers or {}).items()
        if key.lower() in RESPONSE_HEADERS
    }
    safe_headers["cache-control"] = "no-store"
    if status_code < 200 or status_code in {204, 304}:
        return Response(status_code=status_code, headers=safe_headers)

    response = JSONResponse({
        "code": code,
        "message": message,
        "details": jsonable_encoder(details) if details is not None else {},
        "request_id": request.state.request_id,
    }, status_code=status_code, headers=safe_headers)
    if request.method == "HEAD":
        return Response(status_code=status_code, headers=response.headers)
    return response


async def api_error_handler(request: Request, exc: ApiError) -> Response:
    return error_response(
        request, exc.status_code, exc.code, exc.message,
        details=exc.details, headers=exc.headers,
    )


async def http_error_handler(request: Request, exc: HTTPException) -> Response:
    fallback = HTTP_ERRORS[500] if exc.status_code >= 500 else ("HTTP_ERROR", "请求无法处理")
    code, message = HTTP_ERRORS.get(exc.status_code, fallback)
    return error_response(request, exc.status_code, code, message, headers=exc.headers)


def validation_field_names(request: Request) -> set[str]:
    dependants = [getattr(request.scope.get("route"), "dependant", None)]
    names: set[str] = set()
    annotations = []
    while dependants:
        dependant = dependants.pop()
        if dependant is None:
            continue
        dependants.extend(dependant.dependencies)
        for collection in ("path_params", "query_params", "header_params", "cookie_params", "body_params"):
            for parameter in getattr(dependant, collection):
                names.add(parameter.alias)
                annotations.append(parameter.field_info.annotation)

    visited: set[int] = set()
    while annotations:
        annotation = annotations.pop()
        if id(annotation) in visited:
            continue
        visited.add(id(annotation))
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            for name, field in annotation.model_fields.items():
                names.add(name)
                if isinstance(field.alias, str):
                    names.add(field.alias)
                if isinstance(field.validation_alias, str):
                    names.add(field.validation_alias)
                annotations.append(field.annotation)
        else:
            annotations.extend(get_args(annotation))
    return names


def validation_path(location: tuple[Any, ...], names: set[str]) -> str:
    parts = []
    for part in location[1:]:
        if type(part) is int and parts:
            parts.append(str(part))
        elif isinstance(part, str) and part in names:
            parts.append(part.replace("~", "~0").replace("/", "~1"))
        else:
            break
    return "".join(f"/{part}" for part in parts)


class FormValidationError(ValueError):
    pass


def validation_message(error: dict, path: str) -> str:
    reason = (error.get("ctx") or {}).get("error")
    if isinstance(reason, FormValidationError):
        return str(reason)
    source = next(iter(error["loc"]), "")
    if source == "query":
        return "查询条件无效，请重置筛选条件后重试"
    if source == "path":
        return "页面地址无效，请从列表重新打开"
    if source in {"header", "cookie"}:
        return "请求信息不完整，请刷新页面后重试"
    if path.startswith("/attachments/") and path.endswith("/display_name"):
        return "附件显示名称不能为空，且不能超过 160 个字符"
    field = {
        "attachments": "附件", "content": "页面内容", "basic_info": "基本信息",
        "layout": "页面排版", "title_overrides": "页面标题", "locale": "资料语言",
        "name": "名称", "title": "标题", "username": "用户名", "password": "密码",
        "url": "网址", "brand_model": "品牌型号", "factory_model": "工厂型号",
    }.get(path.split("/")[1] if path else "", "提交的数据")
    description = {
        "missing": "缺少必填项", "string_too_short": "为空或长度不足", "string_too_long": "超过长度限制",
        "too_long": "超过数量限制", "extra_forbidden": "包含不支持的字段，请刷新页面后重试",
        "literal_error": "包含不支持的选项", "uuid_parsing": "中的标识无效，请重新选择",
    }.get(error["type"], "格式不符合要求")
    return field + description


async def validation_error_handler(request: Request, exc: RequestValidationError) -> Response:
    names = validation_field_names(request)
    errors = exc.errors()
    fields = [
        {
            "path": validation_path(error["loc"], names),
            "code": error["type"].upper() if error["type"] in VALIDATION_ERROR_TYPES else "INVALID_VALUE",
        }
        for error in errors
    ]
    code, message = HTTP_ERRORS[422]
    if fields:
        message = validation_message(errors[0], fields[0]["path"])
    print(json.dumps({
        "event": "request_validation", "requestId": request.state.request_id,
        "route": getattr(request.scope.get("route"), "path", None),
        "method": request.method, "fields": fields[:8],
    }), flush=True)
    return error_response(request, 422, code, message, details={"fields": fields})


class UnexpectedErrorMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False

        async def send_response(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_response)
        except Exception as exc:
            if started:
                raise RuntimeError("响应发送过程中发生异常") from None

            request = Request(scope)
            frames = [{
                "file": basename(frame.f_code.co_filename),
                "line": line,
                "function": frame.f_code.co_name,
            } for frame, line in walk_tb(exc.__traceback__)]
            print(json.dumps({
                "event": "http_error", "level": "error",
                "requestId": request.state.request_id,
                "errorType": type(exc).__name__, "frames": frames,
            }), flush=True)
            code, message = HTTP_ERRORS[500]
            await error_response(request, 500, code, message)(scope, receive, send)
