from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.errors import ApiError
from app.modules.auth.member_routes import Admin
from app.modules.auth.notice_delivery import PATTERN, seal
from app.modules.auth.permissions import lock_permissions
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import auth_connection, require_staff
from app.responses import success

router = APIRouter(prefix="/api/v1/notifications", tags=["消息中心"])
Staff = Annotated[StaffSession, Depends(require_staff)]
Topic = Literal["alert", "recovery", "security", "review"]
SCOPE = "(n.recipient=%s OR (n.recipient IS NULL AND %s))"


class Bot(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=40)
    url: SecretStr | None = None
    topics: list[Topic] = Field(min_length=1, max_length=4)
    enabled: bool
    version: int = 0


@router.get("")
async def inbox(request: Request, session: Staff, page: int = Query(1, ge=1, le=100000),
                topic: Literal["all","alert","review","result","security","recovery"]="all", unread: bool=False):
    args = (session.user_id, session.user_id, session.role == "admin")
    async with auth_connection(request) as conn, conn.cursor(row_factory=dict_row) as cur:
        base = f""" FROM notifications n LEFT JOIN notification_reads r
            ON r.notice_id=n.id AND r.user_id=%s WHERE {SCOPE}"""
        await cur.execute("SELECT count(*) AS unread"+base+" AND r.user_id IS NULL", args)
        counts = await cur.fetchone()
        if unread:
            base += " AND r.user_id IS NULL"
        if topic != "all":
            base += " AND n.topic=%s"
            args += (topic,)
        await cur.execute("SELECT count(*) AS total"+base, args)
        total = await cur.fetchone()
        await cur.execute("SELECT n.id,n.title,n.body,n.created_at,n.topic,r.user_id IS NOT NULL AS seen"+
                          base+" ORDER BY n.created_at DESC,n.id DESC LIMIT 12 OFFSET %s", (*args, (page-1)*12))
        return success(request, {**counts, **total, "items": await cur.fetchall()})


@router.post("/read")
async def mark_read(request: Request, session: Staff, notice_id: UUID | None = None):
    async with auth_connection(request) as conn, conn.transaction():
        await lock_permissions(conn, session)
        await conn.execute(f"""
            INSERT INTO notification_reads(user_id,notice_id)
            SELECT %s,id FROM notifications n WHERE {SCOPE} AND (%s::uuid IS NULL OR id=%s)
            ON CONFLICT DO NOTHING
        """, (session.user_id, session.user_id, session.role=="admin", notice_id, notice_id))
    return success(request, True)


@router.get("/bots")
async def settings(request: Request, session: Admin):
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
async def configure(request: Request, session: Admin, body: Bot, bot_id: UUID | None = None):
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
async def operate(request: Request, session: Admin, bot_id: UUID, version: int, action: Literal["test","remove"]):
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
