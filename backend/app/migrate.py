import hashlib
import sys
from pathlib import Path

import psycopg

from app.config import get_migration_url


MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION_LOCK = 708213001


def migrate(dsn: str, directory: Path = MIGRATIONS) -> list[str]:
    files = sorted(directory.glob("*.sql"))
    if not files:
        raise RuntimeError("找不到数据库迁移文件")
    applied = []
    with psycopg.connect(dsn, connect_timeout=5, application_name="pbdmps-migrate") as connection:
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
        connection.execute("""
            CREATE TABLE IF NOT EXISTS public.pbdmps_migrations (
                name text PRIMARY KEY,
                sha256 text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        history = dict(connection.execute("SELECT name, sha256 FROM public.pbdmps_migrations"))
        if history.keys() - {file.name for file in files}:
            raise RuntimeError("数据库包含当前程序未识别的迁移，请检查部署版本")
        for file in files:
            sql = file.read_text(encoding="utf-8")
            digest = hashlib.sha256(sql.encode("utf-8")).hexdigest()
            if file.name in history:
                if digest != history[file.name]:
                    raise RuntimeError(f"已应用的迁移文件内容发生变化：{file.name}")
                continue
            connection.execute(sql)
            connection.execute(
                "INSERT INTO public.pbdmps_migrations (name, sha256) VALUES (%s, %s)",
                (file.name, digest),
            )
            applied.append(file.name)
    return applied


def main() -> int:
    try:
        applied = migrate(get_migration_url())
    except psycopg.Error as error:
        print(f"数据库迁移失败，请检查连接、权限及数据库结构（{error.sqlstate or type(error).__name__}）", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as error:
        print(f"数据库迁移失败：{error}", file=sys.stderr)
        return 1
    print("数据库已就绪，本次应用迁移 " + str(len(applied)) + " 项")
    return 0


if __name__ == "__main__":
    sys.exit(main())
