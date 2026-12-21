from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
from app.config import read_settings
from app.modules.auth import notice_delivery as d
from app.modules.auth.notice_format import safe_label
from app.modules.files.quota import GB, notify_growth
from login_helpers import password_login
from test_brand_configuration import brand_client
from test_file_library import config
from test_model_qr_review_cancel import prepare, submit
from test_staff_authentication import ORIGIN, TEST_DATABASE, database_dsn, run


PATH = "/api/v1/notifications"


def test_feishu_card_and_sensitive_labels():
    stamp = datetime(2026, 12, 17, 8, 52, 20, tzinfo=timezone.utc)
    body = d.details("扫码页", "默认页校验失败", "上一版仍可用", "请检查发布记录", ("型号", "K14E"))
    for topic, color in (("alert", "red"), ("recovery", "green"), ("security", "orange"), ("review", "blue")):
        card = d.notification_card(topic, "测试", body, stamp)["card"]
        assert card["header"]["template"] == color
        assert d.SYSTEM_NAME in card["header"]["title"]["content"]
        assert "型号 · K14E" in card["elements"][0]["text"]["content"]
        assert "处理建议" in card["elements"][1]["text"]["content"]
        assert "2026-12-17 16:52:20" in card["elements"][-1]["elements"][0]["content"]
    for text in ("hello@example.org", "https://secret.example", "Token:abc", "AccessKeyId=foo", "a"*32):
        assert safe_label(text) == "已隐藏"


def test_storage_growth_details(monkeypatch):
    emit = AsyncMock()
    monkeypatch.setattr(d, "emit", emit)
    run(notify_growth(None, 99 * GB, 101 * GB))
    emit.assert_awaited_once()
    body = emit.await_args.args[-1]
    assert all(field in body for field in ("文件库", "99.00 GB", "101.00 GB", "不代表", "查看额度"))


async def idle(*args):
    return


