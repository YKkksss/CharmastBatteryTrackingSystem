import asyncio
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from http.client import HTTPSConnection
from pathlib import Path
from secrets import token_bytes

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.modules.auth.ses import SYSTEM_NAME
from app.modules.auth.notice_checks import incident, inspect_events

PATTERN = re.compile(r"https://open\.feishu\.cn/open-apis/bot/v2/hook/[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")
ZONE = timezone(timedelta(hours=8))
REVIEWS = {
    "management_request_submit": "管理操作", "batch_review_submit": "批次资料",
    "brand_scan_template_submit": "品牌模板", "model_qr_submit": "扫码页",
    "model_qr_withdraw_submit": "扫码页撤回",
}
DECISIONS = {
    "management_request_approve": "management_request_submit",
    "management_request_reject": "management_request_submit",
    "batch_review_approve": "batch_review_submit", "batch_review_return": "batch_review_submit",
    **{f"{base}_{suffix}": f"{base}_submit" for base in ("brand_scan_template", "model_qr", "model_qr_withdraw")
       for suffix in ("approved", "returned")},
}
HEALTH = {"file_public_availability": "公开页或附件访问", "file_capacity_alert": "文件库容量"}
SECURITY = {"member_access_update": "成员权限或状态已修改", "member_permissions_update": "成员权限已修改",
            "member_password_reset": "成员密码已重置", "platform_update": "系统设置已更新"}


def cipher(root):
    path = root / ".notification-key"
    if not path.exists():
        root.mkdir(parents=True, exist_ok=True)
        try:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                out.write(token_bytes(32))
        except FileExistsError:
            pass
    return AESGCM(path.read_bytes())


def seal(root, bot_id, url):
    nonce = token_bytes(12)
    return nonce + cipher(root).encrypt(nonce, url.encode(), bot_id.bytes)


def send(root, bot_id, endpoint, topic, title, body, stamp):
    client = HTTPSConnection("open.feishu.cn", timeout=6)
    try:
        url = cipher(root).decrypt(endpoint[:12], endpoint[12:], bot_id.bytes).decode()
        if not PATTERN.fullmatch(url):
            return "地址无效"
        color = {"alert": "red", "recovery": "green", "security": "orange"}.get(topic, "blue")
        content = f"{body}\n北京时间 · {stamp.astimezone(ZONE):%Y-%m-%d %H:%M:%S}"
        data = {"msg_type": "interactive", "card": {
            "header": {"template": color, "title": {"tag": "plain_text", "content": f"【{SYSTEM_NAME}】{title}"}},
            "elements": [{"tag": "div", "text": {"tag": "plain_text", "content": content}}],
        }}
        client.request("POST", url.removeprefix("https://open.feishu.cn"), json.dumps(data).encode(),
                       {"Content-Type": "application/json"})
        with client.getresponse() as response:
            if response.status != 200:
                return f"HTTP {response.status}"
            result = json.loads(response.read(16384))
            code = result.get("code", result.get("StatusCode"))
            if type(code) is not int:
                return "无法确认飞书响应"
            return "" if code == 0 else f"飞书拒绝 · {code}"
    except OSError:
        return "连接失败或超时"
    except Exception:
        return "密钥或响应异常"
    finally:
        client.close()


async def emit(conn, source, topic, title, body, recipient=None, external=True, delivered=()):
    row = await (await conn.execute("""
        INSERT INTO notifications(source,topic,title,body,recipient)
        VALUES (%s,%s,%s,%s,%s) ON CONFLICT(source) DO NOTHING RETURNING id
    """, (source, topic, title, body, recipient))).fetchone()
    if row and external:
        await conn.execute("""
            INSERT INTO notification_outbox(bot_id,bot_name,notice_id,topic,title)
            SELECT id,name,%s,%s,%s FROM notification_bots WHERE enabled AND %s=ANY(topics)
              AND NOT (id=ANY(%s::uuid[]))
        """, (row[0], topic, title, topic, list(delivered)))


