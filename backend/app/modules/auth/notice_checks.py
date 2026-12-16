from datetime import datetime
from hashlib import sha256


def prefix_for(key):
    return "incident:" + sha256(key.encode()).hexdigest() + ":"


async def incident(conn, emit, key, failed, label, body, event, *, topic="alert"):
    prefix = prefix_for(key)
    last = await (await conn.execute("""
        SELECT topic,source FROM notifications WHERE source LIKE %s ORDER BY created_at DESC,source DESC LIMIT 1
    """, (prefix+"%",))).fetchone()
    if failed == bool(last and last[0] != "recovery"):
        return
    channel = topic if failed else "recovery"
    await emit(conn, prefix+str(event)+":"+channel, channel, label if failed else label+" · 已恢复", body)


async def inspect_events(conn, emit, since, now, backup):
    jobs = await (await conn.execute("""
        SELECT id,kind,state,coalesce(payload->>'qr_id',payload->>'subject_id',payload->>'confirmation_id',
            payload->>'batch_id',id::text),coalesce(payload->>'locale',''),finished_at,coalesce(result->>'status','')
        FROM background_jobs WHERE finished_at >= %s AND state IN ('failed','succeeded')
        ORDER BY finished_at,id
    """,(since,))).fetchall()
    changes = []
    for uid,kind,state,target,locale,at,status in jobs:
        if status in ("superseded","obsolete"):
            continue
        label = "资料发布" if "publi" in kind else "翻译任务" if "translat" in kind else "后台任务"
        prefix = prefix_for(f"job:{kind}:{target}:{locale}")
        changes.append((prefix, f"{at.timestamp():.6f}:{uid}", state=="failed", label, uid))
    if changes:
        rows = await (await conn.execute("""
            SELECT DISTINCT ON (left(source,74)) left(source,74), source, topic
            FROM notifications WHERE left(source,74)=ANY(%s)
            ORDER BY left(source,74),source DESC
        """, (list({item[0] for item in changes}),))).fetchall()
        latest = {prefix:(source,topic) for prefix,source,topic in rows}
        for prefix,stamp,failed,label,uid in changes:
            last,topic = latest.get(prefix, ("",""))
            if last >= prefix+stamp or failed == (topic=="alert"):
                continue
            channel = "alert" if failed else "recovery"
            source = prefix+stamp+":"+channel
            await emit(conn,source,channel,label+("失败" if failed else "已恢复"),f"任务编号 · {uid}")
            latest[prefix] = source,channel
    stalled = await (await conn.execute("""
        SELECT count(*) FROM background_jobs WHERE state IN ('running','queued')
        AND available_at < now() - interval '15 minutes'
    """)).fetchone()
    await incident(conn,emit,"queue",bool(stalled[0]),"后台任务超时",f"超过 15 分钟未完成：{stalled[0]} 项",now.timestamp())
    pending = await (await conn.execute("""
        SELECT count(*) FROM (
          SELECT submitted_at FROM management_change_requests WHERE state='pending'
          UNION ALL SELECT submitted_at FROM batch_reviews WHERE status='pending'
          UNION ALL SELECT submitted_at FROM model_qr_reviews WHERE status='pending'
          UNION ALL SELECT submitted_at FROM model_qr_withdrawal_reviews WHERE status='pending'
          UNION ALL SELECT submitted_at FROM brand_scan_template_reviews WHERE status='pending'
        ) r WHERE submitted_at < now()-interval '24 hours'
    """)).fetchone()
    if pending[0]:
        await emit(conn,"overdue:"+str(int(now.timestamp()+28800)//86400),"review","审核待办超过 24 小时",
                   f"共 {pending[0]} 项待处理，请前往审核中心查看")
    abuse = await (await conn.execute("""
        SELECT EXISTS(SELECT 1 FROM audit_events WHERE action='login_failed'
          AND occurred_at > now()-interval '5 minutes' GROUP BY actor_id HAVING count(*)>=5),
          EXISTS(SELECT 1 FROM auth_login_limits WHERE window_start>now()-interval '5 minutes'
          AND (bucket LIKE 'registration:ip:%%' OR bucket LIKE 'email:%%') GROUP BY bucket HAVING sum(attempts)>=10)
          OR (SELECT count(*) FROM login_email_cooldowns WHERE requested_at>now()-interval '5 minutes')>=30
    """)).fetchone()
    for key,flag,title in [("login",abuse[0],"账号连续登录失败"),("code",abuse[1],"验证码请求频率异常")]:
        if flag:
            await emit(conn,f"rate:{key}:{int(now.timestamp())//900}","security",title,"请检查最近五分钟的认证活动")
    if backup:
        for record in backup.get("records",[]):
            drill = record.get("drill")
            if drill and datetime.fromisoformat(drill["at"]) >= since:
                await incident(conn,emit,"drill:"+record["id"],drill["status"]=="failed",
                               "备份恢复演练失败",record["id"],drill["at"])
