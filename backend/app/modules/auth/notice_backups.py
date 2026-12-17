from datetime import datetime, timedelta

from app.modules.auth.notice_format import details, safe_label, time_text


TIERS = {"3h": "每 3 小时", "daily": "每日", "monthly": "每月", "yearly": "每年"}
GUIDANCE = {
    "数据库和页面采集": "检查数据库导出权限、已发布快照可读性和临时磁盘空间。",
    "归档加密": "检查归档加密工具、公钥配置和剩余磁盘空间。",
    "上传及回读": "检查对象存储的网络、读写权限及回读校验结果。",
    "上传": "检查对象存储连接与上传权限。",
    "任务中断": "检查备份服务退出记录和服务器重启时间。",
}


def backup_fields(record):
    tiers = "、".join(TIERS[t] for t in record.get("tiers", []) if t in TIERS)
    return (
        ("备份编号", safe_label(record["id"])),
        ("触发方式", "手动" if record.get("manual") else "定时"),
        ("备份周期", tiers), ("开始时间", time_text(record.get("start"))),
        ("结束时间", time_text(record.get("end"))),
    )


async def inspect_backups(conn, emit, incident, since, now, backup):
    records = (backup or {}).get("records", [])
    if not records:
        return
    last = next((e for e in records if e["status"] == "success"), None)
    for entry in records:
        drill = entry.get("drill")
        if drill and datetime.fromisoformat(drill["at"]) >= since and drill["status"] in ("failed", "success"):
            failed = drill["status"] == "failed"
            body = details(
                "系统设置 / 数据备份 / 恢复演练",
                "隔离环境未能完成备份恢复验证。" if failed else "这份备份已重新通过隔离恢复验证。",
                "尚不能确认此备份可用于恢复，不代表线上数据已损坏。" if failed else "本次演练未替换生产数据。",
                "保留上一份已验证备份，检查下载、解密和还原日志后重新演练。" if failed else "核对演练记录并归档结果。",
                ("备份编号", safe_label(entry["id"])), ("演练时间", time_text(drill["at"])),
                ("演练周期", TIERS.get(drill.get("tier"))),
            )
            await incident(conn, emit, "drill:"+entry["id"], failed, "备份恢复演练失败", body, drill["at"],
                           recovery_label="备份恢复演练已通过")
        if entry["status"] == "failed" and datetime.fromisoformat(entry.get("end", entry["start"])) >= since:
            stage = entry.get("stage")
            guide = GUIDANCE.get(stage, "检查备份任务日志。")
            await emit(conn, "backup:"+entry["id"], "alert", "数据库与扫码页备份失败", details(
                "系统设置 / 数据备份", "本次数据库与扫码页备份未完成全部校验。",
                "不能将本次任务作为已验证的恢复点，不代表当前线上数据已丢失。",
                guide + "在备份历史按编号核对，排除异常后补做备份。",
                ("失败阶段", stage if stage in GUIDANCE else "未识别，详见备份历史"), *backup_fields(entry),
            ))
    stale = not last or now - datetime.fromisoformat(last["start"]) > timedelta(minutes=195)
    previous = await (await conn.execute("""
        SELECT topic,source,created_at FROM notifications WHERE source LIKE 'backup:%%'
        ORDER BY created_at DESC,source DESC LIMIT 1
    """)).fetchone()
    if stale and (not previous or previous[0] != "alert"):
        await emit(conn, "backup:late:"+(last or records[-1])["id"], "alert", "备份超时", details(
            "系统设置 / 数据备份", "最近一次成功备份的开始时间距今已超过 3 小时 15 分钟。" if last else "当前备份记录中没有成功备份。",
            "故障发生时可能缺少近期恢复点。", "检查定时器、备份进程和存储空间，核对备份历史后补做备份。",
            ("最近成功编号", safe_label(last["id"]) if last else None),
            ("最近成功时间", time_text(last.get("end") or last["start"]) if last else None),
            ("最新任务编号", safe_label(records[0]["id"])),
        ))
    elif not stale and records[0]["status"] == "success" and previous and previous[0] == "alert":
        await emit(conn, "backup:ok:"+last["id"], "recovery", "备份恢复正常", details(
            "系统设置 / 数据备份", "最近一次数据库与扫码页备份已成功完成。",
            "已生成新的可用备份；恢复演练结果单独记录。", "核对备份历史中的回读结果和下一次定时执行时间。",
            *backup_fields(last), ("上次告警时间", time_text(previous[2])),
            ("上次失败编号", safe_label(previous[1].split(":")[-1]) if not previous[1].startswith("backup:late:") else None),
        ))
