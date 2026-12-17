import json
import os
import re
import shutil
import socket
import ssl
import subprocess as sp
import sys
import time
from datetime import datetime, timedelta, timezone
from http.client import HTTPSConnection
from pathlib import Path
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = Path(__file__).resolve().parent
STATE = Path("/var/lib/pbdmps-backup")
ZONE = timezone(timedelta(hours=8))


def save(path, data, mode=0o600):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.chmod(mode)
    tmp.replace(path)


def read(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def run(*args, data=None, timeout=8):
    return sp.run(args, input=data, text=True, capture_output=True, check=True, timeout=timeout).stdout.strip()


def bot_send(cfg, bot, event):
    raw = bytes.fromhex(bot["token"])
    with os.fdopen(os.open(cfg["key"], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        key = stream.read(33)
    addr = AESGCM(key).decrypt(raw[:12], raw[12:], UUID(bot["id"]).bytes).decode()
    if not re.fullmatch(r"https://open\.feishu\.cn/open-apis/bot/v2/hook/[0-9a-fA-F-]{36}", addr):
        return False
    text = (f"【{cfg['name']}】{event['title']}\n{event['body']}\n"
            f"发送渠道 · 独立巡检备用通道\n事件编号 · {event['id']}\n北京时间 · {event['at']}")
    client = HTTPSConnection("open.feishu.cn",timeout=6)
    try:
        client.request("POST",addr.removeprefix("https://open.feishu.cn"),json.dumps({"msg_type":"text","content":{"text":text}}).encode(),
                       {"Content-Type":"application/json"})
        with client.getresponse() as response:
            result = json.loads(response.read(16384))
            return response.status == 200 and result.get("code",result.get("StatusCode")) == 0
    finally:
        client.close()


def certificate(host):
    with socket.create_connection((host,443),timeout=5) as sock:
        with ssl.create_default_context().wrap_socket(sock, server_hostname=host) as client:
            return (ssl.cert_time_to_seconds(client.getpeercert()["notAfter"])-time.time())/86400


def transition(state, label, problem, detail="", threshold=2, *, module="独立巡检", impact="", advice="", follow=""):
    previous = state["active"].get(label)
    if problem:
        state["count"][label] = state["count"].get(label,0)+1
        if state["count"][label]<threshold or label in state["active"]:
            return
    else:
        state["count"].pop(label,None)
        if not state["active"].pop(label,None):
            return
    event_id = str(uuid4())
    at = datetime.now(ZONE).strftime("%Y-%m-%d %H:%M:%S")
    body = [f"所属模块 · {module}", f"检查对象 · {label.strip()}"]
    if problem:
        state["active"][label] = {"id": event_id, "at": at}
        body.extend([
            f"情况说明 · {detail or '本次检查未通过'}",
            f"触发条件 · 连续 {threshold} 次检查未通过" if threshold > 1 else "触发条件 · 单次异常即提醒",
            f"影响范围 · {impact or '相关服务可能不可用'}",
            f"处理建议 · {advice or '请联系运维核对巡检日志。'}",
        ])
    else:
        body.extend([
            f"情况说明 · {detail or '本次检查已通过'}",
            "影响范围 · 本项检查已恢复，历史任务或受影响业务需另行确认。",
            f"处理建议 · {follow or '请核对告警期间是否有未完成的任务。'}",
        ])
        if isinstance(previous, dict):
            body.extend([f"告警时间 · {previous['at']}（北京时间）", f"关联告警 · {previous['id']}"])
    state["events"].append(dict(id=event_id,at=at,
                                topic="alert" if problem else "recovery",title=label+("异常" if problem else "已恢复"),
                                body="\n".join(body),direct=[]))


def reminder_label(label):
    if not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9 .（）()_-]{1,60}", label):
        return "运维事项"
    if re.search(r"\d{6,}|(?:\d+\.){3}\d+|[A-Za-z0-9_-]{20,}|密钥|密码|验证码|token|secret|accesskey", label, re.I):
        return "运维事项"
    return label


def reminders(cfg, state):
    today = datetime.now(ZONE).date()
    for item in cfg.get("reminders", []):
        label = item["name"]
        due = datetime.strptime(item["date"], "%Y-%m-%d").date()
        days = (due - today).days
        stage = next((d for d in (0, 1, 7, 30) if days <= d), None)
        prior = state.setdefault("reminded", {})
        if stage is None or prior.get(label) == [str(due), stage]:
            continue
        prior[label] = [str(due), stage]
        timing = f"剩余 {days} 天" if days > 0 else ("今天到期" if days == 0 else f"已过 {abs(days)} 天")
        title = reminder_label(label)
        state["events"].append(dict(id=str(uuid4()),at=datetime.now(ZONE).strftime("%Y-%m-%d %H:%M:%S"),
            topic="alert",title=title+" · 人工登记提醒",
            body=(f"所属模块 · 运维到期提醒\n登记事项 · {title}\n登记日期 · {due}（{timing}）\n"
                  "情况说明 · 此日期由人工登记，不代表供应商已停服或实际欠费。\n"
                  "处理建议 · 请负责人核对供应商控制台的续费或账单状态，处理后更新提醒日期。"),direct=[]))


def inspect_sweep(state, sweep):
    errors = sweep["errors"]
    stale = time.time() - sweep["time"] > 93600
    stamp = datetime.fromtimestamp(sweep["time"], ZONE).strftime("%Y-%m-%d %H:%M:%S")
    issues = []
    actions = []
    if stale:
        issues.append("超过 26 小时未收到新巡检结果")
        actions.append("检查每日巡检定时器和最近的执行日志")
    if "巡检程序未完成" in errors:
        issues.append("巡检程序未完成，不能据此判定页面不可访问")
        actions.append("检查后台任务进程和巡检超时记录")
    routes = [e for e in errors if e.startswith("candidate:")]
    if routes:
        issues.append(f"{len(routes)} 项候选页路由未通过隔离校验，可能导致发布失败")
        actions.append("检查反向代理是否转发发布校验请求头，核对正式页与候选页路由")
    if len(errors) > len(routes) + errors.count("巡检程序未完成"):
        issues.append("扫码页或附件访问校验未通过")
        actions.append("核对对应二维码的公开版本、域名及附件可用性")
    ids = [e.split(":")[-1] for e in errors if re.fullmatch(r"(?:candidate:)?[0-9a-f]{8}-[0-9a-f]{3}", e)]
    result = "；".join(issues) if issues else "最新巡检通过"
    detail = (f"{result}。\n最近巡检 · {stamp}（北京时间）\n"
              f"检查结果 · 页面 {sweep['pages']} 个，附件 {sweep['files']} 个，异常 {len(errors)} 项")
    if ids:
        detail += "\n对象编号前缀 · " + "、".join(ids[:5])
    transition(state, "每日二维码和附件巡检", bool(issues), detail, 1, module="扫码页与附件巡检",
               impact="无法确认相关公开资料及发布链路全部正常。",
               advice="；".join(actions + ["处理后重新执行巡检。"]),
               follow="复查原异常对象；发布曾失败的，请到审核中心确认是否需要重试。")


def inspect(cfg, state):
    project=cfg["project"]
    worker=project+"-worker-1"
    try:
        info=json.loads(run("docker","exec",project+"-db-1","psql","-XqAt","-U","postgres","-d","pbdmps","-c","""
            SELECT json_build_object('age',extract(epoch from now()-checked),
                'bots',(SELECT coalesce(json_agg(json_build_object('id',id,'token',encode(endpoint,'hex'),'topics',topics)),'[]')
                        FROM notification_bots WHERE enabled),
                'hosts',(SELECT coalesce(json_agg(host),'[]') FROM brand_domains WHERE state='verified'))
            FROM notification_clock
        """))
        save(STATE/"watch-cache.json",info["bots"])
    except Exception:
        info=None
    transition(state, "数据库或消息表连接", info is None,
               "数据库查询或机器人配置缓存更新失败。" if info is None else "数据库查询和机器人配置缓存更新成功。",
               module="数据库与消息中心", impact="业务数据读取或消息投递可能延迟，备用通知依赖最近一次成功缓存。",
               advice="检查数据库服务、消息表访问权限及巡检缓存目录可写性。",
               follow="请核对消息中心及第三方消息发送记录，确认故障期间的通知已补发。")
    try:
        code=run("curl","-ksS","--max-time","5","--resolve",cfg["host"]+":30080:127.0.0.1","-o","/dev/null",
                 "-w","%{http_code}","https://"+cfg["host"]+":30080/api/v1/notifications/bots")
    except sp.SubprocessError:
        code=""
    response = f"HTTP {code}" if re.fullmatch(r"[1-5][0-9]{2}", code) else "未获得有效响应"
    transition(state, "管理后台 API", code!="401",
               f"未登录访问受保护接口，预期 HTTP 401，实际{response}。", module="管理后台",
               impact="后台访问或身份校验可能异常，不代表消费者扫码页不可用。",
               advice="核对后台反向代理、接口服务和登录拦截规则，重点检查未登录请求是否被正确拒绝。",
               follow="未登录请求已被正确拒绝，请再使用员工账号核对登录和后台操作。")
    if info:
        transition(state, "消息采集心跳", info["age"]>120,
                   f"距上次采集 {info['age']:.0f} 秒，告警阈值为超过 120 秒。", module="消息中心",
                   impact="站内通知和飞书消息可能延迟。", advice="检查后台 API 进程、消息采集日志及数据库连接。",
                   follow="核对消息中心和第三方消息发送记录，确认积压消息已处理。")
    try:
        running=run("docker","inspect","-f","{{.State.Running}}",worker)=="true"
    except sp.SubprocessError:
        running=False
    transition(state, "后台任务进程", not running,
               "任务容器正在运行。" if running else "任务容器未运行或无法读取运行状态。", module="后台任务",
               impact="扫码页发布、翻译、导入导出等异步任务可能积压。",
               advice="检查任务容器、数据库连接及磁盘空间，确认进程退出原因后恢复服务。",
               follow="核对积压任务是否继续执行；已失败的发布任务需单独复核。")
    if running:
        try:
            result=run("docker","exec","-i",worker,"python","-B","-","cos",data=(ROOT/"probe.py").read_text(),timeout=15)
        except sp.SubprocessError:
            result=""
        transition(state, "COS 存储连接", result!="ok",
                   "存储检测已通过。" if result=="ok" else "对象存储可用性检测未通过或未在 15 秒内完成。",
                   module="文件库与对象存储", impact="文件上传、读取及引用附件的发布任务可能受影响。",
                   advice="检查存储服务状态、访问权限和网络连接，再验证文件库上传或下载。",
                   follow="请抽查受影响的文件及关联扫码页附件。")
    for name in ("pbdmps-backup.timer","pbdmps-sweep.timer"):
        try:
            live=run("systemctl","is-active",name)=="active"
        except sp.SubprocessError:
            live=False
        job = "备份" if name=="pbdmps-backup.timer" else "公开页巡检"
        transition(state, name+" 定时器", not live, "定时器已启用。" if live else "定时器未运行或无法查询状态。",
                   module=f"定时任务 · {job}", impact=f"{job}可能未按计划执行。",
                   advice=f"检查 {job} 定时器的状态和运行日志，恢复后确认下次触发时间。",
                   follow=f"确认最近一次{job}是否成功，必要时补执行。")
    disk=shutil.disk_usage("/var/lib/docker")
    transition(state, "服务器磁盘容量", disk.used/disk.total>=0.85,
               f"已用 {disk.used/disk.total:.1%}，剩余 {(disk.total-disk.used)/2**30:.1f} GiB，告警阈值 85%。",
               module="服务器存储", impact="空间耗尽可能中断数据写入、发布和备份。",
               advice="检查日志、快照和备份占用，按保留策略清理或扩容。",
               follow="继续观察磁盘增长，确认写入及备份正常。")
    for host in [cfg["peer"],*(info or {}).get("hosts",[])]:
        if not re.fullmatch(r"(service|support)\.[a-z0-9.-]+",host):
            continue
        peer=host==cfg["peer"]
        label=(cfg["other"]+" 外部访问" if peer else "品牌 HTTPS")+" · "+host+" "
        try:
            days=certificate(host)
        except Exception:
            days=None
        transition(state, label, days is None,
                   "域名连接或 TLS 证书校验失败。" if days is None else "HTTPS 连接及证书校验已通过。",
                   module="跨平台外部探测" if peer else "品牌网站访问",
                   impact="该域名可能无法通过 HTTPS 访问，需从其他网络复核。",
                   advice="检查域名解析、443 端口、反向代理和证书有效期。",
                   follow="从外部网络打开该品牌扫码页，核对页面和附件。")
        if days is not None and not peer:
            transition(state, host+" 证书续期", days<14,
                       f"证书剩余 {days:.1f} 天，少于 14 天触发提醒。", module="品牌网站证书",
                       impact="证书过期可能导致浏览器拒绝打开该域名的扫码页。",
                       advice="核对自动续期任务和证书部署记录，续期后确认线上证书已更新。",
                       follow="检查后续自动续期计划是否正常。")
    sweep=read(STATE/"sweep.json",{})
    if sweep:
        inspect_sweep(state, sweep)
    try:
        reminders(cfg, state)
    except (ValueError, KeyError, TypeError):
        transition(state, "提醒日期配置", True, "人工登记事项名称或日期格式有误。", 1,
                   module="运维到期提醒", impact="部分续费、到期提醒可能未正常发送。",
                   advice="核对提醒事项的名称及日期，日期应使用 YYYY-MM-DD 格式。")
    else:
        transition(state, "提醒日期配置", False, "人工登记提醒配置已通过检查。", module="运维到期提醒",
                   follow="核对到期事项列表和最近提醒记录，避免遗漏。")
    return not info or info["age"]>120 or code!="401"


def publish(cfg,state,emergency):
    bots=read(STATE/"watch-cache.json",[]) if emergency else []
    for event in state["events"]:
        if event.get("published") or not emergency:
            continue
        for bot in bots:
            if event["topic"] not in bot["topics"] or bot["id"] in event["direct"]:
                continue
            try:
                if bot_send(cfg,bot,event):
                    event["direct"].append(bot["id"])
            except Exception:
                print("独立投递未确认",event["id"])
    if not emergency:
        for event in state["events"]:
            event["published"]=True
    state["events"]=state["events"][-500:]
    state["timestamp"]=time.time()
    save(STATE/"read/watch.json",state,0o644)


def sweep(cfg):
    worker=cfg["project"]+"-worker-1"
    try:
        result=json.loads(run("docker","exec","-i",worker,"python","-B","-","full",
                              data=(ROOT/"probe.py").read_text(), timeout=7200))
    except Exception:
        result=dict(pages=0,files=0,errors=["巡检程序未完成"])
    result["time"]=time.time()
    save(STATE/"sweep.json",result)
    print(result["pages"],result["files"],len(result["errors"]))


if __name__=="__main__":
    os.umask(0o077)
    config=read(ROOT/"config.json",{})
    if sys.argv[1]=="sweep":
        sweep(config)
    else:
        state=read(STATE/"read/watch.json",dict(count={},active={},events=[]))
        publish(config,state,inspect(config,state))
