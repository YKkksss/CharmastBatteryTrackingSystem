import fcntl
import json
import os
import secrets
import stat
import subprocess as sp
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from snapshot import capture, digest

HOME = Path(__file__).resolve().parent
STATE = Path("/var/lib/pbdmps-backup")
ZONE = timezone(timedelta(hours=8))
AGE = HOME / "usr/bin/age"


def now():
    return datetime.now(ZONE)


def atomic(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value))
    temp.chmod(0o644)
    temp.replace(path)


def tiers(at, history):
    names = ["3h"]
    for name, length in [("daily", 10), ("monthly", 7), ("yearly", 4)]:
        if at.hour < 3 and (name == "daily" or (at.day == 1 and (name == "monthly" or at.month == 1))):
            continue
        if not any(name in item["verified"] and item["start"][:length] == at.isoformat()[:length]
                   for item in history):
            names.append(name)
    return names


def cloud(cfg, mode, key, data=None, output=None):
    sp.run(["docker", "run", "--rm", "-i", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--memory=512m",
            "-v", f"{HOME}/cloud.py:/cloud.py:ro", "-v", cfg["credential"] + ":/cos.json:ro",
            "--entrypoint", "python", cfg["image"], "-B", "/cloud.py", mode, cfg["bucket"], key],
           input=data if data is not None else b"", stdout=output, check=True, timeout=240)


def object_key(record, tier):
    return f'backups/{tier}/{record["id"]}'


def upload(cfg, record, archive):
    meta = json.dumps({k: record[k] for k in ("id", "size", "sha256", "point")}).encode()
    for tier in record["tiers"]:
        prefix = object_key(record, tier)
        for attempt in range(4):
            try:
                cloud(cfg, "put", prefix + ".tar.age", archive.read_bytes())
                cloud(cfg, "put", prefix + ".complete.json", meta)
                record["verified"].append(tier)
                break
            except sp.SubprocessError:
                if attempt == 3:
                    raise
                time.sleep(5 * 2**attempt)


def save(cfg, history):
    atomic(STATE / "read/history.json", dict(bucket=cfg["bucket"], records=history,
                                            mail_ready=bool(cfg.get("mail"))))


def notify(cfg, record):
    if not cfg.get("mail"):
        return "未配置模板"
    try:
        mail = cfg["mail"]
        fd = os.open(STATE / "inbox/email", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd) as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 10001 or info.st_size > 254:
                return "收件地址无效"
            email = stream.read(255)
        if not email:
            return "未设置收件地址"
        payload = dict(email=email, sender=mail["sender"], template=mail["template"],
                       variables=dict(system_name=mail["system_name"], backup_id=record["id"],
                                      failed_stage=record["stage"], start_time=record["start"]))
        sp.run(["docker", "run", "--rm", "-i", "--read-only", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "-v", f"{HOME}/notify.py:/notify.py:ro",
                "-v", mail["credential"] + ":/ses.json:ro", "--entrypoint", "python",
                cfg["image"], "-B", "/notify.py"], input=json.dumps(payload).encode(),
               timeout=45, check=True)
        return "已提交邮件服务"
    except FileNotFoundError:
        return "未设置收件地址"
    except Exception:
        return "发送失败"


def execute(cfg, history, manual):
    at = now()
    for old in history:
        if old["status"] == "running":
            old.update(status="failed", stage="任务中断")
    record = dict(id=at.strftime("%Y%m%dT%H%M%S") + "-" + secrets.token_hex(5),
                  start=at.isoformat(), status="running", manual=manual,
                  tiers=["3h"] if manual else tiers(at, history), verified=[], stage="数据库和页面采集")
    history.insert(0, record)
    save(cfg, history)
    start = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(dir="/run", prefix="pbdmps-backup-") as work:
            tmp = Path(work)
            capture(cfg, tmp, record)
            record["stage"] = "归档加密"
            archive = STATE / "pending" / (record["id"] + ".tar.age")
            sp.run([AGE, "-r", cfg["recipient"], "-o", archive, tmp / "bundle.tar"], check=True)
        record.update(sha256=digest(archive), size=archive.stat().st_size, stage="上传及回读")
        save(cfg, history)
        upload(cfg, record, archive)
        archive.unlink()
        record.update(status="success", stage="回读通过")
    except Exception:
        record["status"] = "failed"
        record["notification"] = notify(cfg, record)
        raise
    finally:
        record.update(seconds=round(time.monotonic() - start, 2), end=now().isoformat())
        save(cfg, history)


def main():
    os.umask(0o077)
    cfg = json.loads((HOME / "config.json").read_text())
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = STATE / "read/history.json"
        history = json.loads(path.read_text())["records"] if path.exists() else []
        manual = "--manual" in sys.argv
        if manual:
            trigger = STATE / "inbox/request"
            if not trigger.exists():
                return
            trigger.unlink()
            if any(r["manual"] and now() - datetime.fromisoformat(r["start"]) < timedelta(minutes=5)
                   for r in history):
                return
        execute(cfg, history, manual)


if __name__ == "__main__":
    main()
