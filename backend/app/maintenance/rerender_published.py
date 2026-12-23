import argparse
import json
import sys
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from app.config import get_settings
from app.modules.catalog.published_snapshot import build_rerender_plan, rerender_published_release
from app.modules.catalog.publication_store import ModelQrReleaseRoute, PublicationError


QUERY = """
SELECT q.id, q.host, q.path, q.token, q.published_release_id, j.payload
FROM public.model_qr_codes q
JOIN public.background_jobs j ON j.id = q.published_release_id
WHERE q.deleted_at IS NULL
  AND q.published_release_id IS NOT NULL
  AND j.kind = 'model_qr.publish'
  AND j.state = 'succeeded'
  AND j.result->>'status' = 'verified'
ORDER BY q.id
"""


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="仅重渲染当前已发布的扫码页静态文件")
    result.add_argument("--apply", action="store_true", help="实际替换 HTML 和 manifest；默认只检查")
    result.add_argument("--limit", type=int, default=0, help="最多处理多少页，0 表示全部")
    return result


def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    root = settings.publication_root
    if not root.is_dir():
        print(json.dumps({"status": "error", "error": "PUBLICATION_STORAGE_UNAVAILABLE"}, ensure_ascii=False))
        return 2
    summary = {"mode": "apply" if args.apply else "dry-run", "total": 0, "processed": 0, "skipped": 0, "errors": []}
    with psycopg.connect(settings.database_url, row_factory=dict_row) as connection:
        connection.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        with connection.transaction():
            rows = connection.execute(QUERY).fetchall()
            if args.limit > 0:
                rows = rows[:args.limit]
            summary["total"] = len(rows)
            for row in rows:
                release_id = UUID(str(row["published_release_id"]))
                route = ModelQrReleaseRoute(row["host"], row["path"], row["token"])
                release = route.releases(root) / release_id.hex
                try:
                    approved = dict(row["payload"]["approved"])
                    approved["qr_token"] = row["token"]
                    if args.apply:
                        rerender_published_release(root, route, release, approved)
                    else:
                        build_rerender_plan(root, route, release, approved)
                    summary["processed"] += 1
                except (KeyError, TypeError, ValueError, OSError, PublicationError) as error:
                    summary["skipped"] += 1
                    summary["errors"].append({"qr_id": str(row["id"]), "code": getattr(error, "code", type(error).__name__)})
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 1 if summary["errors"] else 0


def main() -> int:
    try:
        return run(parser().parse_args())
    except (OSError, psycopg.Error, RuntimeError, ValueError) as error:
        print(json.dumps({"status": "error", "error": type(error).__name__}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
