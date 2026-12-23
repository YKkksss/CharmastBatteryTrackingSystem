import asyncio
import json
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import psycopg
from login_helpers import solve_question
import pytest

from app.config import ConfigurationError, CosSettings, read_settings
from app.main import create_app
from app.modules.auth import email_login, ses
from app.modules.auth.bootstrap import bootstrap_administrator
from test_staff_authentication import ORIGIN, TEST_DATABASE, USERNAME, database_dsn, run


ROOT = "/api/v1/auth"
COS = CosSettings("sample", "eu-frankfurt", "cos.example.com", "sample", None)


@pytest.mark.parametrize("action", list(ses.EmailAction))
def test_ses_template(monkeypatch, action):
    settings = replace(read_settings({"DATABASE_URL": TEST_DATABASE}), cos=COS, ses_sender="sender@example.com")
    monkeypatch.setattr(ses, "read_credentials", lambda config: ("dummy-id", "dummy-key"))
    monkeypatch.setattr(ses, "randbelow", lambda maximum: 42)

    def capture(client, message):
        payload = json.loads(message.to_json_string())
        assert payload["FromEmailAddress"] == "sender@example.com"
        assert payload["Destination"] == ["recipient@example.com"]
        assert payload["Template"]["TemplateID"] == 75310
        assert payload["TriggerType"] == 1
        assert json.loads(payload["Template"]["TemplateData"]) == {
            "system_name": "乌托邦电池追踪系统", "action": action.value, "code": "000042",
            "expire_minutes": "5" if action == ses.EmailAction.TRANSFER_SUPER_ADMIN else "10",
        }
        assert action.value in payload["Subject"]
        return SimpleNamespace(MessageId="test-id")

    monkeypatch.setattr(ses.ses_client.SesClient, "SendEmail", capture)
    assert ses.send_code(settings, "recipient@example.com", action, ses.generate_code()) == "test-id"


def test_invitation_template(monkeypatch):
    settings = replace(read_settings({"DATABASE_URL": TEST_DATABASE}), cos=COS, ses_sender="sender@example.com")
    monkeypatch.setattr(ses, "read_credentials", lambda config: ("dummy-id", "dummy-key"))
    url = ORIGIN + "/#/auth/login#invite=test"

    def capture(client, message):
        payload = json.loads(message.to_json_string())
        assert payload["Destination"] == ["recipient@example.com"]
        assert payload["Template"]["TemplateID"] == 75332
        assert json.loads(payload["Template"]["TemplateData"]) == {
            "system_name": settings.mail_system_name, "invite_url": url, "expire_time": "2026-12-23 12:00:00 (UTC+8)",
        }
        return SimpleNamespace(MessageId="test-id")

    monkeypatch.setattr(ses.ses_client.SesClient, "SendEmail", capture)
    expiry = datetime(2026, 12, 23, 4, tzinfo=timezone.utc)
    assert ses.send_invitation(settings, "recipient@example.com", url, expiry) == "test-id"


def test_email_login_defaults_off():
    settings = read_settings({"DATABASE_URL": TEST_DATABASE})
    assert not settings.email_login
    with pytest.raises(ConfigurationError):
        read_settings({"DATABASE_URL": TEST_DATABASE, "PBDMPS_EMAIL_LOGIN": "1"})

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(settings)), base_url=ORIGIN) as client:
            for path in ("request", "verify"):
                assert (await client.post(f"{ROOT}/email-login/{path}", json={})).status_code == 404
    run(check())


