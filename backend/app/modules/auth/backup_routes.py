import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.errors import ApiError
from app.modules.auth.member_routes import SettingsAdmin
from app.modules.auth.permissions import lock_permissions
from app.modules.auth.routes import auth_connection
from app.modules.auth.ses import mailbox
from app.responses import success

router = APIRouter(prefix="/api/v1/system/backups", tags=["系统设置"])
ROOT = Path("/run/pbdmps-backup")
INBOX = ROOT / "inbox"
ZONE = timezone(timedelta(hours=8))


class Notification(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def validate(cls, value):
        return mailbox(value) if value else ""


def read_status():
    path = ROOT / "read/history.json"
    if not path.exists():
        return {"enabled": False}
    data = json.loads(path.read_text())
    address = INBOX / "email"
    now = datetime.now(ZONE)
    records = data["records"]
    latest = next((r for r in records if r["status"] == "success"), None)
    return {
        **data, "enabled": True,
        "next": now.replace(hour=now.hour // 3 * 3, minute=0, second=0, microsecond=0) + timedelta(hours=3),
        "email": address.read_text() if address.exists() else "",
        "pending": (INBOX / "request").exists(),
        "overdue": not latest or now - datetime.fromisoformat(latest["start"]) > timedelta(minutes=195),
    }


@router.get("")
async def history(request: Request, session: SettingsAdmin):
    return success(request, read_status())


async def change(request, session, notification=None):
    async with auth_connection(request) as conn, conn.transaction():
        await lock_permissions(conn, session)
        await conn.execute("SELECT pg_advisory_xact_lock(784028112)")
        data = read_status()
        if not data["enabled"]:
            raise ApiError(503, "BACKUP_DISABLED", "当前环境未配置备份服务。")
        if notification is None:
            now = datetime.now(ZONE)
            if data["pending"] or any(
                r["status"] == "running" or
                (r["manual"] and now - datetime.fromisoformat(r["start"]) < timedelta(minutes=5))
                for r in data["records"]
            ):
                raise ApiError(409, "BACKUP_BUSY", "任务正在执行或距上次手动备份不足五分钟。")
            action = "backup_request"
        else:
            action = "backup_notification"
        await conn.execute("""
            INSERT INTO audit_events
            (actor_id,actor_kind,actor_snapshot,object_kind,object_id,action,outcome,changes,correlation_id)
            VALUES (%s,'employee',%s,'platform_settings','backup',%s,'success','{}',%s)
        """, (session.user_id, session.display_name, action, UUID(request.state.request_id)))
        if notification is None:
            (INBOX / "request").touch(exist_ok=False)
        else:
            tmp = INBOX / str(uuid4())
            tmp.write_text(notification.email)
            tmp.replace(INBOX / "email")
    return success(request, read_status())


@router.post("")
async def trigger(request: Request, session: SettingsAdmin):
    return await change(request, session)


@router.put("/notification")
async def notify(request: Request, body: Notification, session: SettingsAdmin):
    return await change(request, session, body)