async def harvest(conn, backup, watch=None):
    async with conn.transaction():
        row = await (await conn.execute("""
            SELECT started,greatest(started,checked-interval '5 minutes'),now()
            FROM notification_clock FOR UPDATE SKIP LOCKED
        """)).fetchone()
        if not row:
            return
        started, since, now = row
        actions = [*REVIEWS, *DECISIONS, *HEALTH, *SECURITY,"member_create","member_register","password_change","bind_email"]
        events = await (await conn.execute("""
            SELECT a.id,a.action,a.outcome,a.object_kind,a.object_id,a.occurred_at,b.internal_name,
                a.actor_id,coalesce(a.changes->'after'->>'role',u.role)
            FROM audit_events a LEFT JOIN brand_workspaces b ON a.brand_id=b.id
            LEFT JOIN app_users u ON u.id=a.actor_id
            WHERE occurred_at >= %s AND action=ANY(%s) ORDER BY occurred_at
        """, (since, actions))).fetchall()
        for uid, action, outcome, kind, target, at, brand, actor_id, role in events:
            ref = (brand or "平台") + " · " + str(target)[:12]
            if action in HEALTH:
                failed = outcome == "failure"
                await emit(conn, str(uid), "alert" if failed else "recovery",
                           HEALTH[action] + ("异常" if failed else "恢复正常"), ref)
            elif outcome in ("failure", "failed"):
                continue
            elif action in REVIEWS:
                await emit(conn, str(uid), "review", REVIEWS[action] + "待审核", ref + " · 请前往审核中心查看")
            elif action in SECURITY:
                await emit(conn, str(uid), "security", SECURITY[action], "详情见业务操作日志")
            elif action in ("member_create","member_register") and role=="admin":
                await emit(conn,str(uid),"security","新增管理员账号","请核对成员角色管理及操作日志")
            elif action in ("password_change","bind_email") and actor_id:
                await emit(conn,str(uid),"security","您的密码已更新" if action=="password_change" else "您的绑定邮箱已变更",
                           "如非本人操作，请立即联系管理员。",actor_id,False)
            elif action in DECISIONS:
                original = DECISIONS[action]
                actor = await (await conn.execute("""
                    SELECT actor_id FROM audit_events WHERE object_kind=%s AND object_id=%s
                    AND action=%s AND occurred_at<=%s ORDER BY occurred_at DESC LIMIT 1
                """, (kind, target, original, at))).fetchone()
                if actor and actor[0]:
                    state = "已退回" if "return" in action or "reject" in action else "审核通过"
                    await emit(conn, str(uid), "result", REVIEWS[original] + state, ref, actor[0], False)
        await inspect_events(conn,emit,since,now,backup)
        if watch:
            pending = {"watch:"+event["id"]:event for event in watch.get("events",[]) if event.get("published")}
            if pending:
                for source, in await (await conn.execute(
                    "SELECT source FROM notifications WHERE source=ANY(%s)", (list(pending),)
                )).fetchall():
                    pending.pop(source)
                for source, event in pending.items():
                    await emit(conn,source,event["topic"],event["title"],
                               event["at"]+" · "+event["body"],delivered=event["direct"])
            await incident(conn,emit,"watch-stale",now.timestamp()-watch["timestamp"]>600,
                           "独立巡检心跳中断","监控定时器心跳检查",watch["timestamp"])
        if backup and backup.get("records"):
            records = backup["records"]
            for entry in records:
                if entry["status"] == "failed" and datetime.fromisoformat(entry.get("end", entry["start"])) >= since:
                    await emit(conn, "backup:"+entry["id"], "alert", "数据库与扫码页备份失败",
                               entry["id"] + " · " + entry["stage"])
            last = next((e for e in records if e["status"] == "success"), None)
            stale = not last or now - datetime.fromisoformat(last["start"]) > timedelta(minutes=195)
            backup_incident = await (await conn.execute("""
                SELECT topic FROM notifications WHERE source LIKE 'backup:%%' ORDER BY created_at DESC LIMIT 1
            """)).fetchone()
            if stale and (not backup_incident or backup_incident[0] != "alert"):
                await emit(conn, "backup:late:"+(last or records[-1])["id"], "alert",
                           "备份超时", "超过 3 小时 15 分钟没有成功备份")
            elif not stale and records[0]["status"] == "success" and backup_incident and backup_incident[0] == "alert":
                await emit(conn, "backup:ok:"+last["id"], "recovery", "备份恢复正常", last["id"])
        await conn.execute("UPDATE notification_clock SET checked=%s", (now,))


async def deliver(pool, root):
    async with pool.connection() as conn, conn.transaction():
        row = await (await conn.execute("""
            SELECT o.id,b.id,b.endpoint,o.topic,o.title,coalesce(n.body,'飞书机器人连接测试'),o.created_at,o.attempts
            FROM notification_outbox o JOIN notification_bots b ON b.id=o.bot_id
            LEFT JOIN notifications n ON n.id=o.notice_id
            WHERE o.state='queued' AND o.next_at<=now() AND b.enabled
            ORDER BY o.next_at LIMIT 1 FOR UPDATE OF b,o SKIP LOCKED
        """)).fetchone()
        if not row:
            return
        error = await asyncio.to_thread(send, root, *row[1:-1])
        attempts = row[-1]+1
        state = "sent" if not error else "failed" if attempts >= 3 or row[3] == "test" else "queued"
        await conn.execute("""
            UPDATE notification_outbox SET attempts=%s,state=%s,detail=%s,next_at=now()+%s WHERE id=%s
        """, (attempts, state, error, timedelta(seconds=30*attempts), row[0]))
        if state == "failed":
            await emit(conn, "delivery:"+str(row[0]), "alert", "飞书投递失败",
                       error + " · 请检查第三方消息发送记录", external=False)


async def run_notices(pool, root):
    path = Path("/run/pbdmps-backup/read/history.json")
    while True:
        try:
            try:
                backup = json.loads(path.read_text()) if path.exists() else None
            except (ValueError, OSError):
                backup = None
            watch_path=path.with_name("watch.json")
            try:
                watch=json.loads(watch_path.read_text()) if watch_path.exists() else None
            except (ValueError,OSError):
                watch=None
            async with pool.connection() as conn:
                await harvest(conn, backup, watch)
        except Exception as exc:
            logging.warning("消息采集失败 %s", type(exc).__name__)
        for _ in range(5):
            try:
                await asyncio.gather(*(deliver(pool, root) for _ in range(3)))
            except Exception as exc:
                logging.warning("消息投递异常 %s", type(exc).__name__)
            await asyncio.sleep(3)
