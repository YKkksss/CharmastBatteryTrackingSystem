from datetime import date, time, timedelta
from typing import Annotated, Literal
from uuid import UUID

from psycopg import sql
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, model_validator

from app.modules.catalog.brand_support import brand_not_found


TIMEZONE = "Asia/Shanghai"
DayStatus = Literal["complete", "partial", "not_collected"]
Dimension = Literal["day", "brand", "model", "batch", "qr", "region", "language", "browser", "device", "source"]
OptionKind = Literal["model", "batch", "qr", "region", "language", "browser", "device"]
QrKey = Annotated[str, Field(pattern=r"^(model|batch):[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")]
FilterLabel = Annotated[str, Field(min_length=1, max_length=64)]
QR_KEY = """CASE WHEN source = 'qr' THEN
    CASE WHEN model_qr_id IS NOT NULL THEN 'model:' || model_qr_id::text
         WHEN batch_id IS NOT NULL THEN 'batch:' || batch_id::text
    END
END"""
DIMENSIONS = {
    "brand": "brand_id::text", "model": "model_id::text", "batch": "batch_id::text", "qr": QR_KEY,
    "region": "region", "language": "language", "browser": "browser", "device": "device", "source": "source",
}
DETAIL_WINDOW = sql.SQL("""
    visit_date >= (now() AT TIME ZONE 'Asia/Shanghai')::date - 364
    AND visit_date <= (now() AT TIME ZONE 'Asia/Shanghai')::date
    AND visited_at >= (SELECT detail_started_at FROM public.visit_statistics_settings WHERE singleton)
""")


class VisitFilters(BaseModel):
    model_config = {"extra": "forbid"}

    from_date: date
    to_date: date
    brand_id: UUID | None = None
    model_id: UUID | None = None
    batch_id: UUID | None = None
    qr_key: QrKey | None = None
    region: FilterLabel | None = None
    language: FilterLabel | None = None
    browser: FilterLabel | None = None
    device: FilterLabel | None = None
    source: Literal["qr", "direct", "unknown"] | None = None
    group_by: Dimension = "source"

    @model_validator(mode="after")
    def validate_period(self):
        if not 1 <= (self.to_date - self.from_date).days <= 366:
            raise ValueError("统计日期范围须为 1 至 366 天，结束日期为排除边界")
        return self


class VisitQuery(VisitFilters):
    page: int = Field(default=1, ge=1, le=1_000_000)
    page_size: int = Field(default=20, ge=1, le=100)


class VisitExport(VisitFilters):
    format: Literal["csv", "xlsx"] = "csv"


class VisitOptions(BaseModel):
    kind: OptionKind
    brand_id: UUID | None = None
    model_id: UUID | None = None
    q: str = Field(default="", max_length=120)
    from_date: date
    to_date: date

    @model_validator(mode="after")
    def validate_period(self):
        if not 1 <= (self.to_date - self.from_date).days <= 366:
            raise ValueError("统计日期范围须为 1 至 366 天")
        return self


async def read_brand(connection, brand_id: UUID | None):
    if brand_id is None:
        return None
    cursor = await connection.execute("SELECT internal_name FROM public.brand_workspaces WHERE id = %s", (brand_id,))
    row = await cursor.fetchone()
    if row is None:
        raise brand_not_found()
    return row[0]


def visit_conditions(query: VisitFilters, start: date, end: date):
    clauses = ["visit_date >= %s", "visit_date < %s"]
    params = [start, end]
    for field in ("brand_id", "model_id", "batch_id", "region", "language", "browser", "device", "source"):
        value = getattr(query, field)
        if value is not None:
            clauses.append(f"{field} = %s")
            params.append(value)
    if query.qr_key:
        kind, value = query.qr_key.split(":")
        clauses.extend(("source = 'qr'", f"{'model_qr_id' if kind == 'model' else 'batch_id'} = %s"))
        if kind == "batch":
            clauses.append("model_qr_id IS NULL")
        params.append(UUID(value))
    return sql.SQL(" AND ").join(map(sql.SQL, clauses)), params


