from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import AfterValidator, AwareDatetime, Field, model_validator

from app.modules.auth.login_events import LOGIN_RETENTION, LoginMethod, LoginOutcome
from app.modules.auth.member_routes import AuditAdmin
from app.modules.auth.routes import auth_connection
from app.modules.catalog.brand_support import validate_display_text
from app.modules.catalog.entry_repository import add_search
from app.modules.catalog.entry_schemas import PaginationQuery
from app.responses import success


router = APIRouter(prefix="/api/v1/auth", tags=["员工登录日志"])


class LoginEventQuery(PaginationQuery):
    account_contains: Annotated[str, Field(max_length=254), AfterValidator(validate_display_text)] = ""
    ip_contains: Annotated[str, Field(max_length=45), AfterValidator(validate_display_text)] = ""
    method: LoginMethod | None = None
    outcome: LoginOutcome | None = None
    from_: AwareDatetime | None = Field(default=None, alias="from")
    to: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_range(self):
        if self.from_ is not None and self.to is not None and self.from_ >= self.to:
            raise ValueError("结束时间必须晚于开始时间。")
        return self


@router.get("/login-events")
async def list_login_events(request: Request, query: Annotated[LoginEventQuery, Query()], _session: AuditAdmin):
    conditions = ["occurred_at >= now() - %s"]
    params: list[object] = [LOGIN_RETENTION]
    add_search(conditions, params, ("account",), query.account_contains)
    add_search(conditions, params, ("host(ip)",), query.ip_contains)
    for condition, value in (
        ("method = %s", query.method), ("outcome = %s", query.outcome),
        ("occurred_at >= %s", query.from_), ("occurred_at < %s", query.to),
    ):
        if value is not None:
            conditions.append(condition)
            params.append(value)
    async with auth_connection(request) as connection:
        result = await connection.execute(f"""
            WITH matches AS NOT MATERIALIZED (
                SELECT id, occurred_at, account, method, outcome, host(ip) AS ip, region, browser, device
                FROM public.staff_login_events WHERE {" AND ".join(conditions)}
            ), page AS (
                SELECT * FROM matches ORDER BY occurred_at DESC, id DESC LIMIT %s OFFSET %s
            )
            SELECT (SELECT count(*) FROM matches),
                   COALESCE((SELECT jsonb_agg(p ORDER BY p.occurred_at DESC, p.id DESC) FROM page p), '[]')
        """, (*params, query.page_size, (query.page - 1) * query.page_size))
        total, items = await result.fetchone()
    return success(request, {"items": items, "total": total, "page": query.page, "page_size": query.page_size})
