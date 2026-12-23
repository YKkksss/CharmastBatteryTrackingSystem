from datetime import date
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from app.errors import ApiError
from app.modules.auth.member_routes import SettingsAdmin
from app.modules.auth.notice_delivery import PATTERN, seal
from app.modules.auth.permissions import is_admin, lock_permissions, require_page
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import auth_connection
from app.responses import success

router = APIRouter(prefix="/api/v1/notifications", tags=["消息中心"])
Staff = Annotated[StaffSession, Depends(require_page("page.messages"))]
Topic = Literal["alert", "recovery", "security", "review"]
SCOPE = "(n.recipient=%s OR (n.recipient IS NULL AND %s))"
CATEGORY = """CASE
    WHEN n.topic IN ('review','result') THEN 'review'
    WHEN n.topic IN ('alert','recovery')
      AND n.source ~ '^incident:[0-9a-f]{64}:[0-9]+[.][0-9]{6}:[0-9a-f-]{36}:(alert|recovery)$' THEN 'business'
    ELSE n.topic END"""


class InboxQuery(BaseModel):
    page: int = Field(default=1, ge=1, le=100000)
    page_size: int = Field(default=12, ge=1, le=100)
    topic: Literal["all", "alert", "review", "result", "security", "recovery"] = "all"
    category: Literal["all", "alert", "review", "business", "security", "recovery"] = "all"
    unread: bool = False
    read_state: Literal["all", "unread", "read"] = "all"
    q: str = Field(default="", max_length=120, pattern=r"^[^\x00]*$")
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def validate_filters(self):
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("开始日期不能晚于结束日期")
        if self.unread and self.read_state == "read":
            raise ValueError("不能同时筛选已读和未读消息")
        return self


class ReadBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[UUID] = Field(min_length=1, max_length=100)


class Bot(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=40)
    url: SecretStr | None = None
    topics: list[Topic] = Field(min_length=1, max_length=4)
    enabled: bool
    version: int = 0


def inbox_filters(query: InboxQuery):
    predicates, params = [], []
    if query.unread or query.read_state == "unread":
        predicates.append("r.user_id IS NULL")
    elif query.read_state == "read":
        predicates.append("r.user_id IS NOT NULL")
    if query.topic != "all":
        predicates.append("n.topic=%s")
        params.append(query.topic)
    if query.category != "all":
        predicates.append(f"{CATEGORY}=%s")
        params.append(query.category)
    if keyword := query.q.strip():
        predicates.append("(position(lower(%s) IN lower(n.title))>0 OR position(lower(%s) IN lower(n.body))>0)")
        params.extend([keyword, keyword])
    if query.start_date:
        predicates.append("n.created_at >= %s::timestamp AT TIME ZONE 'Asia/Shanghai'")
        params.append(query.start_date)
    if query.end_date:
        predicates.append("n.created_at < (%s::date+1)::timestamp AT TIME ZONE 'Asia/Shanghai'")
        params.append(query.end_date)
    return " AND ".join(predicates) or "TRUE", params


@router.get("")
async def inbox(request: Request, session: Staff, query: Annotated[InboxQuery, Query()]):
    filters, params = inbox_filters(query)
    scope = (session.user_id, session.user_id, is_admin(session.role))
    base = f"""FROM notifications n LEFT JOIN notification_reads r
        ON r.notice_id=n.id AND r.user_id=%s WHERE {SCOPE}"""
    async with auth_connection(request) as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(f"""
            SELECT count(*) FILTER (WHERE r.user_id IS NULL) AS unread,
                   count(*) FILTER (WHERE {filters}) AS total
            {base}
        """, (*params, *scope))
        counts = await cur.fetchone()
        await cur.execute(f"""
            WITH page AS (
                SELECT n.id,n.title,n.body,n.created_at,n.topic,n.source,r.user_id IS NOT NULL AS seen,
                    {CATEGORY} AS category,
                    CASE WHEN n.recipient IS NULL THEN 'admin' ELSE 'personal' END AS recipient_scope,
                    CASE WHEN n.recipient IS NULL AND n.topic IN ('alert','recovery')
                        AND n.source ~ ('^incident:[0-9a-f]{{64}}:.+:' || n.topic || '$')
                        THEN left(n.source,74) END AS incident_key
                {base} AND {filters}
                ORDER BY n.created_at DESC,n.id DESC LIMIT %s OFFSET %s
            ), recoveries AS (
                SELECT DISTINCT ON (left(source,74)) left(source,74) AS incident_key,created_at,source
                FROM notifications WHERE recipient IS NULL AND topic='recovery'
                    AND created_at >= (SELECT min(created_at) FROM page WHERE topic='alert' AND incident_key IS NOT NULL)
                    AND left(source,74) IN (SELECT incident_key FROM page WHERE topic='alert')
                    AND source ~ '^incident:[0-9a-f]{{64}}:.+:recovery$'
                ORDER BY left(source,74),created_at DESC,source DESC
            )
            SELECT p.id,p.title,p.body,p.created_at,p.topic,p.seen,p.category,p.recipient_scope,
                CASE WHEN p.incident_key IS NULL THEN NULL
                    WHEN p.topic='recovery' OR (r.created_at,r.source)>(p.created_at,p.source) THEN 'recovered'
                    ELSE 'active' END AS incident_status
            FROM page p LEFT JOIN recoveries r USING(incident_key)
            ORDER BY p.created_at DESC,p.id DESC
        """, (*scope, *params, query.page_size, (query.page - 1) * query.page_size))
        return success(request, {**counts, "items": await cur.fetchall()})