async def visit_details(connection, query: VisitQuery, *, show_ip: bool):
    await read_brand(connection, query.brand_id)
    filters, params = visit_conditions(query, query.from_date, query.to_date)
    conditions = sql.SQL("{} AND {}").format(filters, DETAIL_WINDOW)
    offset = (query.page - 1) * query.page_size
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(sql.SQL("""
            SELECT detail_started_at AS started_at,
                (SELECT count(*) FROM public.public_visit_details WHERE {conditions}) AS total
            FROM public.visit_statistics_settings WHERE singleton
        """).format(conditions=conditions), params)
        result = await cursor.fetchone()
        if offset >= result["total"]:
            return {**result, "items": []}
        await cursor.execute(sql.SQL("""
            SELECT d.id::text AS id,
                CASE WHEN %s THEN host(d.ip)
                    WHEN strpos(host(d.ip), ':') > 0 THEN
                        split_part(host(d.ip), ':', 1) || ':' || split_part(host(d.ip), ':', 2) || ':*'
                    ELSE split_part(host(d.ip), '.', 1) || '.' || split_part(host(d.ip), '.', 2)
                        || '.' || split_part(host(d.ip), '.', 3) || '.*'
                END AS ip,
                d.url, d.visited_at, COALESCE(b.internal_name, d.brand_id::text) AS brand,
                d.region, d.language, d.source, d.browser, d.device
            FROM (
                SELECT * FROM public.public_visit_details WHERE {conditions}
                ORDER BY visited_at DESC, id DESC LIMIT %s OFFSET %s
            ) d LEFT JOIN public.brand_workspaces b ON b.id = d.brand_id
            ORDER BY d.visited_at DESC, d.id DESC
        """).format(conditions=conditions), [show_ip, *params, query.page_size, offset])
        return {**result, "items": await cursor.fetchall()}


async def aggregate_daily(cursor, conditions, params, dimension: Dimension, offset: int, limit: int | None):
    key = sql.SQL(DIMENSIONS.get(dimension, "NULL::text"))
    bucket = (
        sql.SQL("GROUPING SETS ((visit_date, brand_id), (visit_date, brand_id, {key}))").format(key=key)
        if dimension != "day" else sql.SQL("visit_date, brand_id")
    )
    statement = sql.SQL("""
        WITH daily AS (
            SELECT visit_date, {key} AS key, {is_trend} AS is_trend,
                SUM(pv)::bigint AS pv, bit_count(bit_or(visitor_bitmap)) AS occupied
            FROM public.public_visit_daily
            WHERE {conditions}
            GROUP BY {bucket}
        ), brand_estimates AS (
            SELECT visit_date, key, is_trend, pv,
                CASE WHEN occupied > 0 THEN
                    LEAST(pv, round(-16384 * ln(greatest(1, 16384 - occupied) / 16384.0))::bigint)
                END AS uv
            FROM daily
        ), estimated AS (
            SELECT visit_date, key, is_trend, SUM(pv)::bigint AS pv,
                CASE WHEN bool_and(uv IS NOT NULL) THEN SUM(uv)::bigint END AS uv
            FROM brand_estimates
            GROUP BY visit_date, key, is_trend
        ), grouped AS (
            SELECT e.key, SUM(e.pv)::bigint AS pv,
                CASE WHEN bool_and(e.uv IS NOT NULL) THEN SUM(e.uv)::bigint END AS uv
            FROM estimated AS e WHERE NOT e.is_trend
            GROUP BY e.key
        ), page AS (
            SELECT g.key, {label} AS label, g.pv, g.uv
            FROM grouped g
            ORDER BY g.pv DESC, g.key NULLS LAST
            LIMIT %s OFFSET %s
        )
        SELECT
            COALESCE((SELECT json_agg(e ORDER BY e.visit_date) FROM estimated e WHERE is_trend), '[]') AS daily,
            COALESCE((SELECT json_agg(p ORDER BY p.pv DESC, p.key NULLS LAST) FROM page p), '[]') AS items,
            (SELECT count(*) FROM grouped) AS total
    """).format(
        key=key,
        is_trend=sql.SQL("TRUE" if dimension == "day" else f"GROUPING({DIMENSIONS[dimension]}) = 1"),
        conditions=conditions,
        bucket=bucket,
        label=sql.SQL(LABELS.get(dimension, "g.key")),
    )
    await cursor.execute(statement, [*params, limit, offset])
    return await cursor.fetchone()


