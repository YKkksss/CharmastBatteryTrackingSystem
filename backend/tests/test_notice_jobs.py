from datetime import datetime, timedelta, timezone
from uuid import uuid4

from psycopg.types.json import Jsonb

from app.modules.auth.notice_checks import inspect_events
from app.modules.auth.notice_delivery import emit
from app.modules.auth.notice_jobs import job_message
from test_brand_configuration import brand_client
from test_staff_authentication import database_dsn, run


def test_translation_failure_redacts_unknown_error():
    row = dict(id=uuid4(), kind="translation.scan", scope="template", finished_at=datetime.now(timezone.utc),
               state="failed", last_error="private exception text", brand="https://secret.example", model=None,
               batch=None, template="默认模板", version=None, source_locale="zh-CN", locale="cs", attempts=3)
    title, body = job_message(row)
    assert title == "翻译任务失败"
    assert all(field in body for field in ["品牌管理", "默认模板", "zh-CN", "cs", str(row["id"]), "额度"])
    assert "private" not in body and "secret" not in body


def test_publication_job_failure_and_recovery(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            async with client._transport.app.state.database.pool.connection() as conn, conn.transaction():
                start = datetime.now(timezone.utc)
                end = start + timedelta(minutes=14, seconds=2)
                qr_id = str(uuid4())
                payload = Jsonb({"qr_id": qr_id, "version": 2, "approved": {
                    "identity": {"brand_name": "orfeika", "model": "K14E"}, "qr_token": "private-token",
                }})
                failure = Jsonb({"verification": {"resource": {"kind": "page"}, "http_status": 200,
                                                   "fallback": "previous"}})
                insert = """
                    INSERT INTO background_jobs(id,kind,payload,state,attempts,finished_at,result,last_error)
                    VALUES (%s,'model_qr.publish',%s,%s,1,%s,%s,%s)
                """
                failed, duplicate, restored = uuid4(), uuid4(), uuid4()
                for uid, at in [(failed, start), (duplicate, start + timedelta(seconds=3))]:
                    await conn.execute(insert, (uid, payload, "failed", at, failure, "PUBLICATION_ONLINE_CONTENT_MISMATCH"))
                await inspect_events(conn, emit, start, end, None)
                await conn.execute(insert, (restored, payload, "succeeded", end, Jsonb({"status": "verified"}), None))
                await inspect_events(conn, emit, start, end, None)
                await inspect_events(conn, emit, start, end, None)
                rows = await (await conn.execute(
                    "SELECT topic,body FROM notifications WHERE body LIKE %s ORDER BY topic", ("%K14E%",)
                )).fetchall()
                assert len(rows) == 2
                alert, recovered = rows
                assert alert[0] == "alert" and recovered[0] == "recovery"
                assert all(x in alert[1] for x in [str(failed), "默认页", "200", "上一公开版", "代理缓存"])
                assert all(x in recovered[1] for x in [str(failed), str(restored), "14 分 2 秒", "通过线上访问校验"])
                for _, body in rows:
                    assert all(x in body for x in ["orfeika", "第 2 版", "PUBLICATION_ONLINE_CONTENT_MISMATCH"])
                    assert "private-token" not in body and str(duplicate) not in body

    run(check())
