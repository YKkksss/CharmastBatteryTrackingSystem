from io import BytesIO
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from starlette.concurrency import run_in_threadpool

from app.errors import ApiError
from app.modules.auth.permissions import is_admin, require_page
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.brand_support import brand_connection
from app.modules.catalog.bulk_exchange_codec import csv_bytes
from app.modules.catalog.visit_reports import VisitExport, VisitOptions, VisitQuery, visit_details, visit_options, visit_report
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["访问统计"], dependencies=[Depends(require_page("page.analytics"))])
COVERAGE_LABELS = {"complete": "完整覆盖", "partial": "部分覆盖", "not_collected": "未采集"}
SOURCE_LABELS = {"qr": "二维码入口", "direct": "普通访问", "unknown": "来源未知"}
GAP_LABELS = {
    "disabled": "尚未启用", "before_enablement": "启用前", "outside_retention": "留存范围外",
    "interrupted": "采集中断", "enabled_during_day": "当天启用", "pending": "尚未处理完",
}
DIMENSION_LABELS = {
    "day": "日期", "brand": "品牌", "model": "型号", "batch": "批次", "qr": "二维码",
    "region": "地区", "language": "语言", "browser": "浏览器", "device": "设备", "source": "入口",
}
MAX_EXPORT_ROWS = 100_000


async def load_report(request, query: VisitQuery):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        data = await visit_report(connection, query, limit=query.page_size, offset=(query.page - 1) * query.page_size)
    return success(request, {**data, "page": query.page, "page_size": query.page_size})


@router.get("/analytics/visits")
async def get_visits(request: Request, query: Annotated[VisitQuery, Query()]):
    return await load_report(request, query)


@router.get("/analytics/visit-details")
async def get_visit_details(
    request: Request, query: Annotated[VisitQuery, Query()], session: Annotated[StaffSession, Depends(require_staff)],
):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        data = await visit_details(connection, query, show_ip=is_admin(session.role))
    return success(request, {**data, "page": query.page, "page_size": query.page_size})


@router.get("/brands/{brand_id}/analytics/visits")
async def get_brand_visits(request: Request, brand_id: UUID, query: Annotated[VisitQuery, Query()]):
    return await load_report(request, query.model_copy(update={"brand_id": brand_id}))


@router.get("/analytics/options")
async def get_visit_options(request: Request, query: Annotated[VisitOptions, Query()]):
    async with brand_connection(request) as connection:
        data = await visit_options(connection, query)
    return success(request, data)


def metric_row(item, *, label=None):
    return (
        item.get("key"), label if label is not None else item.get("label"),
        item["pv"], item["uv"], COVERAGE_LABELS[item["coverage"]], GAP_LABELS.get(item.get("reason")),
    )


def export_tables(query, data):
    records = [
        ("品牌", data["brand_name"] or "全部品牌"),
        ("开始日期（含）", query.from_date),
        ("结束日期（不含）", query.to_date),
        ("统计时区", data["timezone"]),
        ("采集启用时间", data["enabled_at"] or "未启用"),
        ("统计已处理至", data["processed_through_at"]),
        ("当前保留起始日", data["retention_start"]),
        ("报表生成时间", data["as_of"]),
        ("覆盖状态", COVERAGE_LABELS[data["coverage"]]),
        ("分组", DIMENSION_LABELS[query.group_by]),
        ("来源说明", "二维码入口表示 URL 携带约定参数，转发链接也可能带有该参数。"),
        ("去重说明", "在同一品牌的同一自然日内用匿名位图去重。跨品牌或日期的合计按品牌和日期的估算值求和。"),
        ("覆盖说明", "首日及最新处理日期可能部分覆盖。缺数日期留空，完整覆盖且无访问时为 0。"),
    ]
    for key, label in {
        "model_id": "型号 ID", "batch_id": "批次 ID", "qr_key": "二维码标识", "region": "地区",
        "language": "语言", "browser": "浏览器", "device": "设备", "source": "入口",
    }.items():
        if value := getattr(query, key):
            records.append((label, SOURCE_LABELS.get(value, value) if key == "source" else value))

    columns = ("标识", "分组", "PV", "访客估计", "覆盖", "缺数原因")
    groups = [
        metric_row(item, label=SOURCE_LABELS.get(item["key"], item["label"]) if query.group_by == "source" else item["label"])
        for item in data["items"]
    ]
    return {
        "统计口径": [("项目", "内容"), *records, (), columns, metric_row(data["totals"], label="合计")],
        "访问趋势": [columns, *(metric_row(item) for item in data["trend"])],
        "维度明细": [columns, *groups],
    }


def render_export(query, data):
    tables = export_tables(query, data)
    if query.format == "csv":
        rows = []
        for name, table in tables.items():
            rows.extend([(name,), *(tuple("" if cell is None else str(cell) for cell in row) for row in table), ()])
        return csv_bytes(rows), "text/csv"

    workbook = Workbook(write_only=True)
    for name, table in tables.items():
        worksheet = workbook.create_sheet(name)
        for row in table:
            cells = []
            for value in row:
                if value is None or isinstance(value, int):
                    cells.append(value)
                else:
                    cell = WriteOnlyCell(worksheet, value=str(value))
                    cell.data_type = "s"
                    cells.append(cell)
            worksheet.append(cells)
    file = BytesIO()
    workbook.save(file)
    return file.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def download_report(request: Request, body: VisitExport):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        data = await visit_report(connection, body, limit=MAX_EXPORT_ROWS)
    if data["total"] > MAX_EXPORT_ROWS:
        raise ApiError(422, "ANALYTICS_EXPORT_LIMIT", "导出分组超过 100,000 条，请缩短日期范围或加筛选条件。")
    content, media_type = await run_in_threadpool(render_export, body, data)
    filename = f"visit-statistics-{body.from_date}-{body.to_date}.{body.format}"
    return Response(content, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "private, no-store",
    })


@router.post("/analytics/exports")
async def post_visits_export(request: Request, body: VisitExport):
    return await download_report(request, body)


@router.post("/brands/{brand_id}/analytics/exports")
async def post_brand_visits_export(request: Request, brand_id: UUID, body: VisitExport):
    return await download_report(request, body.model_copy(update={"brand_id": brand_id}))
