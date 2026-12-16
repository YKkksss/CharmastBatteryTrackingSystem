import json
import ssl
import sys
import time

import psycopg
from app.config import get_settings
from app.modules.files.cos import cos_client
from app.modules.files.health import check_sample, published_file_samples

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
    for target in targets:
        checked = check_sample(target, cfg.publication_root, port=443, tls=tls, deadline=time.monotonic()+90, full=True)
        result["files"] += checked.get("checked_files", 0)
        if "error" in checked:
            result["errors"].append(str(target["object_id"])[:12])
        time.sleep(0.1)
    print(json.dumps(result))
