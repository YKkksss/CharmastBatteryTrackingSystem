import json
import ssl
import sys
import time
from http.client import HTTPException, HTTPSConnection
from secrets import token_hex

import psycopg
from app.config import get_settings
from app.modules.catalog.publication_store import ModelQrReleaseRoute, ReleaseRoute
from app.modules.files.cos import cos_client
from app.modules.files.health import check_sample, published_file_samples


def rejects_unknown_candidate(target, tls):
    host, path = target["host"], target["path"]
    route = ModelQrReleaseRoute(host, path, target["token"]) if target["kind"] == "model_qr" else ReleaseRoute(host, path)
    connection = HTTPSConnection(host, port=443, context=tls, timeout=10)
    try:
        connection.request("GET", route.page_path(), headers={
            "User-Agent": "pbdmps-publication-verifier",
            "Accept-Encoding": "identity",
            "Cache-Control": "no-cache",
            "X-Pbdmps-Release-Verify": token_hex(32),
        })
        with connection.getresponse() as response:
            return response.status == 404
    except (OSError, HTTPException):
        return False
    finally:
        connection.close()


cfg = get_settings()
if sys.argv[1] == "cos":
    if cfg.cos:
        cos_client(cfg.cos).head_bucket(Bucket=cfg.cos.bucket)
    print("ok")
else:
    with psycopg.connect(cfg.database_url, connect_timeout=5) as conn:
        targets = published_file_samples(conn, full=True)
    tls = ssl.create_default_context()
    result = {"pages": len(targets), "files": 0, "errors": []}
    checked_routes = set()
    for target in targets:
        checked = check_sample(target, cfg.publication_root, port=443, tls=tls, deadline=time.monotonic()+90, full=True)
        result["files"] += checked.get("checked_files", 0)
        sample = str(target["object_id"])[:12]
        key = target["host"], target["kind"]
        if "error" in checked:
            result["errors"].append(sample)
        elif key not in checked_routes:
            checked_routes.add(key)
            if not rejects_unknown_candidate(target, tls):
                result["errors"].append("candidate:" + sample)
        time.sleep(0.1)
    print(json.dumps(result))
