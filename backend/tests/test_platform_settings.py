from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from types import SimpleNamespace

import httpx
import psycopg

from login_helpers import password_login, seal_password, solve_question
from app.config import read_settings
from app.modules.auth import invitations, registration, platform_routes, ses
from test_brand_configuration import brand_client
from test_staff_authentication import ORIGIN, TEST_DATABASE, database_dsn, run


SETTINGS = "/api/v1/system/settings"
REGISTER = "/api/v1/auth/register"
INVITE = "/api/v1/team/invitations"


def test_settings_limits_and_registration(database_dsn, monkeypatch, tmp_path):
    sent = []
    delivered = []
    monkeypatch.setattr(invitations, "send_invitation", lambda *args: delivered.append(args))

    def capture(settings, recipient, action, code):
        sent.append((recipient, settings.mail_system_name, code))

    monkeypatch.setattr(registration, "send_code", capture)
    password = "Aa9-" + uuid4().hex[:24]

    async def check():
        cfg = replace(read_settings({"DATABASE_URL": TEST_DATABASE}), file_root=tmp_path)
        async with brand_client(database_dsn, settings=cfg, super_admin=True, password=password) as (owner, _):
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
                assert settings["status"]["capacity"] == 0
                assert settings["status"]["batch_max"] == 1024**3
                assert settings["policy"]["registration_role"] == "editor"
                body = {key: settings[key] for key in ("version", "appearance", "policy")}
                body["appearance"]["name"] = "测试平台"
                body["policy"].update({"registration": True, "domains": ["example.com"], "concurrent": False,
                                       "password_length": 14, "session_days": 2, "file_capacity_gb": 300})
                assert (await admin.put(SETTINGS, json=body)).status_code == 403
                body["password"] = password
                assert (await admin.put(SETTINGS, json=body)).status_code == 200
                assert (await admin.get("/api/v1/files/quota")).json()["data"]["capacity_bytes"] == 300 * 1024**3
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
                assert (await guest.get(INVITE)).status_code == 403
                assert (await guest.post(f"{INVITE}/{uuid4()}/revoke")).status_code == 403
                async with httpx.AsyncClient(transport=owner._transport, base_url=ORIGIN) as other_browser:
                    assert await login(other_browser, "new-staff") == 200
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
                assert (await admin.post(INVITE, json={"email": recipient, "role": "admin"})).status_code == 403
                issued = (await owner.post(INVITE, json={"email": recipient, "role": "admin"})).json()["data"]
                assert (await admin.get(INVITE)).json()["data"]["items"] == []
                assert (await admin.post(f"{INVITE}/{issued['id']}/revoke")).status_code == 409
                token = issued["token"]
                assert issued["delivery"] == "sent" and issued["url"] == ORIGIN + "/#/auth/login#invite=" + token
                assert delivered[0][1:3] == (recipient, issued["url"])
                invitation = {"email": recipient, "invitation": token}
                assert (await send({**invitation, "email": email})).status_code == 403
                info = (await send(invitation)).json()["data"]
                challenge = info["challenge"]
                enrolled = await guest.post(REGISTER, json={"username": "invited-editor", "email": recipient,
                    "encrypted_password": seal_password(password,challenge,info["public_key"]), "code": sent[-1][2], "challenge": challenge})
                assert enrolled.json()["data"]["user"]["status"] == "active"
                assert enrolled.json()["data"]["user"]["role"] == "admin"
                record = (await owner.get(INVITE)).json()["data"]["items"][0]
                assert record["status"] == "used" and record["registered_user"] == "invited-editor"
                assert record["url"] is None and record["delivery"] == "sent"
                assert (await admin.post(f"{INVITE}/{record['id']}/revoke")).status_code == 409
                assert (await guest.get("/api/v1/auth/session")).json()["data"]["user"]["username"] == "invited-editor"
                await csrf(guest)
                assert (await send(invitation)).status_code == 403
                with psycopg.connect(database_dsn) as conn:
                    assert conn.execute("SELECT count(*) FROM audit_events WHERE action='platform_update'").fetchone()[0] == 2
                    assert conn.execute("""
                        SELECT count(*) FROM user_sessions s JOIN app_users u ON s.user_id=u.id
                        WHERE username='new-staff' AND s.expires_at-s.created_at=interval '2 days'
                    """).fetchone()[0] == 2
                body["version"] += 1
                body["policy"].update(registration=True, registration_role="admin", invitations=False)
                assert (await admin.post(INVITE, json={})).status_code == 200
                assert (await admin.put(SETTINGS, json=body)).status_code == 403
                assert (await owner.put(SETTINGS, json=body)).status_code == 200
                assert (await admin.post(INVITE, json={})).status_code == 403
                records = (await owner.get(INVITE)).json()["data"]["items"]
                assert [i["status"] for i in records] == ["revoked", "used"]
                body["version"] += 1
                for change in ({"domains": []}, {"until": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()}):
                    updated = {**body, "policy": {**body["policy"], **change}}
                    assert (await admin.put(SETTINGS, json=updated)).status_code == 403
                body["policy"]["registration"] = False
                assert (await admin.put(SETTINGS, json=body)).status_code == 200
                body["version"] += 1
                body["policy"]["registration"] = True
                assert (await admin.put(SETTINGS, json=body)).status_code == 403
    run(check())


