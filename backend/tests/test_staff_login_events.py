from dataclasses import replace
from uuid import uuid4

import httpx
import psycopg
from login_helpers import password_login, solve_question

from app.config import read_settings
from app.main import create_app
from app.modules.auth import email_login
from app.modules.auth.bootstrap import bootstrap_administrator
from app.modules.auth.login_events import expire_login_events
from test_staff_authentication import ORIGIN, TEST_DATABASE, USERNAME, database_dsn, run


ROOT = "/api/v1/auth"
EVENTS = f"{ROOT}/login-events"


def test_password_login_events(database_dsn, monkeypatch, tmp_path):
    table = tmp_path / "countries.csv"
    table.write_text("network,country_code\n8.8.8.0/24,US\n", encoding="utf-8")
    monkeypatch.setenv("PBDMPS_VISIT_COUNTRY_CSV", str(table))
    password = "t-" + uuid4().hex[:24]
    uid = bootstrap_administrator(database_dsn, USERNAME, "测试管理员", password)
    app = create_app(replace(read_settings({"DATABASE_URL": TEST_DATABASE}), database_url=database_dsn))

    async def check():
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("::ffff:8.8.8.8", 4567)), base_url=ORIGIN,
            headers={"X-Forwarded-For": "1.1.1.1", "X-Real-IP": "1.1.1.1",
                     "User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/127.0 CustomMarker"},
        ) as client:
            assert (await client.get(EVENTS)).status_code == 401
            csrf = (await client.get(f"{ROOT}/csrf")).json()["data"]["csrf_token"]
            headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf}
            for username, secret, expected in (
                ("Unknown-User", password, 401), (USERNAME, "wrong-password", 401), (USERNAME, password, 200),
            ):
                response = await password_login(client, json={"username": username, "password": secret}, headers=headers)
                assert response.status_code == expected
            response = await client.get(EVENTS)
            assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
            data = response.json()["data"]
            assert (data["total"], data["page"], data["page_size"]) == (3, 1, 20)
            events = data["items"]
            assert [(row["account"], row["outcome"]) for row in events] == [
                (USERNAME, "success"), (USERNAME, "failure"), ("unknown-user", "failure"),
            ]
            for event in events:
                assert set(event) == {"id", "account", "outcome", "method", "ip", "region", "browser", "device", "occurred_at"}
                assert event["method"] == "password" and event["ip"] == "8.8.8.8"
                assert (event["region"], event["browser"], event["device"]) == ("US", "chrome", "desktop")
            params = {"account_contains": "TEAM_", "method": "password", "ip_contains": ".8.8", "outcome": "failure",
                      "from": events[1]["occurred_at"], "to": events[0]["occurred_at"]}
            assert (await client.get(EVENTS, params=params)).json()["data"]["items"] == [events[1]]
            assert (await client.get(EVENTS, params={"ip_contains": "1.1.1.1"})).json()["data"]["total"] == 0
            assert (await client.get(EVENTS, params={"page": 2})).json()["data"]["items"] == []
            assert (await client.get(EVENTS, params={**params, "to": params["from"]})).status_code == 422
            assert (await client.get(EVENTS, params={"account_contains": "\x00"})).status_code == 422
            session = await client.get(f"{ROOT}/session")
            with psycopg.connect(database_dsn) as conn:
                audit = conn.execute("SELECT to_jsonb(a) FROM public.audit_events a").fetchall()
                assert "8.8.8.8" not in str(audit) + session.text
                saved = conn.execute("SELECT to_jsonb(e) FROM public.staff_login_events e").fetchall()
                for value in (password, "wrong-password", "CustomMarker", csrf, client.cookies["pbdmps_session"]):
                    assert value not in str(saved)
                conn.execute("UPDATE public.staff_login_events SET occurred_at = now() - interval '91 days' WHERE id = %s",
                             (events[2]["id"],))
            assert (await client.get(EVENTS)).json()["data"]["total"] == 2
            with psycopg.connect(database_dsn) as conn:
                expire_login_events(conn)
                assert conn.execute("SELECT count(*) FROM public.staff_login_events").fetchone() == (2,)
                conn.execute("UPDATE public.app_users SET role = 'editor' WHERE id = %s", (uid,))
            assert (await client.get(EVENTS)).status_code == 403

    run(check())


def test_email_login_events(database_dsn, monkeypatch, tmp_path):
    monkeypatch.setenv("PBDMPS_VISIT_COUNTRY_CSV", str(tmp_path / "missing.csv"))
    uid = bootstrap_administrator(database_dsn, USERNAME, "测试管理员", "t-" + uuid4().hex[:24])
    with psycopg.connect(database_dsn) as conn:
        conn.execute("UPDATE public.app_users SET email = 'Staff@example.com' WHERE id = %s", (uid,))
    sent = []
    monkeypatch.setattr(email_login, "send_code", lambda settings, email, action, code: sent.append(code))
    app = create_app(replace(read_settings({"DATABASE_URL": TEST_DATABASE}), database_url=database_dsn, email_login=True))

    async def check():
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("2001:db8::1", 4567)), base_url=ORIGIN,
            headers={"User-Agent": "Mozilla/5.0 (iPhone) Mobile/15 Safari/604.1"},
        ) as client:
            csrf = (await client.get(f"{ROOT}/csrf")).json()["data"]["csrf_token"]
            headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf}
            for email in ("unknown@example.com", "staff@example.com"):
                answer, _ = await solve_question(client, "email", headers)
                start = await client.post(f"{ROOT}/email-login/request", headers=headers, json={**answer, "email": email})
                challenge = start.json()["data"]["challenge"]
                body = {"email": email, "challenge": challenge}
                wrong = "111111" if "111111" not in sent else "222222"
                verify = f"{ROOT}/email-login/verify"
                assert (await client.post(verify, headers=headers, json={**body, "code": wrong})).status_code == 401
            assert len(sent) == 1
            assert (await client.post(verify, headers=headers, json={**body, "code": sent[0]})).status_code == 200
            response = await client.get(EVENTS, params={"method": "email_code"})
            assert challenge not in response.text and f'"{sent[0]}"' not in response.text
            events = response.json()["data"]["items"]
            assert [(row["account"], row["outcome"]) for row in events] == [
                ("staff@example.com", "success"), ("staff@example.com", "failure"), ("unknown@example.com", "failure"),
            ]
            for event in events:
                assert event["ip"] == "2001:db8::1"
                assert (event["region"], event["browser"], event["device"]) == ("unknown", "safari", "mobile")

    run(check())
