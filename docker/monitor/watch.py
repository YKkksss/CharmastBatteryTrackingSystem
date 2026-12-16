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
    text = f"【{cfg['name']}】{event['title']}\n{event['body']}\n{event['at']} UTC+8"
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


def transition(state, label, problem, detail="", threshold=2):
    if problem:
        state["count"][label] = state["count"].get(label,0)+1
        if state["count"][label]<threshold or label in state["active"]:
            return
        state["active"][label]=True
    else:
        state["count"].pop(label,None)
        if not state["active"].pop(label,None):
            return
    state["events"].append(dict(id=str(uuid4()),at=datetime.now(ZONE).strftime("%Y-%m-%d %H:%M:%S"),
                                topic="alert" if problem else "recovery",title=label+("异常" if problem else "已恢复"),
                                body=detail or "独立运行监测",direct=[]))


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
        state["events"].append(dict(id=str(uuid4()),at=datetime.now(ZONE).strftime("%Y-%m-%d %H:%M:%S"),
            topic="alert",title=label+" · 人工登记提醒",body=f"登记日期：{due}，请核实续费或账单状态",direct=[]))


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
    transition(state,"数据库或消息表连接",info is None)
    try:
        code=run("curl","-ksS","--max-time","5","--resolve",cfg["host"]+":30080:127.0.0.1","-o","/dev/null",
                 "-w","%{http_code}","https://"+cfg["host"]+":30080/api/v1/notifications/bots")
    except sp.SubprocessError:
        code=""
    transition(state,"管理后台 API",code!="401")
    if info:
        transition(state,"消息采集心跳",info["age"]>120)
    try:
        running=run("docker","inspect","-f","{{.State.Running}}",worker)=="true"
    except sp.SubprocessError:
        running=False
    transition(state,"后台任务进程",not running)
    if running:
        try:
            result=run("docker","exec","-i",worker,"python","-B","-","cos",data=(ROOT/"probe.py").read_text(),timeout=15)
        except sp.SubprocessError:
            result=""
        transition(state,"COS 存储连接",result!="ok")
    for name in ("pbdmps-backup.timer","pbdmps-sweep.timer"):
        try:
            live=run("systemctl","is-active",name)=="active"
        except sp.SubprocessError:
            live=False
        transition(state,name+" 定时器",not live)
    disk=shutil.disk_usage("/var/lib/docker")
    transition(state,"服务器磁盘容量",disk.used/disk.total>=0.85,f"已用 {disk.used/disk.total:.1%}")
    for host in [cfg["peer"],*(info or {}).get("hosts",[])]:
        if not re.fullmatch(r"(service|support)\.[a-z0-9.-]+",host):
            continue
        peer=host==cfg["peer"]
        label=(cfg["other"]+" 外部访问" if peer else "品牌 HTTPS")+" · "+host+" "
        try:
            days=certificate(host)
        except Exception:
            transition(state,label,True,"请检查服务器、域名解析及证书")
        else:
            transition(state,label,False)
            if not peer:
                transition(state,host+" 证书续期",days<14,f"剩余 {days:.1f} 天")
    sweep=read(STATE/"sweep.json",{})
    if sweep:
        transition(state,"每日二维码和附件巡检",bool(sweep["errors"]) or time.time()-sweep["time"]>93600,
                   f"检查 {sweep['pages']} 个页面，{sweep['files']} 个附件，异常标识："+", ".join(sweep["errors"][:5]),1)
    try:
        reminders(cfg, state)
    except (ValueError, KeyError, TypeError):
        transition(state,"提醒日期配置",True,threshold=1)
    else:
        transition(state,"提醒日期配置",False)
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
