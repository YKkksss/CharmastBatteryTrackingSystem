import hashlib
import json
import os
import re
import subprocess as sp
import tarfile
from pathlib import Path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pages(root):
    result = {}
    for path in sorted(root.rglob("*")):
        key = str(path.relative_to(root))
        stat = path.lstat()
        if path.is_symlink():
            link = os.readlink(path)
            if os.path.isabs(link) or not path.resolve(strict=True).is_relative_to(root):
                raise ValueError("无效的发布链接")
            value = "link:" + link
        elif path.is_file():
            value = digest(path)
        elif path.is_dir():
            value = "dir"
        else:
            raise ValueError("未知文件类型")
        result[key] = [value, stat.st_uid, stat.st_gid, stat.st_mode]
    return result


def sql(db, statement):
    return sp.check_output(psql(db), input=statement.encode()).decode().strip()


def psql(db):
    return ["docker", "exec", "-i", db, "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
            "-U", "postgres", "-d", "pbdmps"]


def summary(db, snapshot=None):
    start = "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\n"
    if snapshot:
        start += f"SET TRANSACTION SNAPSHOT '{snapshot}';\n"
    tables = sql(db, start + """
        SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename;
    """).splitlines()
    if not tables or not all(re.fullmatch("[a-z_][a-z_0-9]*", t) for t in tables):
        raise ValueError("无法核验数据表")
    checks = [f"""
        SELECT json_build_array('{table}', count(*),
        encode(sha256(convert_to(coalesce(string_agg(h,'' ORDER BY h COLLATE "C"),''),'UTF8')),'hex'))
        FROM (SELECT encode(sha256(convert_to(t::text,'UTF8')),'hex') AS h
              FROM ONLY public."{table}" t) s;
    """ for table in tables]
    rows = sql(db, start + """
        SET timezone='UTC'; SET datestyle='ISO, YMD'; SET intervalstyle='postgres';
        SET bytea_output='hex';
    """ + "\n".join(checks)).splitlines()
    if len(rows) != len(tables):
        raise ValueError("数据表核验不完整")
    return [json.loads(row) for row in rows]


def capture(cfg, tmp, record):
    db = cfg["project"] + "-db-1"
    root = Path(cfg["pages"]).resolve(strict=True)
    baseline = pages(root)
    with sp.Popen(psql(db), stdin=sp.PIPE, stdout=sp.PIPE, text=True) as proc:
        proc.stdin.write("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\n"
                         "SELECT pg_export_snapshot(), transaction_timestamp();\n")
        proc.stdin.flush()
        token, stamp = proc.stdout.readline().strip().split("|")
        if not re.fullmatch("[0-9A-F-]+", token):
            raise ValueError("快照创建失败")
        record["point"] = stamp
        dump = tmp / "database.dump"
        with dump.open("wb") as stream:
            sp.run(["docker", "exec", db, "pg_dump", "-U", "postgres", "-Fc", "--create",
                    "--large-objects", "--lock-wait-timeout=5s", "--snapshot", token, "pbdmps"],
                   stdout=stream, check=True, timeout=900)
        tables = summary(db, token)
        proc.stdin.close()
    with dump.open("rb") as stream:
        sp.run(["docker", "exec", "-i", db, "pg_restore", "--list"],
               stdin=stream, stdout=sp.DEVNULL, check=True)
    record.update(tables=len(tables), rows=sum(t[1] for t in tables),
                  pages=sum(v[0] != "dir" for v in baseline.values()))
    manifest = tmp / "manifest.json"
    manifest.write_text(json.dumps(dict(id=record["id"], project=cfg["project"], point=stamp,
                                        database=digest(dump), tables=tables, pages=baseline)))
    with tarfile.open(tmp / "bundle.tar", "w") as bundle:
        bundle.add(dump, "database.dump")
        bundle.add(manifest, "manifest.json")
        bundle.add(root, "published")
    if baseline != pages(root):
        raise ValueError("采集过程中发布目录发生变化")