@pytest.mark.parametrize("case", ["success", "expired", "attempts", "failure", "changed", "resend", "disabled", "reset"])
def test_email_login_flow(database_dsn, monkeypatch, case):
    password = "t-" + uuid4().hex[:24]
    uid = bootstrap_administrator(database_dsn, USERNAME, "测试管理员", password)
    settings = replace(read_settings({"DATABASE_URL": TEST_DATABASE}), database_url=database_dsn, email_login=True)
    with psycopg.connect(database_dsn) as conn:
        conn.execute("UPDATE public.app_users SET email = 'Staff@example.com' WHERE id = %s", (uid,))
    sent = []

    def capture(config, email, action, code):
        assert email == "staff@example.com" and action == ses.EmailAction.LOGIN
        assert code.isdigit() and len(code) == 6
        if case == "failure":
            raise ses.EmailDeliveryError("dummy-error")
        sent.append(code)

    monkeypatch.setattr(email_login, "send_code", capture)
    app = create_app(settings)

    async def check():
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
        ) as client:
            csrf = (await client.get(f"{ROOT}/csrf")).json()["data"]["csrf_token"]
            headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf}
            assert (await client.post(f"{ROOT}/login", headers=headers, json={})).status_code == 422

            async def start(email="STAFF@example.com"):
                answer, _ = await solve_question(client, "email", headers)
                return await client.post(f"{ROOT}/email-login/request", headers=headers,
                                         json={"email": email, **answer})

            async def verify(token, code, browser=client, request_headers=headers):
                return await browser.post(f"{ROOT}/email-login/verify", headers=request_headers,
                                          json={"email":"staff@example.com", "challenge": token, "code": code})

            assert (await start("unknown@example.com")).status_code == 200 and not sent
            question, _ = await solve_question(client, "email", headers)
            for answer in (999, question["answer"]):
                invalid = await client.post(f"{ROOT}/email-login/request", headers=headers,
                                            json={**question, "answer": answer, "email": "staff@example.com"})
                assert invalid.status_code == 400 and not sent
            first = await start()
            if case == "failure":
                assert first.status_code == 503 and "dummy-error" not in first.text
                return
            assert first.status_code == 200, first.text
            challenge = first.json()["data"]["challenge"]
            assert len(sent) == 1 and "code" not in first.json()["data"]
            assert (await client.get(f"{ROOT}/session")).status_code == 401
            assert (await start()).status_code == 429 and len(sent) == 1
            mismatch = await client.post(f"{ROOT}/email-login/verify", headers=headers,
                                         json={"email":"other@example.com", "challenge": challenge, "code": sent[0]})
            assert mismatch.status_code == 401
            if case == "attempts":
                wrong = "111111" if sent[0] != "111111" else "222222"
                for _ in range(5):
                    assert (await verify(challenge, wrong)).status_code == 401
                assert (await verify(challenge, sent[0])).status_code == 401
                return
            if case in {"expired", "changed", "resend", "disabled", "reset"}:
                with psycopg.connect(database_dsn) as conn:
                    if case == "expired":
                        conn.execute("UPDATE email_login_challenges SET expires_at = now() - interval '1 minute'")
                    elif case == "changed":
                        conn.execute("UPDATE app_users SET email = 'new@example.com' WHERE id = %s", (uid,))
                    elif case == "disabled":
                        conn.execute("UPDATE app_users SET status = 'disabled', disabled_at = now() WHERE id = %s", (uid,))
                    elif case == "reset":
                        conn.execute("UPDATE app_users SET auth_version = auth_version + 1 WHERE id = %s", (uid,))
                    else:
                        conn.execute("DELETE FROM login_email_cooldowns")
                        conn.execute("UPDATE email_login_challenges SET requested_at = now() - interval '61 seconds'")
                if case == "resend":
                    second = await start()
                    assert second.status_code == 200 and len(sent) == 2
                assert (await verify(challenge, sent[0])).status_code == 401
                if case == "resend":
                    assert (await verify(second.json()["data"]["challenge"], sent[1])).status_code == 200
                return

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as other:
                csrf2 = (await other.get(f"{ROOT}/csrf")).json()["data"]["csrf_token"]
                assert (await verify(challenge, sent[0], other, {**headers, "X-CSRF-Token": csrf2})).status_code == 401
            results = await asyncio.gather(verify(challenge, sent[0]), verify(challenge, sent[0]))
            assert sorted(r.status_code for r in results) == [200, 401]
            assert (await client.get(f"{ROOT}/session")).json()["data"]["user"]["id"] == str(uid)

    run(check())
