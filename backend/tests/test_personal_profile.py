from base64 import b64decode
from io import BytesIO
from uuid import uuid4

import httpx
import psycopg
from PIL import Image

from login_helpers import password_login
from app.modules.auth import profile_routes
from app.modules.auth.ses import EmailAction, EmailDeliveryError

from test_brand_configuration import brand_client
from test_staff_authentication import ORIGIN, database_dsn, run


def test_profile_and_session_ownership(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (admin, _):
            password = "t-" + uuid4().hex[:24]
            credentials = {"username": "profile-editor", "password": password}
            response = await admin.post("/api/v1/team/users", json={**credentials, "role": "editor"})
            assert response.status_code == 201
            with psycopg.connect(database_dsn) as connection:
                connection.execute("UPDATE app_users SET email = 'staff@example.com' WHERE username = 'profile-editor'")
            profile_url = "/api/v1/me/profile"
            sessions = "/api/v1/me/sessions/"
            owner = (await admin.get(profile_url)).json()["data"]
            assert owner["role"] == "admin" and owner["email"] is None
            async with (
                httpx.AsyncClient(transport=admin._transport, base_url=ORIGIN) as first,
                httpx.AsyncClient(transport=admin._transport, base_url=ORIGIN) as second,
            ):
                assert (await first.get(profile_url)).status_code == 401
                for client in (first, second):
                    client.headers["Origin"] = ORIGIN
                    client.headers["X-CSRF-Token"] = (await client.get("/api/v1/auth/csrf")).json()["data"]["csrf_token"]
                    assert (await password_login(client, json=credentials)).status_code == 200
                    client.headers["X-CSRF-Token"] = (await client.get("/api/v1/auth/csrf")).json()["data"]["csrf_token"]
                profile = (await first.get(profile_url)).json()["data"]
                assert profile["role"] == "editor" and profile["email"] == "staff@example.com"
                assert "password_hash" not in profile
                current, other = profile["sessions"]
                assert current["current"] and not other["current"] and "token_digest" not in current
                assert (await first.delete(sessions + current["id"])).status_code == 409
                assert (await first.delete(sessions + owner["sessions"][0]["id"])).status_code == 404
                assert (await first.delete(sessions + other["id"], headers={"X-CSRF-Token": ""})).status_code == 403
                assert (await first.delete(sessions + other["id"])).status_code == 200
                assert (await second.get(profile_url)).status_code == 401
                assert len((await first.get(profile_url)).json()["data"]["sessions"]) == 1
                assert (await admin.get(profile_url)).status_code == 200
    run(check())


def test_personal_avatar(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            path = "/api/v1/me/avatar"
            buf = BytesIO()
            Image.new("RGB", (230, 400), "green").save(buf, format="PNG")
            assert (await client.put(path, content=b"<svg/>")).status_code == 400
            assert (await client.put(path, content=b"x" * 5_242_881)).status_code == 413
            assert (await client.put(path, content=buf.getvalue(), headers={"X-CSRF-Token": ""})).status_code == 403
            result = await client.put(path, content=buf.getvalue())
            avatar = result.json()["data"]["avatar"]
            assert avatar.startswith("data:image/webp;base64,")
            assert Image.open(BytesIO(b64decode(avatar.split(",")[1]))).size == (192, 192)
            assert (await client.get("/api/v1/auth/session")).json()["data"]["user"]["avatar"] == avatar
            assert (await client.get("/api/v1/me/profile")).json()["data"]["avatar"] == avatar
            assert (await client.delete(path)).status_code == 200
            assert "avatar" not in (await client.get("/api/v1/auth/session")).json()["data"]["user"]
    run(check())


def test_bind_email(database_dsn, monkeypatch):
    sent = []

    def capture(config, email, action, code):
        if email == "failure@example.com":
            raise EmailDeliveryError
        sent.append((email, action, code))

    monkeypatch.setattr(profile_routes, "send_code", capture)

    def allow_resend():
        with psycopg.connect(database_dsn) as conn:
            conn.execute("UPDATE email_binding_challenges SET requested_at = now() - interval '61 seconds'")

    async def check():
        async with brand_client(database_dsn) as (admin, uid):
            password = "t-" + uuid4().hex[:24]
            credentials = {"username": "email-editor", "password": password}
            assert (await admin.post("/api/v1/team/users", json={**credentials, "role": "editor"})).status_code == 201
            with psycopg.connect(database_dsn) as conn:
                conn.execute("UPDATE app_users SET email = 'taken@example.com' WHERE id = %s", (uid,))
            path = "/api/v1/me/email/"
            async with (
                httpx.AsyncClient(transport=admin._transport, base_url=ORIGIN) as first,
                httpx.AsyncClient(transport=admin._transport, base_url=ORIGIN) as second,
            ):
                for client in (first, second):
                    client.headers["Origin"] = ORIGIN
                    client.headers["X-CSRF-Token"] = (await client.get("/api/v1/auth/csrf")).json()["data"]["csrf_token"]
                    assert (await password_login(client, json=credentials)).status_code == 200
                    client.headers["X-CSRF-Token"] = (await client.get("/api/v1/auth/csrf")).json()["data"]["csrf_token"]

                async def start(email, secret=None):
                    body = {"email": email}
                    if secret is not None:
                        body["current_password"] = secret
                    return await first.post(path + "request", json=body)

                async def confirm(client, response, code, email="new@example.com"):
                    token = response.json()["data"]["challenge"]
                    return await client.post(path + "verify", json={"email": email, "challenge": token, "code": code})

                assert (await start("TAKEN@example.com")).status_code == 409
                assert not sent
                challenge = await start("New@example.com")
                assert sent[-1][:2] == ("new@example.com", EmailAction.BIND_EMAIL)
                code = sent[-1][2]
                assert (await start("new@example.com")).status_code == 429
                assert (await confirm(second, challenge, code)).status_code == 400
                assert (await confirm(first, challenge, code, "other@example.com")).status_code == 400
                assert (await first.get("/api/v1/me/profile")).json()["data"]["email"] is None
                assert (await confirm(first, challenge, code, "NEW@example.com")).status_code == 200
                assert (await confirm(first, challenge, code)).status_code == 400
                allow_resend()
                assert (await start("next@example.com")).status_code == 403
                assert (await start("next@example.com", "wrong")).status_code == 403
                assert len(sent) == 1
                change = await start("next@example.com", password)
                assert sent[-1][1] == EmailAction.CHANGE_EMAIL
                assert (await confirm(first, change, sent[-1][2], "next@example.com")).status_code == 200
                allow_resend()
                assert (await start("failure@example.com", password)).status_code == 503
                allow_resend()
                expired = await start("late@example.com", password)
                with psycopg.connect(database_dsn) as conn:
                    conn.execute("UPDATE email_binding_challenges SET expires_at = now() - interval '1 second'")
                assert (await confirm(first, expired, sent[-1][2], "late@example.com")).status_code == 400
                allow_resend()
                locked = await start("locked@example.com", password)
                code = sent[-1][2]
                wrong = "000000" if code != "000000" else "111111"
                for _ in range(5):
                    assert (await confirm(first, locked, wrong, "locked@example.com")).status_code == 400
                assert (await confirm(first, locked, code, "locked@example.com")).status_code == 400
                assert (await first.get("/api/v1/me/profile")).json()["data"]["email"] == "next@example.com"
                assert (await admin.get("/api/v1/me/profile")).json()["data"]["email"] == "taken@example.com"
    run(check())
