from datetime import datetime, timezone
from uuid import uuid4

import psycopg
from app.modules.auth.notice_delivery import harvest
from test_staff_authentication import database_dsn, run


def test_drill(database_dsn):
    async def check():
        async with await psycopg.AsyncConnection.connect(database_dsn,autocommit=True) as db:
            now=datetime.now(timezone.utc).isoformat()
            bot=uuid4()
            await db.execute("""INSERT INTO notification_bots(id,name,endpoint,fingerprint,suffix,enabled,topics)
                VALUES (%s,'fixture','fixture','drill','0000',true,ARRAY['alert','recovery'])""",(bot,))
            await db.execute("""
                INSERT INTO background_jobs(kind,payload,state,finished_at)
                VALUES ('model_qr.publish','{"qr_id":"A"}','failed',now()),
                       ('translate','{"subject_id":"B","locale":"de"}','failed',now())""")
            await db.execute("""INSERT INTO background_jobs(kind,payload,available_at)
                    VALUES ('stuck','{}',now()-interval '20 minutes')""")
            report=dict(records=[dict(id="drill",start=now,end=now,status="failed",stage="上传",
                                       drill=dict(at=now,status="failed"))])
            watch=dict(timestamp=datetime.now(timezone.utc).timestamp(),events=[
                dict(topic="alert",title="宿主机直发",id="drill",at=now,body="测试",direct=[str(bot)],published=True)])
            for _ in range(2):
                await harvest(db,report,watch)
            counts=await (await db.execute("SELECT topic,count(*) FROM notifications GROUP BY topic")).fetchall()
            assert dict(counts)=={"alert":6}
            assert (await (await db.execute("SELECT count(*) FROM notification_outbox")).fetchone())[0]==5
            await db.execute("UPDATE background_jobs SET state='succeeded', finished_at=now()")
            report["records"][0].update(status="success",drill=dict(at=now,status="success"))
            for _ in range(2):
                await harvest(db,report,watch)
            counts=await (await db.execute("SELECT topic,count(*) FROM notifications GROUP BY topic")).fetchall()
            assert dict(counts)=={"alert":6,"recovery":5}
    run(check())
