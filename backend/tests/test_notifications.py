from dataclasses import replace
from uuid import uuid4

import httpx
from app.config import read_settings
from app.modules.auth import notice_delivery as d
from test_brand_configuration import brand_client
from test_staff_authentication import ORIGIN, TEST_DATABASE, database_dsn, run


def test_notifications(database_dsn, monkeypatch, tmp_path):
    path = "/api/v1/notifications"
    bots = path + "/bots"
    sent = []
    monkeypatch.setattr("app.main.run_notices", lambda *args: idle())

    async def idle():
        return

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
