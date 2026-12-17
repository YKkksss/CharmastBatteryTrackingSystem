from datetime import datetime, timedelta, timezone
from uuid import uuid4

import psycopg

from app.modules.auth.bootstrap import bootstrap_administrator
from app.modules.auth.notice_checks import inspect_login_failures
from app.modules.auth.notice_delivery import emit
from test_staff_authentication import database_dsn, run


def test_consecutive_login_failure_alerts(database_dsn):
    users = [bootstrap_administrator(database_dsn, f"staff{i}", "测试员工", "t-" + uuid4().hex[:24]) for i in range(2)]

    async def check():
        async with await psycopg.AsyncConnection.connect(database_dsn) as conn:
            now = datetime.now(timezone.utc)
            start = now - timedelta(seconds=95)

            async def record(user, seconds, success=False):
                await conn.execute("""
                    INSERT INTO audit_events(actor_id,actor_kind,actor_snapshot,object_kind,object_id,
                                             action,outcome,correlation_id,occurred_at)
                    VALUES (%s,'employee','测试员工','staff_request','test',%s,%s,%s,%s)
                """, (user, "login" if success else "login_failed", "success" if success else "failure",
                      uuid4(), start + timedelta(seconds=seconds)))

            async def alerts():
                await inspect_login_failures(conn, emit, start + timedelta(seconds=55), now)
                return await (await conn.execute(
                    "SELECT body FROM notifications WHERE title='账号连续登录失败'"
                )).fetchall()

            for user in users:
                for seconds in (0, 10, 20, 30):
                    await record(user, seconds)
            await record(users[0], 61)
            await record(users[1], 31, True)
            await record(users[1], 32)
            assert not await alerts()
            await record(users[0], 70)
            await record(users[0], 71, True)
            assert len(await alerts()) == 1
            for seconds in (61, 72, 80, 90, 91):
                await record(users[1], seconds)
            rows = await alerts()
            assert len(rows) == 2
            assert all("连续 5 次 / 1 分钟" in body and "测试员工" not in body for body, in rows)
            assert all(any(str(user)[-8:] in body for body, in rows) for user in users)
            await record(users[1], 92)
            assert len(await alerts()) == 2

    run(check())