async def messages(client, **params):
    response = await client.get(PATH, params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_cancelled_scan_page_notices(database_dsn, tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr("app.main.run_notices", idle)
    monkeypatch.setattr(d, "send", lambda *args: sent.append(args[5]) or "")

    async def check():
        cfg = replace(config(tmp_path), publication_review_required=True)
        async with brand_client(database_dsn, settings=cfg) as (admin, user_id):
            path, code, headers, _ = await prepare(admin, database_dsn)
            pool = admin._transport.app.state.database.pool
            async with pool.connection() as conn:
                await conn.execute("""
                    INSERT INTO notification_bots(name,endpoint,fingerprint,suffix,enabled,topics)
                    VALUES ('test','fixture','fixture','0000',true,ARRAY['review'])
                """)
            first = await submit(admin, path, headers)
            assert (await admin.post(f"{path}/reviews/cancel", headers=headers, json=first)).status_code == 200
            async with pool.connection() as conn:
                await d.harvest(conn, None)
                result, = await (await conn.execute("""
                    SELECT title,body,recipient FROM notifications WHERE topic IN ('review','result')
                """)).fetchall()
                assert result[0] == "扫码页审核申请已撤销" and str(result[2]) == str(user_id)
                assert "撤销人" in result[1] and "审核通过" not in result[1]
                assert first["expected_review_id"] in result[1]
                assert not await (await conn.execute("SELECT 1 FROM notification_outbox")).fetchone()
            log = await admin.get("/api/v1/audit-events", params={"action": "model_qr_cancelled", "object_id": code["id"]})
            event, = log.json()["data"]["items"]
            assert event["review"]["stage"] == "cancelled" and event["review"]["submitted_name"]
            second = await submit(admin, path, headers)
            async with pool.connection() as conn:
                await d.harvest(conn, None)
            assert (await admin.post(f"{path}/reviews/cancel", headers=headers, json=second)).status_code == 200
            await d.deliver(pool, tmp_path)
            assert not sent
            third = await submit(admin, path, headers)
            async with pool.connection() as conn:
                assert (await (await conn.execute("SELECT state FROM notification_outbox")).fetchone())[0] == "cancelled"
                await d.harvest(conn, None)
            await d.deliver(pool, tmp_path)
            assert len(sent) == 1 and third["expected_review_id"] in sent[0]

    run(check())


def test_notifications(database_dsn, monkeypatch, tmp_path):
    path = PATH
    bots = path + "/bots"
    sent = []
    monkeypatch.setattr("app.main.run_notices", idle)

    def send(root, uid, encrypted, *args):
        sent.append(d.cipher(root).decrypt(encrypted[:12], encrypted[12:], uid.bytes).decode())
        return "连接失败" if sent[-1] == urls[0] else ""

    monkeypatch.setattr(d, "send", send)
    urls = ["https://open.feishu.cn/open-apis/bot/v2/hook/" + str(uuid4()) for _ in range(3)]

    async def check():
        cfg = replace(read_settings({"DATABASE_URL": TEST_DATABASE}), file_root=tmp_path)
        async with brand_client(database_dsn, settings=cfg) as (owner, user_id):
            pool = owner._transport.app.state.database.pool
            async with httpx.AsyncClient(transport=owner._transport, base_url=ORIGIN) as guest:
                assert (await guest.get(bots)).status_code == 401
            body = dict(name="测试", topics=["alert"], enabled=True, url="https://example.com")
            assert (await owner.put(bots, json=body)).status_code == 400
            for i,url in enumerate(urls):
                body.update(name=str(i), url=url, enabled=i!=2)
                assert (await owner.put(bots, json=body)).status_code == 200
            assert (await owner.put(bots, json=body)).status_code == 409
            response = await owner.get(bots)
            assert all(url not in response.text for url in urls)
            async with pool.connection() as conn:
                await d.harvest(conn, None)
                for _ in range(2):
                    await d.emit(conn,"id","alert","异常","详情")
                await d.emit(conn,"private","result","结果","详情",uuid4(),False)
            await d.deliver(pool,tmp_path)
            await d.deliver(pool,tmp_path)
            assert sorted(sent)==sorted(urls[:2])
            status = (await owner.get(bots)).json()["data"]
            assert {log["state"] for log in status["logs"]}=={"sent","queued"}
            bot = status["bots"][0]
            update = dict(name=bot["name"],version=1,enabled=False,topics=["alert"])
            assert (await owner.put(bots+"?bot_id="+bot["id"],json=update)).status_code==200
            assert (await owner.put(bots+"?bot_id="+bot["id"],json=update)).status_code==409
            assert (await owner.get(path)).json()["data"]["unread"]==1
            assert (await owner.post(path+"/read")).status_code==200
            assert not (await owner.get(path)).json()["data"]["unread"]
            assert (await owner.post(bots+"/"+bot["id"]+"/remove?version=2")).status_code==200
    run(check())


def test_inbox_filters_and_legacy_queries(database_dsn, monkeypatch):
    monkeypatch.setattr("app.main.run_notices", idle)

    async def check():
        async with brand_client(database_dsn) as (client, user_id):
            async with client._transport.app.state.database.pool.connection() as conn:
                await conn.execute("""
                    INSERT INTO notifications(source,topic,title,body,recipient,created_at) VALUES
                    ('before','security','账号','昨天',NULL,'2026-12-15 15:59:59.999999+00'),
                    ('first','review','ABC 待审核','进度 10%%',NULL,'2026-12-15 16:00+00'),
                    ('last','result','已通过','型号 abc',%s,'2026-12-16 15:59:59.999999+00'),
                    ('after','security','账号','明天',NULL,'2026-12-16 16:00+00')
                """, (user_id,))
            day = dict(start_date="2026-12-16", end_date="2026-12-16")
            page = await messages(client, **day, page_size=1)
            assert (page["total"], page["unread"]) == (2, 4)
            result, = page["items"]
            assert (result["topic"], result["category"], result["recipient_scope"]) == ("result", "review", "personal")
            review, = (await messages(client, **day, page_size=1, page=2))["items"]
            assert (review["topic"], review["recipient_scope"]) == ("review", "admin")
            assert (await messages(client, page=3, page_size=1, **day)) == {"total": 2, "unread": 4, "items": []}
            assert (await messages(client, category="review", q=" aBc "))["items"] == [result, review]
            assert (await messages(client, topic="result", unread=True))["items"] == [result]
            assert (await messages(client, q="%"))["items"] == [review]
            assert (await messages(client, q="' OR 1=1"))["total"] == 0
            assert (await client.post(PATH + "/read", params={"notice_id": result["id"]})).status_code == 200
            read = await messages(client, read_state="read")
            assert read["items"] == [dict(result, seen=True)]
            assert read["unread"] == 3
            assert (await messages(client, read_state="unread", **day))["items"] == [review]
            for params in (dict(page_size=0), dict(page_size=101), dict(category="result"),
                           dict(start_date="2026-12-17", end_date="2026-12-16"), dict(q="\x00")):
                assert (await client.get(PATH, params=params)).status_code == 422

    run(check())


def test_inbox_matches_incidents_across_pages_and_recurring_failures(database_dsn, monkeypatch):
    monkeypatch.setattr("app.main.run_notices", idle)

    async def check():
        async with brand_client(database_dsn) as (client, _):
            async with client._transport.app.state.database.pool.connection() as conn:
                failed, recovered, again = uuid4(), uuid4(), uuid4()
                await conn.execute("""
                    INSERT INTO background_jobs(id,kind,payload,state,finished_at) VALUES
                        (%s,'translate','{"subject_id":"B","locale":"de"}','failed',now()),
                        (%s,'translate','{"subject_id":"B","locale":"de"}','succeeded',now()+interval '1 second'),
                        (%s,'translate','{"subject_id":"B","locale":"de"}','failed',now()+interval '2 seconds')
                """, (failed, recovered, again))
                await d.harvest(conn, None)
                await d.incident(conn, d.emit, "queue", True, "队列积压", "待处理", 1)
                await d.emit(conn, "watch:1", "alert", "异常", "巡检")
                await d.emit(conn, "watch:2", "recovery", "恢复", "巡检")
            tasks = await messages(client, category="business")
            assert tasks["total"] == 3
            assert {item["topic"] for item in tasks["items"]} == {"alert", "recovery"}
            for uid, expected in ((failed, "recovered"), (recovered, "recovered"), (again, "active")):
                item, = (await messages(client, q=str(uid), page_size=1))["items"]
                assert item["incident_status"] == expected
                assert "source" not in item
            assert (await messages(client, topic="alert"))["total"] == 4
            assert (await messages(client, category="recovery"))["total"] == 1
            assert (await client.post(PATH + "/read")).status_code == 200
            alerts = await messages(client, category="alert", read_state="read")
            assert {item["title"]: item["incident_status"] for item in alerts["items"]} == {
                "队列积压": "active", "异常": None,
            }
            assert all(item["incident_status"] is None for item in (await messages(client, q="巡检"))["items"])

    run(check())


def test_batch_reads_respect_recipient_and_role(database_dsn, monkeypatch):
    monkeypatch.setattr("app.main.run_notices", idle)

    async def check():
        async with brand_client(database_dsn) as (owner, owner_id):
            credentials = dict(username="editor", password="test-" + uuid4().hex[:20])
            member = (await owner.post("/api/v1/team/users", json=credentials)).json()["data"]
            pool = owner._transport.app.state.database.pool
            async with pool.connection() as conn:
                await d.emit(conn, "alert", "alert", "管理员消息", "广播")
                await d.emit(conn, "result", "result", "个人结果", "仅本人", owner_id, False)
                await d.emit(conn, "security", "security", "账号通知", "仅编辑", member["id"], False)
            admin_items = (await messages(owner))["items"]
            assert len(admin_items) == 2
            async with httpx.AsyncClient(transport=owner._transport, base_url=ORIGIN) as editor:
                csrf = "/api/v1/auth/csrf"
                token = (await editor.get(csrf)).json()["data"]["csrf_token"]
                login = await password_login(editor, headers={"Origin": ORIGIN, "X-CSRF-Token": token}, json=credentials)
                assert login.status_code == 200
                token = (await editor.get(csrf)).json()["data"]["csrf_token"]
                editor.headers.update({"Origin": ORIGIN, "X-CSRF-Token": token})
                personal, = (await messages(editor))["items"]
                assert (personal["title"], personal["recipient_scope"]) == ("账号通知", "personal")
                ids = [item["id"] for item in admin_items] + [personal["id"], personal["id"], str(uuid4())]
                batch = PATH + "/read-batch"
                for invalid in ([], ["invalid"], [personal["id"]] * 101):
                    assert (await editor.post(batch, json={"ids": invalid})).status_code == 422
                for _ in range(2):
                    assert (await editor.post(batch, json={"ids": ids})).status_code == 200
                assert (await messages(editor))["unread"] == 0
                assert (await messages(owner))["unread"] == 2
                assert (await owner.post(batch, json={"ids": ids})).status_code == 200
                assert (await messages(owner))["unread"] == 0
                async with pool.connection() as conn:
                    assert (await (await conn.execute("SELECT count(*) FROM notification_reads")).fetchone())[0] == 3

    run(check())
