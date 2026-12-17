from hashlib import sha256

from app.modules.auth.notice_backups import inspect_backups
from app.modules.auth.notice_format import details, time_text
from app.modules.auth.notice_jobs import emit_job_notices


def prefix_for(key):
    return "incident:" + sha256(key.encode()).hexdigest() + ":"


async def incident(conn, emit, key, failed, label, body, event, *, topic="alert", recovery_label=None):
    prefix = prefix_for(key)
    last = await (await conn.execute("""
        SELECT topic,source,created_at,id FROM notifications WHERE source LIKE %s ORDER BY created_at DESC,source DESC LIMIT 1
    """, (prefix+"%",))).fetchone()
    if failed == bool(last and last[0] != "recovery"):
        return
    channel = topic if failed else "recovery"
    if not failed:
        body += f"\n首次告警 · {time_text(last[2])}\n原消息编号 · {last[3]}"
    title = label if failed else (recovery_label or label+" · 已恢复")
    await emit(conn, prefix+str(event)+":"+channel, channel, title, body)


async def inspect_events(conn, emit, since, now, backup):
    jobs = await (await conn.execute("""
        SELECT id,kind,state,coalesce(payload->>'qr_id',payload->>'subject_id',payload->>'confirmation_id',
            payload->>'batch_id',id::text),coalesce(payload->>'locale',''),finished_at
        FROM background_jobs WHERE finished_at >= %s AND state IN ('failed','succeeded')
          AND coalesce(result->>'status','') NOT IN ('superseded','obsolete')
          AND coalesce(result->>'obsolete','') <> 'true'
        ORDER BY finished_at,id
    """,(since,))).fetchall()
    changes = []
    for uid,kind,state,target,locale,at in jobs:
        prefix = prefix_for(f"job:{kind}:{target}:{locale}")
        changes.append((prefix, f"{at.timestamp():.6f}:{uid}", state=="failed", uid))
    if changes:
        rows = await (await conn.execute("""
            SELECT DISTINCT ON (left(source,74)) left(source,74), source, topic
            FROM notifications WHERE left(source,74)=ANY(%s)
            ORDER BY left(source,74),source DESC
        """, (list({item[0] for item in changes}),))).fetchall()
        latest = {prefix:(source,topic) for prefix,source,topic in rows}
        notices = []
        for prefix,stamp,failed,uid in changes:
            last,topic = latest.get(prefix, ("",""))
            if last >= prefix+stamp or failed == (topic=="alert"):
                continue
            channel = "alert" if failed else "recovery"
            source = prefix+stamp+":"+channel
            notices.append((source,channel,uid,last if not failed else None))
            latest[prefix] = source,channel
        if notices:
            await emit_job_notices(conn, emit, notices)
    count, oldest = await (await conn.execute("""
        SELECT count(*),min(available_at) FROM background_jobs WHERE state IN ('running','queued')
        AND available_at < now() - interval '15 minutes'
    """)).fetchone()
    await incident(conn, emit, "queue", bool(count), "后台任务超时", details(
        "后台任务队列", "有任务超过 15 分钟仍未完成。" if count else "当前没有超过 15 分钟的待处理或运行中任务。",
        "资料发布、翻译或导出结果可能延迟。" if count else "队列延迟已消除，不表示每项任务都成功。",
        "请运维检查任务进程心跳和积压，避免重复提交。" if count else "在消息中心核对是否有单项失败通知。",
        ("超时数量", count), ("最早可执行时间", time_text(oldest)),
    ), now.timestamp(), recovery_label="后台任务积压已消除")
    pending = await (await conn.execute("""
        SELECT kind,count(*),min(submitted_at) FROM (
          SELECT '管理操作' AS kind, submitted_at FROM management_change_requests WHERE state='pending'
          UNION ALL SELECT '批次资料', submitted_at FROM batch_reviews WHERE status='pending'
          UNION ALL SELECT '扫码页', submitted_at FROM model_qr_reviews WHERE status='pending'
          UNION ALL SELECT '扫码页撤回', submitted_at FROM model_qr_withdrawal_reviews WHERE status='pending'
          UNION ALL SELECT '品牌模板', submitted_at FROM brand_scan_template_reviews WHERE status='pending'
        ) r WHERE submitted_at < now()-interval '24 hours' GROUP BY kind ORDER BY kind
    """)).fetchall()
    if pending:
        await emit(conn, "overdue:"+str(int(now.timestamp()+28800)//86400), "review", "审核待办超过 24 小时", details(
            "审核中心", f"共 {sum(row[1] for row in pending)} 项申请等待审核超过 24 小时。",
            "待审核的改动尚未生效。", "请有审核资格的管理员按最早提交时间优先处理。",
            ("待办分布", "、".join(f"{name} {count} 项" for name,count,_ in pending)),
            ("最早提交时间", time_text(min(row[2] for row in pending))),
        ))
    await inspect_login_failures(conn, emit, since, now)
    codes, total = await (await conn.execute("""
        SELECT (SELECT coalesce(max(n),0) FROM (SELECT sum(attempts) AS n FROM auth_login_limits
          WHERE window_start>now()-interval '5 minutes' AND (bucket LIKE 'registration:ip:%%' OR bucket LIKE 'email:%%')
          GROUP BY bucket) b),
          (SELECT count(*) FROM login_email_cooldowns WHERE requested_at>now()-interval '5 minutes')
    """)).fetchone()
    window = str(int(now.timestamp())//900)
    if codes >= 10 or total >= 30:
        await emit(conn, "rate:code:"+window, "security", "验证码请求频率异常", details(
            "注册与邮箱验证", "最近 5 分钟认证请求频率达到提醒阈值。",
            "可能占用邮件额度并导致正常用户触发限流。", "核对开放注册安排、认证限流和邮件服务用量。",
            ("单组最高请求次数", f"{codes} 次，阈值 10 次"),
            ("登录邮箱冷却记录", f"{total} 条，阈值 30 条"),
        ))
    await inspect_backups(conn, emit, incident, since, now, backup)


async def inspect_login_failures(conn, emit, since, now):
    rows = await (await conn.execute("""
        WITH attempts AS (
            SELECT actor_id, id, occurred_at,
                   lag(occurred_at, 4) OVER recent AS first_at,
                   bool_and(action = 'login_failed') OVER recent AS consecutive
            FROM audit_events
            WHERE actor_id IS NOT NULL AND action IN ('login', 'login_failed')
              AND occurred_at BETWEEN %s::timestamptz - interval '60 seconds' AND %s
            WINDOW recent AS (PARTITION BY actor_id ORDER BY occurred_at, id ROWS BETWEEN 4 PRECEDING AND CURRENT ROW)
        )
        SELECT DISTINCT ON (actor_id) actor_id, id, first_at, occurred_at
        FROM attempts
        WHERE consecutive AND occurred_at >= %s AND occurred_at - first_at <= interval '60 seconds'
          AND NOT EXISTS (
              SELECT 1 FROM notifications n
              WHERE n.created_at >= %s::timestamptz - interval '15 minutes'
                AND n.source LIKE 'rate:login:' || attempts.actor_id::text || ':%%'
          )
        ORDER BY actor_id, occurred_at DESC, id DESC
    """, (since, now, since, now))).fetchall()
    for actor, event, first, last in rows:
        await emit(conn, f"rate:login:{actor}:{event}", "security", "账号连续登录失败", details(
            "登录安全", "同一账号在 1 分钟内连续登录失败 5 次。",
            "可能是凭据输入错误或异常尝试，不代表账号已被登录。",
            "在业务操作日志核对失败来源和后续成功登录，异常时联系账号负责人。",
            ("账号编号尾号", str(actor)[-8:]), ("首次失败", time_text(first)),
            ("触发时间", time_text(last)), ("提醒阈值", "连续 5 次 / 1 分钟"),
        ))