async def record_reads(request: Request, session: StaffSession, ids: list[UUID] | None):
    async with auth_connection(request) as conn, conn.transaction():
        await lock_permissions(conn, session)
        await conn.execute(f"""
            INSERT INTO notification_reads(user_id,notice_id)
            SELECT %s,id FROM notifications n WHERE {SCOPE} AND (%s::uuid[] IS NULL OR id=ANY(%s))
            ON CONFLICT DO NOTHING
        """, (session.user_id, session.user_id, is_admin(session.role), ids, ids))
    return success(request, True)


@router.post("/read")
async def mark_read(request: Request, session: Staff, notice_id: UUID | None = None):
    return await record_reads(request, session, [notice_id] if notice_id else None)


@router.post("/read-batch")
async def mark_batch_read(request: Request, session: Staff, body: ReadBatch):
    return await record_reads(request, session, body.ids)


@router.get("/bots")
async def settings(request: Request, session: SettingsAdmin):
    async with auth_connection(request) as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("SELECT id,name,enabled,topics,suffix,version FROM notification_bots ORDER BY name")
        bots = await cur.fetchall()
        await cur.execute("""
            SELECT id,bot_name,state,detail,created_at,title,attempts FROM notification_outbox
            ORDER BY created_at DESC LIMIT 100
        """)
        return success(request, {"bots": bots, "logs": await cur.fetchall()})


async def audit(conn, session, request, bot_id, action):
    await conn.execute("""
        INSERT INTO audit_events(actor_id,actor_kind,actor_snapshot,object_kind,object_id,action,outcome,correlation_id)
        VALUES (%s,'employee',%s,'notification_bot',%s,%s,'success',%s)
    """, (session.user_id,session.display_name,str(bot_id),"feishu_"+action,UUID(request.state.request_id)))


async def lock_bot(conn, session, bot_id, version):
    await lock_permissions(conn, session)
    row = await (await conn.execute("""
        SELECT name,enabled,endpoint,fingerprint,suffix FROM notification_bots
        WHERE id=%s AND version=%s FOR UPDATE
    """, (bot_id, version))).fetchone()
    if not row:
        raise ApiError(409, "BOT_CHANGED", "配置已变更，请刷新后重试。")
    return row


async def cancel(conn, bot_id):
    await conn.execute("""
        UPDATE notification_outbox SET state='cancelled',detail='机器人配置已变更'
        WHERE bot_id=%s AND state='queued'
    """, (bot_id,))


@router.put("/bots")
async def configure(request: Request, session: SettingsAdmin, body: Bot, bot_id: UUID | None = None):
    url = body.url.get_secret_value().strip() if body.url else ""
    if (url or not bot_id) and not PATTERN.fullmatch(url):
        raise ApiError(400,"BAD_HOOK","请输入完整的飞书群机器人 Webhook 地址。")
    if not body.name.isprintable() or "://" in body.name:
        raise ApiError(400,"BAD_NAME","请使用简短的机器人名称。")
    try:
        async with auth_connection(request) as conn, conn.transaction():
            if bot_id:
                _, _, endpoint, fingerprint, suffix = await lock_bot(conn,session,bot_id,body.version)
                await cancel(conn, bot_id)
            else:
                await lock_permissions(conn, session)
                bot_id = uuid4()
            if url:
                endpoint = seal(request.app.state.settings.file_root, bot_id, url)
                fingerprint = sha256(url.lower().encode()).hexdigest()
                suffix = url[-4:]
            await conn.execute("""
                INSERT INTO notification_bots(id,name,enabled,topics,endpoint,fingerprint,suffix)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(id) DO UPDATE SET name=excluded.name,enabled=excluded.enabled,topics=excluded.topics,
                endpoint=excluded.endpoint,fingerprint=excluded.fingerprint,suffix=excluded.suffix,
                version=notification_bots.version+1,updated_at=now()
            """, (bot_id,body.name,body.enabled,sorted(set(body.topics)),endpoint,fingerprint,suffix))
            await audit(conn,session,request,bot_id,"save")
    except UniqueViolation:
        raise ApiError(409,"BOT_EXISTS","名称或 Webhook 地址已存在。") from None
    return success(request, True)


@router.post("/bots/{bot_id}/{action}")
async def operate(request: Request, session: SettingsAdmin, bot_id: UUID, version: int, action: Literal["test","remove"]):
    async with auth_connection(request) as conn, conn.transaction():
        name, enabled, *_ = await lock_bot(conn,session,bot_id,version)
        if action=="remove":
            await cancel(conn, bot_id)
            await conn.execute("DELETE FROM notification_bots WHERE id=%s",(bot_id,))
        else:
            if not enabled:
                raise ApiError(409,"BOT_DISABLED","请先启用机器人。")
            row = await (await conn.execute("""
                INSERT INTO notification_outbox(bot_id,bot_name,topic,title)
                SELECT %s,%s,'test','消息通知测试' WHERE NOT EXISTS (
                  SELECT 1 FROM notification_outbox WHERE bot_id=%s AND topic='test'
                  AND created_at > now()-interval '60 seconds') RETURNING id
            """, (bot_id,name,bot_id))).fetchone()
            if not row:
                raise ApiError(429,"BOT_LIMIT","每分钟只能发送一次测试消息。")
        await audit(conn,session,request,bot_id,action)
    return success(request, True)
