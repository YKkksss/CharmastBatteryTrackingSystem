from uuid import uuid4
from types import SimpleNamespace

import httpx
import psycopg

from login_helpers import password_login, seal_password, solve_question
from app.modules.auth import registration, platform_routes
from test_brand_configuration import brand_client
from test_staff_authentication import ORIGIN, database_dsn, run


SETTINGS = "/api/v1/system/settings"
REGISTER = "/api/v1/auth/register"
INVITE = "/api/v1/team/invitations"


def test_settings_limits_and_registration(database_dsn, monkeypatch):
    sent = []

    def capture(settings, recipient, action, code):
        sent.append((recipient, settings.mail_system_name, code))

    monkeypatch.setattr(registration, "send_code", capture)
    password = "Aa9-" + uuid4().hex[:24]

    async def check():
        async with brand_client(database_dsn) as (owner, _):
            response = await owner.post("/api/v1/team/users", json={
                "username": "second-admin", "password": password, "role": "admin",
            })
            assert response.status_code == 201

            async def csrf(client):
                client.headers["Origin"] = ORIGIN
                client.headers["X-CSRF-Token"] = (await client.get("/api/v1/auth/csrf")).json()["data"]["csrf_token"]

            async def login(client, username):
                await csrf(client)
                result = await password_login(client, json={"username": username, "password": password})
                await csrf(client)
                return result.status_code

            async with (
                httpx.AsyncClient(transport=owner._transport, base_url=ORIGIN) as admin,
                httpx.AsyncClient(transport=owner._transport, base_url=ORIGIN) as guest,
            ):
                assert await login(admin, "second-admin") == 200
                await csrf(guest)
                assert (await guest.get(SETTINGS)).status_code == 401
                public = (await guest.get("/api/v1/auth/platform")).json()["data"]
                assert not public["registration"] and "policy" not in public and "status" not in public
                email = "employee@example.com"
                async def send(payload):
                    answer, _ = await solve_question(guest, "register")
                    return await guest.post(REGISTER + "/request", json={**payload, **answer})

                assert (await send({"email": email})).status_code == 403
                settings = (await admin.get(SETTINGS)).json()["data"]
                body = {key: settings[key] for key in ("version", "appearance", "policy")}
                body["appearance"]["name"] = "测试平台"
                body["policy"].update({"registration": True, "domains": ["example.com"], "concurrent": False,
                                       "password_length": 14, "session_days": 2})
                assert (await admin.put(SETTINGS, json=body)).status_code == 403
                body["password"] = password
                assert (await admin.put(SETTINGS, json=body)).status_code == 200
                assert (await admin.put(SETTINGS, json=body)).status_code == 409
                assert (await send({"email": "x@example.org"})).status_code == 403
                wrong, _ = await solve_question(guest, "email")
                assert (await guest.post(REGISTER + "/request", json={**wrong,"email": email})).status_code == 400
                question, _ = await solve_question(guest, "register")
                for answer in (999, question["answer"]):
                    assert (await guest.post(REGISTER + "/request", json={**question, "answer": answer,"email": email})).status_code == 400
                assert not sent
                result = await send({"email": email})
                assert (await send({"email": email})).status_code == 429
                assert len(sent) == 1
                assert sent[-1][:2] == (email, "测试平台")
                data = result.json()["data"]
                def signup(secret):
                    return {"username":"new-staff","email":email,"challenge":data["challenge"],"code":sent[-1][2],
                            "encrypted_password":seal_password(secret,data["challenge"],data["public_key"])}
                assert (await guest.post(REGISTER, json={**signup(password), "password":password})).status_code == 422
                for secret in (password[:12], password.lower(), password.upper(), "aA" * 8, password + "abcd"):
                    assert (await guest.post(REGISTER, json=signup(secret))).json()["code"] == "PASSWORD_POLICY"
                wrong_code = "000000" if sent[-1][2] != "000000" else "111111"
                assert (await guest.post(REGISTER, json={**signup(password), "code":wrong_code})).status_code == 400
                assert (await guest.get("/api/v1/auth/session")).status_code == 401
                joined = await guest.post(REGISTER, json=signup(password))
                assert joined.json()["data"]["step"] == "authenticated"
                current = (await guest.get("/api/v1/auth/session")).json()["data"]["user"]
                assert current["role"] == "editor" and current["username"] == "new-staff"
                await csrf(guest)
                assert (await guest.post(REGISTER, json=signup(password))).status_code == 400
                assert (await guest.get(SETTINGS)).status_code == 403
                assert (await guest.put(SETTINGS, json=body)).status_code == 403
                assert (await guest.post(INVITE, json={"email": email})).status_code == 403
                assert await login(owner, "new-staff") == 200
                assert (await guest.get("/api/v1/auth/session")).status_code == 401
                await csrf(guest)
                before = (await send({"email": "before@example.com"})).json()["data"]
                body["version"] += 1
                body["policy"]["registration"] = False
                assert (await admin.put(SETTINGS, json=body)).status_code == 200
                denied = await guest.post(REGISTER, json={"username":"closed-staff","email":"before@example.com",
                    "challenge":before["challenge"],"code":sent[-1][2],
                    "encrypted_password":seal_password(password,before["challenge"],before["public_key"])})
                assert denied.status_code == 400 and denied.json()["code"] == "INVALID_CODE"
                assert (await guest.get("/api/v1/auth/session")).status_code == 401
                recipient = "invite@example.org"
                token = (await admin.post(INVITE, json={"email": recipient})).json()["data"]["token"]
                invitation = {"email": recipient, "invitation": token}
                assert (await send({**invitation, "email": email})).status_code == 403
                info = (await send(invitation)).json()["data"]
                challenge = info["challenge"]
                enrolled = await guest.post(REGISTER, json={"username": "invited-editor", "email": recipient,
                    "encrypted_password": seal_password(password,challenge,info["public_key"]), "code": sent[-1][2], "challenge": challenge})
                assert enrolled.json()["data"]["user"]["status"] == "active"
                assert (await guest.get("/api/v1/auth/session")).json()["data"]["user"]["username"] == "invited-editor"
                await csrf(guest)
                assert (await send(invitation)).status_code == 403
                with psycopg.connect(database_dsn) as conn:
                    assert conn.execute("SELECT count(*) FROM audit_events WHERE action='platform_update'").fetchone()[0] == 2
                    assert conn.execute("""
                        SELECT count(*) FROM user_sessions s JOIN app_users u ON s.user_id=u.id
                        WHERE username='new-staff' AND s.expires_at-s.created_at=interval '2 days'
                    """).fetchone()[0] == 2
    run(check())


def test_platform_service_checks(database_dsn, monkeypatch):
    sent = []
    monkeypatch.setattr(platform_routes, "send_code", lambda *args: sent.append(args[1]))
    monkeypatch.setattr(platform_routes, "translate", lambda *args: SimpleNamespace(text="battery"))

    async def check():
        async with brand_client(database_dsn) as (client, uid):
            base = "/api/v1/system/check/"
            assert (await client.post(base + "mail")).status_code == 400
            with psycopg.connect(database_dsn) as conn:
                conn.execute("UPDATE app_users SET email='admin@example.com' WHERE id=%s", (uid,))
            assert (await client.post(base + "mail")).status_code == 200
            assert sent == ["admin@example.com"]
            assert (await client.post(base + "cos")).status_code == 400
            assert "battery" in (await client.post(base + "translation")).json()["data"]["result"]
    run(check())
