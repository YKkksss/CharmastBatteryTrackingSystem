import asyncio
from dataclasses import replace
from uuid import uuid4

import httpx
import psycopg
import pytest
from login_helpers import password_login, seal_password, solve_question

from app.config import read_settings
from app.main import create_app
from app.modules.auth import password_reset, ses
from app.modules.auth.bootstrap import bootstrap_administrator
from test_staff_authentication import ORIGIN, TEST_DATABASE, USERNAME, database_dsn, run


ROOT = "/api/v1/auth"
RESET = ROOT + "/password-reset"
EMAIL = "staff@example.com"


@pytest.mark.parametrize("case", ["success", "unknown", "disabled", "expired", "failure", "attempts", "changed", "hourly"])
def test_password_reset(database_dsn, monkeypatch, case):
    old = "Old1" + uuid4().hex[:20]
    new = "New2" + uuid4().hex[:20]
    uid = bootstrap_administrator(database_dsn, USERNAME, "测试管理员", old)
    with psycopg.connect(database_dsn) as conn:
        if case != "unknown":
            conn.execute("UPDATE app_users SET email='Staff@example.com' WHERE id=%s", (uid,))
        if case == "disabled":
            conn.execute("UPDATE app_users SET status='disabled', disabled_at=now() WHERE id=%s", (uid,))
    sent = []

    def capture(config, recipient, action, code):
        assert recipient == EMAIL and action == ses.EmailAction.RESET_PASSWORD
        sent.append(code)
        if case == "failure":
            raise ses.EmailDeliveryError("test")

    monkeypatch.setattr(password_reset, "send_code", capture)
    app = create_app(replace(read_settings({"DATABASE_URL": TEST_DATABASE}), database_url=database_dsn, email_login=True))

    async def check():
        transport = httpx.ASGITransport(app=app)
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client, \
                httpx.AsyncClient(transport=transport, base_url=ORIGIN) as other:
            async def headers(browser):
                csrf = (await browser.get(ROOT + "/csrf")).json()["data"]["csrf_token"]
                return {"Origin": ORIGIN, "X-CSRF-Token": csrf}

            async def login(browser, password):
                return await password_login(browser, headers=await headers(browser),
                                            json={"username": USERNAME, "password": password})

            if case == "success":
                assert (await login(other, old)).status_code == 200
            h = await headers(client)

            async def start(purpose="reset"):
                answer, _ = await solve_question(client, purpose, h)
                return await client.post(RESET + "/request", headers=h, json={"email": EMAIL, **answer})

            assert (await start("email")).status_code == 400 and not sent
            first = await start()
            assert first.status_code == 200, first.text
            data = first.json()["data"]
            assert set(data) == {"challenge", "public_key", "resend_after", "expires_at"}
            assert (await start()).status_code == 429
            if case in {"unknown", "disabled"}:
                assert not sent
                return
            assert len(sent) == 1
            if case == "hourly":
                for i in range(5):
                    with psycopg.connect(database_dsn) as conn:
                        conn.execute("UPDATE password_reset_challenges SET requested_at=now()-interval '61 seconds'")
                    assert (await start()).status_code == (200 if i < 4 else 429)
                assert len(sent) == 5
                return

            def seal(value):
                return seal_password(value, data["challenge"], data["public_key"])

            body = {"challenge": data["challenge"], "code": sent[0], "email": EMAIL, "encrypted_password": seal(new)}

            async def submit(**changes):
                return await client.post(RESET, headers=h, json={**body, **changes})

            if case == "attempts":
                for _ in range(5):
                    assert (await submit(code="000001" if sent[0] == "000000" else "000000")).status_code == 400
            if case in {"changed", "expired"}:
                with psycopg.connect(database_dsn) as conn:
                    if case == "changed":
                        conn.execute("UPDATE app_users SET email='other@example.com' WHERE id=%s", (uid,))
                    else:
                        conn.execute("UPDATE password_reset_challenges SET expires_at=now()-interval '1 minute'")
            if case != "success":
                assert (await submit()).status_code == 400
                assert (await login(client, old)).status_code == 200
                return
            assert (await other.get(ROOT + "/session")).status_code == 200
            assert (await other.post(RESET, headers=await headers(other), json=body)).status_code == 400
            assert (await submit(email="other@example.com")).status_code == 400
            assert (await submit(encrypted_password=seal("weak"))).status_code == 400
            assert (await submit(password=new)).status_code == 422
            assert (await other.get(ROOT + "/session")).status_code == 200
            results = await asyncio.gather(submit(), submit())
            assert sorted(r.status_code for r in results) == [200, 400]
            assert (await submit()).status_code == 400
            assert (await other.get(ROOT + "/session")).status_code == 401
            assert (await login(client, old)).status_code == 401
            assert (await login(client, new)).status_code == 200

    run(check())


def test_profile_email_reset(database_dsn, monkeypatch):
    old, new = ("Ab9" + uuid4().hex[:20] for _ in range(2))
    uid = bootstrap_administrator(database_dsn, USERNAME, "测试管理员", old)
    app = create_app(replace(read_settings({"DATABASE_URL": TEST_DATABASE}), database_url=database_dsn))
    path = "/api/v1/me/password-reset"
    sent = []

    def capture(settings, recipient, action, code):
        assert recipient == EMAIL and action == ses.EmailAction.RESET_PASSWORD
        sent.append(code)

    monkeypatch.setattr(password_reset, "send_code", capture)

    async def check():
        transport = httpx.ASGITransport(app=app)
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client, \
                httpx.AsyncClient(transport=transport, base_url=ORIGIN) as other:
            async def headers(browser):
                csrf = (await browser.get(ROOT + "/csrf")).json()["data"]["csrf_token"]
                return {"Origin": ORIGIN, "X-CSRF-Token": csrf}

            async def login(browser, password):
                return await password_login(browser, headers=await headers(browser),
                                            json={"username": USERNAME, "password": password})

            async def start(email):
                return await client.post(path + "/request", headers=await headers(client), json={"email": email})

            assert (await start(EMAIL)).status_code == 401
            assert (await login(client, old)).status_code == 200
            assert (await start(EMAIL)).status_code == 400
            with psycopg.connect(database_dsn) as conn:
                conn.execute("UPDATE app_users SET email=%s WHERE id=%s", (EMAIL, uid))
            assert (await start("other@example.com")).status_code == 400 and not sent
            result = await start(EMAIL.upper())
            assert result.status_code == 200, result.text
            assert (await start(EMAIL)).status_code == 429 and len(sent) == 1
            data = result.json()["data"]
            body = {"email": EMAIL, "code": sent[0], "challenge": data["challenge"],
                    "encrypted_password": seal_password(new, data["challenge"], data["public_key"])}
            assert (await login(other, old)).status_code == 200
            assert (await other.post(path, headers=await headers(other), json=body)).status_code == 400
            assert (await client.post(RESET, headers=await headers(client), json=body)).status_code == 400
            wrong = {**body, "email": "other@example.com"}
            assert (await client.post(path, headers=await headers(client), json=wrong)).status_code == 400
            assert (await client.post(path, headers=await headers(client), json=body)).status_code == 200
            for browser in (client, other):
                assert (await browser.get(ROOT + "/session")).status_code == 401
            assert (await login(client, old)).status_code == 401
            assert (await login(client, new)).status_code == 200

    run(check())
