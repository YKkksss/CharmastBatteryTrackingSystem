import asyncio
import json
import logging
import os
import re
from datetime import timedelta
from http.client import HTTPSConnection
from pathlib import Path
from secrets import token_bytes

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.modules.auth.notice_audit import inspect_audit
from app.modules.auth.notice_checks import incident, inspect_events
from app.modules.auth.notice_format import details, safe_label, time_text
from app.modules.auth.ses import SYSTEM_NAME

PATTERN = re.compile(r"https://open\.feishu\.cn/open-apis/bot/v2/hook/[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")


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


def notification_card(topic, title, body, stamp):
    color = {"alert": "red", "recovery": "green", "security": "orange"}.get(topic, "blue")
    head, sep, tail = body.partition("\n影响范围 · ")
    blocks = [head]
    if sep:
        blocks.append("影响范围 · " + tail)
    elements = [{"tag": "div", "text": {"tag": "plain_text", "content": block}} for block in blocks if block]
    elements += [
        {"tag": "hr"},
        {"tag": "note", "elements": [{"tag": "plain_text", "content": f"通知时间 · {time_text(stamp)}（北京时间）"}]},
    ]
    return {"msg_type": "interactive", "card": {
        "header": {"template": color, "title": {"tag": "plain_text", "content": f"【{SYSTEM_NAME}】{title}"}},
        "elements": elements,
    }}


def send(root, bot_id, endpoint, topic, title, body, stamp):
    client = HTTPSConnection("open.feishu.cn", timeout=6)
    try:
        url = cipher(root).decrypt(endpoint[:12], endpoint[12:], bot_id.bytes).decode()
        if not PATTERN.fullmatch(url):
            return "地址无效"
        data = notification_card(topic, title, body, stamp)
        client.request("POST", url.removeprefix("https://open.feishu.cn"), json.dumps(data, ensure_ascii=False).encode(),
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
        await inspect_audit(conn, emit, since)
        await inspect_events(conn,emit,since,now,backup)
        if watch:
            pending = {"watch:"+event["id"]:event for event in watch.get("events",[]) if event.get("published")}
            if pending:
                for source, in await (await conn.execute(
                    "SELECT source FROM notifications WHERE source=ANY(%s)", (list(pending),)
                )).fetchall():
                    pending.pop(source)
                for source, event in pending.items():
                    text = event["body"]
                    if "所属模块 · " not in text:
                        text = details("运行巡检", safe_label(text) or event["title"], "详见对应监控项。",
                                       "请运维核对巡检记录和当前服务状态。")
                    await emit(conn, source, event["topic"], event["title"],
                               f"{text}\n事件时间 · {time_text(event['at'])}\n事件编号 · {event['id']}",
                               delivered=event["direct"])
            stale = now.timestamp() - watch["timestamp"] > 600
            await incident(conn, emit, "watch-stale", stale, "独立巡检心跳中断", details(
                "运行巡检 / 监控定时器", "独立巡检超过 10 分钟未更新。" if stale else "已重新收到独立巡检心跳。",
                "主机异常可能无法及时通知。" if stale else "监控已恢复上报，具体服务状态请核对巡检记录。",
                "请运维检查巡检定时器、服务日志与共享目录权限。" if stale else "核对中断期间有无遗漏的告警。",
                ("最近心跳", time_text(watch["timestamp"])),
            ), watch["timestamp"], recovery_label="独立巡检心跳已恢复")
        await conn.execute("UPDATE notification_clock SET checked=%s", (now,))


async def deliver(pool, root):
    async with pool.connection() as conn, conn.transaction():
        row = await (await conn.execute("""
            SELECT o.id,b.id,b.endpoint,o.topic,o.title,n.body,o.created_at,o.attempts,b.name,n.id
            FROM notification_outbox o JOIN notification_bots b ON b.id=o.bot_id
            LEFT JOIN notifications n ON n.id=o.notice_id
            WHERE o.state='queued' AND o.next_at<=now() AND b.enabled
            ORDER BY o.next_at LIMIT 1 FOR UPDATE OF b,o SKIP LOCKED
        """)).fetchone()
        if not row:
            return
        outbox_id, bot_id, endpoint, topic, title, body, created, retries, bot_name, notice_id = row
        if topic == "review" and notice_id:
            cancelled = await (await conn.execute("""
                SELECT 1 FROM notifications n JOIN audit_events a
                  ON a.id=CASE WHEN pg_input_is_valid(n.source,'uuid') THEN n.source::uuid END
                JOIN model_qr_reviews r ON r.id=(a.changes->>'review_id')::uuid
                WHERE n.id=%s AND a.action='model_qr_submit' AND r.status='cancelled'
            """, (notice_id,))).fetchone()
            if cancelled:
                await conn.execute("""
                    UPDATE notification_outbox SET state='cancelled',detail='扫码页审核申请已撤销' WHERE id=%s
                """, (outbox_id,))
                return
        if topic == "test":
            body = details("系统设置 / 第三方消息发送", "管理员发起了飞书机器人连通性测试。",
                           "仅测试当前机器人，不代表发生业务故障。", "请核对群组、平台名称及订阅范围。",
                           ("机器人", safe_label(bot_name)), ("测试编号", outbox_id))
        elif notice_id:
            body += f"\n消息编号 · {notice_id}"
        error = await asyncio.to_thread(send, root, bot_id, endpoint, topic, title, body, created)
        attempts = retries + 1
        state = "sent" if not error else "failed" if attempts >= 3 or topic == "test" else "queued"
        await conn.execute("""
            UPDATE notification_outbox SET attempts=%s,state=%s,detail=%s,next_at=now()+%s WHERE id=%s
        """, (attempts, state, error, timedelta(seconds=30*attempts), row[0]))
        if state == "failed":
            await emit(conn, "delivery:"+str(row[0]), "alert", "飞书投递失败",
                       details("系统设置 / 第三方消息发送", f"机器人投递未确认成功：{error}。",
                               "该机器人所在群可能未收到通知，不影响原业务处理。",
                               "请检查机器人是否启用、群安全设置及发送记录。",
                               ("机器人", safe_label(bot_name)), ("原消息", safe_label(title)),
                               ("尝试次数", attempts), ("投递编号", outbox_id), ("原消息编号", notice_id)),
                       external=False)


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
