import fcntl
import json
import os
import secrets
import subprocess as sp
import sys
import tarfile
import tempfile
import time
from pathlib import Path

from backup import AGE, HOME, STATE, cloud, now, object_key, save
from snapshot import digest, pages, summary


def restore(cfg, tmp, record, identity, tier):
    prefix = object_key(record, tier)
    sealed = tmp / "download.age"
    marker = tmp / "complete.json"
    for dest, suffix in [(marker, ".complete.json"), (sealed, ".tar.age")]:
        with dest.open("wb") as stream:
            cloud(cfg, "get", prefix + suffix, output=stream)
    meta = json.loads(marker.read_text())
    if meta != {k: record[k] for k in ("id", "size", "sha256", "point")} or digest(sealed) != meta["sha256"]:
        raise ValueError("密文校验失败")
    bundle = tmp / "bundle.tar"
    sp.run([AGE, "-d", "-i", "-", "-o", bundle, sealed], input=identity, check=True)
    with tarfile.open(bundle) as archive:
        for member in archive:
            if not (member.isfile() or member.isdir() or member.islnk() or member.issym()):
                raise ValueError("不支持的文件类型")
            archive.extract(member, tmp, numeric_owner=True, filter="tar")
    manifest = json.loads((tmp / "manifest.json").read_text())
    if manifest["project"] != cfg["project"] or manifest["id"] != record["id"]:
        raise ValueError("恢复点不匹配")
    if pages(tmp / "published") != manifest["pages"] or digest(tmp / "database.dump") != manifest["database"]:
        raise ValueError("页面或数据库导出不一致")
    image = sp.check_output(["docker", "inspect", "-f", "{{.Image}}", cfg["project"] + "-db-1"], text=True).strip()
    test = sp.check_output([
        "docker", "run", "--rm", "-d", "--network", "none", "--memory", "768m", "--cpus", "1",
        "--tmpfs", "/var/lib/postgresql/data:rw,nosuid,nodev,size=384m", "-e", "POSTGRES_PASSWORD", image,
    ], env={**os.environ, "POSTGRES_PASSWORD": secrets.token_hex(32)}, text=True).strip()
    try:
        for _ in range(60):
            if not sp.call(["docker", "exec", test, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
                           stdout=sp.DEVNULL):
                break
            time.sleep(0.5)
        else:
            raise TimeoutError("隔离实例未就绪")
        sp.run(["docker", "exec", test, "psql", "-U", "postgres", "-c", "CREATE ROLE pbdmps_app NOLOGIN"],
               check=True)
        with (tmp / "database.dump").open("rb") as dump:
            sp.run(["docker", "exec", "-i", test, "pg_restore", "--exit-on-error", "--create",
                    "-U", "postgres", "-d", "postgres"], stdin=dump, check=True)
        if summary(test) != manifest["tables"]:
            raise ValueError("恢复后的表数据不一致")
    finally:
        sp.run(["docker", "stop", "--time", "5", test], check=True, stdout=sp.DEVNULL)


def main():
    os.umask(0o077)
    cfg = json.loads((HOME / "config.json").read_text())
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        history = json.loads((STATE / "read/history.json").read_text())["records"]
        record = next(r for r in history if r["id"] == sys.argv[1] and r["status"] == "success")
        tier = sys.argv[2] if len(sys.argv) > 2 else "3h"
        if tier not in record["verified"]:
            raise ValueError("该恢复点没有所选归档")
        start = time.monotonic()
        result = "failed"
        try:
            with tempfile.TemporaryDirectory(dir="/run") as work:
                restore(cfg, Path(work), record, sys.stdin.buffer.read(), tier)
            result = "success"
        finally:
            record["drill"] = dict(status=result, tier=tier, at=now().isoformat(), seconds=round(time.monotonic() - start, 2))
            save(cfg, history)
            print(record["id"], record["drill"])


if __name__ == "__main__":
    main()