def test_open_registration_and_single_use_links(database_dsn, monkeypatch, tmp_path):
    codes = []
    monkeypatch.setattr(registration, "send_code", lambda *args: codes.append(args[-1]))
    def fail(*args):
        raise ses.EmailDeliveryError("failed")
    monkeypatch.setattr(invitations, "send_invitation", fail)

    async def check():
        cfg = replace(read_settings({"DATABASE_URL": TEST_DATABASE}), file_root=tmp_path)
        async with brand_client(database_dsn, settings=cfg) as (admin, _):
            with psycopg.connect(database_dsn) as conn:
                conn.execute("""UPDATE platform_settings SET policy='{"registration":true,"registration_role":"admin","invite_hours":168}'""")

            async def signup(name, invite=None, revoke=False):
                async with httpx.AsyncClient(transport=admin._transport, base_url=ORIGIN) as guest:
                    guest.headers["Origin"] = ORIGIN
                    guest.headers["X-CSRF-Token"] = (await guest.get("/api/v1/auth/csrf")).json()["data"]["csrf_token"]
                    answer, _ = await solve_question(guest, "register")
                    email = name + "@example.com"
                    response = await guest.post(REGISTER + "/request", json={
                        **answer, "email": email, "invitation": invite["token"] if invite else None})
                    if response.status_code != 200:
                        return response.json()["code"]
                    if revoke:
                        assert (await admin.post(f"{INVITE}/{invite['id']}/revoke")).status_code == 200
                    data = response.json()["data"]
                    challenge = data["challenge"]
                    response = await guest.post(REGISTER, json={"username": name, "email": email,
                        "code": codes[-1], "challenge": challenge,
                        "encrypted_password": seal_password("Aa9-" + uuid4().hex[:22], challenge, data["public_key"])})
                    return response.json()["data"]["user"]["role"] if response.status_code == 200 else response.json()["code"]

            now = datetime.now(timezone.utc)
            defaults = (await admin.get(INVITE + "/defaults")).json()["data"]
            assert defaults == {"invite_hours": 168, "enabled": True}
            assert (await admin.post(INVITE, json={"expires_at": now.isoformat()})).status_code == 400
            assert (await admin.post(INVITE, json={"role": "other"})).status_code == 422
            invite = (await admin.post(INVITE, json={"hash_router": False})).json()["data"]
            assert invite["delivery"] == "none" and invite["url"] == ORIGIN + "/auth/login#invite=" + invite["token"]
            assert abs(datetime.fromisoformat(invite["expires_at"]) - now - timedelta(days=7)) < timedelta(seconds=10)
            record = (await admin.get(INVITE)).json()["data"]["items"][0]
            assert record["url"] == invite["url"] and record["email"] is None and record["issuer"]
            assert await signup("open-admin") == "admin"
            assert await signup("link-editor", invite) == "editor"
            assert await signup("reused", invite) == "INVITE_INVALID"
            revoked = (await admin.post(INVITE, json={})).json()["data"]
            assert await signup("revoked", revoked, True) == "INVITE_INVALID"
            expiry = now + timedelta(days=2)
            for _ in range(2):
                failed = (await admin.post(INVITE, json={"email":"invite@example.com","expires_at":expiry.isoformat()})).json()["data"]
                assert failed["delivery"] == "failed" and datetime.fromisoformat(failed["expires_at"]) == expiry
            rows = (await admin.get(INVITE)).json()["data"]["items"]
            assert rows[0]["url"] == failed["url"] and rows[1]["status"] == "revoked"
            with psycopg.connect(database_dsn) as conn:
                conn.execute("UPDATE staff_invitations SET expires_at=now() WHERE id=%s", (failed["id"],))
            assert await signup("invite", failed) == "INVITE_INVALID"
            assert (await admin.get(INVITE)).json()["data"]["items"][0]["status"] == "expired"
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