LABELS = {
    "brand": "(SELECT b.internal_name FROM public.brand_workspaces b WHERE b.id = g.key::uuid)",
    "model": "(SELECT m.brand_model FROM public.product_models m WHERE m.id = g.key::uuid)",
    "batch": "(SELECT b.batch_code FROM public.production_batches b WHERE b.id = g.key::uuid)",
    "qr": """CASE split_part(g.key, ':', 1)
        WHEN 'model' THEN (SELECT m.brand_model || ' · ' || right(q.token, 8)
            FROM public.model_qr_codes q JOIN public.product_models m ON m.id = q.model_id
            WHERE q.id = split_part(g.key, ':', 2)::uuid)
        WHEN 'batch' THEN (SELECT b.batch_code || ' · ' || right(b.id::text, 8)
            FROM public.production_batches b WHERE b.id = split_part(g.key, ':', 2)::uuid)
        END""",
}


def serialize_metric(pv, uv, coverage):
    return {"pv": pv, "uv": uv, "uv_available": uv is not None, "coverage": coverage}


def summarize_coverage(statuses: set[DayStatus]) -> DayStatus:
    if len(statuses) == 1:
        return next(iter(statuses))
    return "partial"


async def visit_report(connection, query: VisitFilters, *, limit: int | None, offset: int = 0):
    brand_name = await read_brand(connection, query.brand_id)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT enabled_at, coverage_start, processed_through_at,
                (enabled_at AT TIME ZONE 'Asia/Shanghai')::date AS enabled_date,
                (enabled_at AT TIME ZONE 'Asia/Shanghai')::time AS enabled_time,
                (processed_through_at AT TIME ZONE 'Asia/Shanghai')::date AS processed_date,
                (processed_through_at AT TIME ZONE 'Asia/Shanghai')::time AS processed_time,
                CURRENT_TIMESTAMP AS as_of
            FROM public.visit_statistics_settings WHERE singleton
        """)
        settings = await cursor.fetchone()
        first = max(query.from_date, settings["coverage_start"] or query.to_date, settings["enabled_date"] or query.to_date)
        processed_date = settings["processed_date"]
        processed_time = settings["processed_time"]
        last = min(query.to_date, processed_date + timedelta(days=processed_time != time.min)) if processed_date else first
        aggregate = {"daily": [], "items": [], "total": 0}
        interrupted = set()
        if first < last:
            conditions, params = visit_conditions(query, first, last)
            group_limit = limit if query.group_by != "day" else 0
            group_offset = offset if query.group_by != "day" else 0
            aggregate = await aggregate_daily(cursor, conditions, params, query.group_by, group_offset, group_limit)
            await cursor.execute("""
                SELECT visit_date FROM public.visit_statistics_partial_days
                WHERE visit_date >= %s AND visit_date < %s
            """, [first, last])
            interrupted = {row["visit_date"] for row in await cursor.fetchall()}

    days = {date.fromisoformat(row["visit_date"]): row for row in aggregate["daily"]}
    trend = []
    for index in range((query.to_date - query.from_date).days):
        day = query.from_date + timedelta(days=index)
        row = days.get(day)
        if settings["enabled_date"] is None:
            coverage, reason = "not_collected", "disabled"
        elif day < settings["enabled_date"]:
            coverage, reason = "not_collected", "before_enablement"
        elif day < first:
            coverage, reason = "not_collected", "outside_retention"
        elif day >= last:
            coverage, reason = "not_collected", "pending"
        elif day in interrupted:
            coverage, reason = "partial", "interrupted"
        elif day == settings["enabled_date"] and settings["enabled_time"] != time.min:
            coverage, reason = "partial", "enabled_during_day"
        elif day == processed_date:
            coverage, reason = "partial", "pending"
        else:
            coverage, reason = "complete", None
        empty = 0 if coverage == "complete" else None
        item = serialize_metric(row["pv"] if row else empty, row["uv"] if row else empty, coverage)
        trend.append({"key": day.isoformat(), "label": day.isoformat(), "reason": reason, **item})

    coverage = summarize_coverage({row["coverage"] for row in trend})
    measured = [row for row in trend if row["pv"] is not None]
    totals = serialize_metric(
        sum(row["pv"] for row in measured) if measured else None,
        sum(row["uv"] for row in measured) if measured and all(row["uv"] is not None for row in measured) else None,
        coverage,
    )
    if query.group_by == "day":
        items = trend[offset:offset + limit] if limit is not None else trend
        total = len(trend)
    else:
        items = [
            {"key": row["key"], "label": row["label"] or row["key"],
             **serialize_metric(row["pv"], row["uv"], coverage)}
            for row in aggregate["items"]
        ]
        total = aggregate["total"]

    return {
        "as_of": settings["as_of"], "enabled_at": settings["enabled_at"],
        "processed_through_at": settings["processed_through_at"],
        "retention_start": settings["coverage_start"], "timezone": TIMEZONE,
        "from_date": query.from_date, "to_date": query.to_date, "brand_name": brand_name,
        "coverage": coverage, "totals": totals, "trend": trend, "items": items, "total": total,
    }


ENTITY_OPTIONS = {
    "model": """
        SELECT m.id::text AS value, m.brand_model ||
            COALESCE('（' || NULLIF(regexp_replace(m.factory_model, '^[[:space:]　]+|[[:space:]　]+$', '', 'g'), '') || '）', '')
            || ' · ' || b.internal_name AS label, m.brand_id, m.id AS model_id
        FROM public.product_models m JOIN public.brand_workspaces b ON b.id = m.brand_id
    """,
    "batch": """
        SELECT b.id::text AS value, b.batch_code || ' · ' || m.brand_model || ' · ' || w.internal_name AS label,
            b.brand_id, m.id AS model_id
        FROM public.production_batches b JOIN public.model_variants v ON v.id = b.variant_id
        JOIN public.product_models m ON m.id = v.model_id JOIN public.brand_workspaces w ON w.id = b.brand_id
    """,
    "qr": """
        SELECT 'model:' || q.id::text AS value, m.brand_model || ' · ' || right(q.token, 8) || ' · ' || w.internal_name AS label,
            q.brand_id, q.model_id
        FROM public.model_qr_codes q JOIN public.product_models m ON m.id = q.model_id
        JOIN public.brand_workspaces w ON w.id = q.brand_id
        UNION ALL
        SELECT 'batch:' || b.id::text AS value, b.batch_code || ' · ' || right(b.id::text, 8) || ' · ' || w.internal_name AS label,
            b.brand_id, v.model_id
        FROM public.production_batches b JOIN public.model_variants v ON v.id = b.variant_id
        JOIN public.brand_workspaces w ON w.id = b.brand_id
        WHERE EXISTS (SELECT 1 FROM public.batch_routes r WHERE r.batch_id = b.id)
           OR EXISTS (SELECT 1 FROM public.legacy_qr_routes r WHERE r.batch_id = b.id)
    """,
}


async def visit_options(connection, query: VisitOptions):
    entity = ENTITY_OPTIONS.get(query.kind)
    if entity:
        candidates = sql.SQL(entity)
        params = []
    else:
        candidates = sql.SQL("""
            SELECT {field} AS value, {field} AS label, brand_id, model_id
            FROM public.public_visit_daily WHERE visit_date >= %s AND visit_date < %s
            UNION ALL
            SELECT {field} AS value, {field} AS label, brand_id, model_id
            FROM public.public_visit_details WHERE visit_date >= %s AND visit_date < %s AND {window}
        """).format(field=sql.Identifier(query.kind), window=DETAIL_WINDOW)
        params = [query.from_date, query.to_date, query.from_date, query.to_date]
    clauses = ["value IS NOT NULL"]
    for field in ("brand_id", "model_id"):
        value = getattr(query, field)
        if value is not None:
            clauses.append(f"{field} = %s")
            params.append(value)
    if query.q:
        clauses.append("(strpos(lower(label), lower(%s)) > 0 OR strpos(value, %s) > 0)")
        params.extend([query.q, query.q])
    statement = sql.SQL("""
        SELECT DISTINCT value, label FROM ({candidates}) v
        WHERE {conditions} ORDER BY label, value LIMIT %s
    """).format(candidates=candidates, conditions=sql.SQL(" AND ").join(map(sql.SQL, clauses)))
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(statement, [*params, 300 if query.kind == "region" else 40])
        return await cursor.fetchall()
