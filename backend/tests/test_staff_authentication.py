import asyncio
import os
import sys
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import httpx
import psycopg
from login_helpers import encrypted_credentials, password_login
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from pydantic import ValidationError

from app.config import read_settings
from app.main import create_app
from app.migrate import migrate
from app.modules.auth.bootstrap import bootstrap_administrator
from app.modules.auth.member_routes import ChangePasswordBody, CreateMemberBody, ResetPasswordBody
from app.modules.auth.permissions import ALL_OPERATIONS, ALL_PAGES, EDITOR_PAGES
from app.modules.auth.routes import LoginBody, PREAUTH_COOKIE, SESSION_COOKIE
from app.modules.auth.security import cookie_digest, csrf_token, hash_password, password_digest, verify_csrf, verify_password


TEST_DATABASE = "postgresql://test:local@127.0.0.1/test"
ORIGIN = "https://staff.example.test"
USERNAME = "admin.team_1-west"


def run(coroutine):
    loop = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=loop) as runner:
        return runner.run(coroutine)


@pytest.fixture
def database_dsn():
    control_dsn = os.environ.get("TEST_DATABASE_URL")
    if not control_dsn:
        pytest.skip("需要隔离的 TEST_DATABASE_URL")
    database_name = "pbdmps_auth_test_" + uuid4().hex
    name = sql.Identifier(database_name)
    with psycopg.connect(control_dsn, autocommit=True) as control:
        control.execute(sql.SQL("CREATE DATABASE {}").format(name))
        dsn = make_conninfo(control_dsn, dbname=database_name)
        try:
            migrate(dsn)
            yield dsn
        finally:
            control.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(name))


def test_csrf_is_bound_to_session_purpose_origin_and_expiry():
    sample = "s" * 43
    token = csrf_token(sample, "preauth", ORIGIN, 150)
    assert verify_csrf(token, sample, "preauth", ORIGIN, 100, 60)
    assert not verify_csrf(token, sample, "session", ORIGIN, 100, 60)
    assert not verify_csrf(token, sample, "preauth", "https://other.example.test", 100, 60)
    assert not verify_csrf(token, "r" * 43, "preauth", ORIGIN, 100, 60)
    assert not verify_csrf(token, sample, "preauth", ORIGIN, 150, 60)
    assert not verify_csrf(token, sample, "preauth", ORIGIN, 80, 60)


@pytest.mark.parametrize("length", [11, 12, 30, 31])
def test_new_password_length_limits(length):
    password = "🔑" * length
    inputs = (
        (CreateMemberBody, {"username": USERNAME, "password": password}),
        (ResetPasswordBody, {"password": password}),
        (ChangePasswordBody, {"current_password": "a" * 40, "new_password": password}),
    )
    if 12 <= length <= 30:
        for schema, fields in inputs:
            schema.model_validate(fields)
        assert verify_password(password, hash_password(password))
    else:
        for schema, fields in inputs:
            with pytest.raises(ValidationError):
                schema.model_validate(fields)
        with pytest.raises(ValueError, match="12 至 30"):
            hash_password(password)


def test_previously_set_long_password_can_still_be_verified():
    password = "旧" * 40
    salt = bytes(16)
    saved = f"scrypt-v1${salt.hex()}${password_digest(password, salt).hex()}"
    assert "password" not in LoginBody.model_fields
    assert verify_password(password, saved)


def test_database_rejects_changes_to_audit_history(database_dsn):
    bootstrap_administrator(database_dsn, USERNAME, "审计保护", "t-" + uuid4().hex[:24])
    with psycopg.connect(database_dsn) as connection:
        for statement in (
            "UPDATE public.audit_events SET action = 'changed'",
            "DELETE FROM public.audit_events",
            "TRUNCATE public.audit_events",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                connection.execute(statement)
        assert connection.execute("SELECT action FROM public.audit_events").fetchall() == [("bootstrap_admin",)]


def test_production_refuses_http_and_dev_requires_loopback():
    async def check():
        disabled = create_app(read_settings({"DATABASE_URL": TEST_DATABASE}))
        enabled = create_app(read_settings({
            "DATABASE_URL": TEST_DATABASE, "PBDMPS_ALLOW_INSECURE_LOCAL_AUTH": "1",
        }))
        async with httpx.AsyncClient(
            base_url="http://127.0.0.1:5666", transport=httpx.ASGITransport(app=disabled),
        ) as client:
            assert (await client.get("/api/v1/auth/csrf")).json()["code"] == "HTTPS_REQUIRED"
        async with httpx.AsyncClient(
            base_url="http://127.0.0.1:5666", transport=httpx.ASGITransport(app=enabled, client=("127.0.0.1", 1234)),
        ) as client:
            response = await client.get("/api/v1/auth/csrf")
            assert response.status_code == 200
            assert "HttpOnly" in response.headers["set-cookie"]
            assert "Secure" not in response.headers["set-cookie"]
        async with httpx.AsyncClient(
            base_url="http://127.0.0.1:5666", transport=httpx.ASGITransport(app=enabled, client=("192.0.2.5", 1234)),
        ) as client:
            assert (await client.get("/api/v1/auth/csrf")).json()["code"] == "HTTPS_REQUIRED"

    run(check())


def test_login_rejects_plaintext_and_invalid_usernames():
    async def check():
        app = create_app(read_settings({"DATABASE_URL": TEST_DATABASE}))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            legacy_email = "admin@example.test"
            legacy_body = {"email": legacy_email, "password": "wrong"}
            response = await client.post("/api/v1/auth/login", json=legacy_body)
            assert (response.status_code, response.json()["code"]) == (422, "VALIDATION_FAILED")
            assert {field["code"] for field in response.json()["details"]["fields"]} == {"MISSING", "EXTRA_FORBIDDEN"}
            response = await client.post("/api/v1/auth/login", json={**legacy_body, "username": USERNAME})
            assert response.status_code == 422
            assert "wrong" not in response.text
            for username in (legacy_email, "ab", "a" * 65, ".admin", "admin team", "Key", "员工", 123):
                response = await client.post("/api/v1/auth/login", json={"username": username, "password": "wrong"})
                assert response.status_code == 422
                assert any(field["path"] == "/username" for field in response.json()["details"]["fields"])
                assert legacy_email not in response.text

    run(check())


def test_session_returns_safe_error_when_database_is_unavailable():
    class UnavailablePool:
        @asynccontextmanager
        async def connection(self):
            raise psycopg.OperationalError("private-connection-value")
            yield

    class UnavailableDatabase:
        pool = UnavailablePool()

    async def check():
        app = create_app(read_settings({"DATABASE_URL": TEST_DATABASE}))
        app.state.database = UnavailableDatabase()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            response = await client.get("/api/v1/auth/session", headers={"Cookie": f"{SESSION_COOKIE}={'s' * 43}"})
            assert response.status_code == 503
            assert response.json()["code"] == "SERVICE_UNAVAILABLE"
            assert response.json()["request_id"] == response.headers["X-Request-Id"]
            assert "private-connection-value" not in response.text

    run(check())


def test_bootstrap_refuses_duplicate_and_records_audit(database_dsn):
    password = "t-" + uuid4().hex[:24]
    user_id = bootstrap_administrator(database_dsn, f"  {USERNAME.upper()} ", "员工", password)
    with pytest.raises(ValueError, match="员工账号已存在"):
        bootstrap_administrator(database_dsn, USERNAME, "其他名称", "t-" + uuid4().hex[:24])
    with pytest.raises(ValueError, match="用户名须为"):
        bootstrap_administrator(database_dsn, "admin@example.test", "其他名称", password)
    with psycopg.connect(database_dsn) as connection:
        account = connection.execute("SELECT id, username, display_name, password_hash FROM app_users").fetchone()
        assert account[:3] == (user_id, USERNAME, "员工")
        assert password not in account[3]
        assert connection.execute("SELECT action, object_id FROM audit_events").fetchall() == [
            ("bootstrap_admin", str(user_id)),
        ]


def test_encrypted_email_password_and_one_use_questions(database_dsn):
    password = "t-" + uuid4().hex[:24]
    uid = bootstrap_administrator(database_dsn, USERNAME, "登录验证", password)
    with psycopg.connect(database_dsn) as conn:
        conn.execute("UPDATE app_users SET email = 'employee@example.com' WHERE id = %s", (uid,))
    app = create_app(replace(read_settings({"DATABASE_URL": TEST_DATABASE}), database_url=database_dsn))
    credentials = {"username": "Employee@EXAMPLE.COM", "password": password}

    async def check():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as first,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as second,
        ):
            for client in (first, second):
                client.headers["Origin"] = ORIGIN
                client.headers["X-CSRF-Token"] = (await client.get("/api/v1/auth/csrf")).json()["data"]["csrf_token"]
            path = "/api/v1/auth/login"
            body = await encrypted_credentials(first, credentials)
            assert password not in str(body)
            assert (await first.post(path, json=credentials)).status_code == 422
            assert (await second.post(path, json=body)).status_code == 400
            assert (await first.post(path, json={**body, "answer": 999})).status_code == 400
            assert (await first.post(path, json=body)).status_code == 400
            tampered = await encrypted_credentials(first, credentials)
            tampered["encrypted_password"] = "!" + tampered["encrypted_password"][1:]
            assert (await first.post(path, json=tampered)).status_code == 400
            expired = await encrypted_credentials(first, credentials)
            with psycopg.connect(database_dsn) as conn:
                conn.execute("UPDATE login_questions SET expires_at = now()")
            assert (await first.post(path, json=expired)).status_code == 400
            assert (await password_login(first, json=credentials)).status_code == 200

    run(check())


def test_login_cookie_csrf_and_independent_session_revocation(database_dsn):
    password = "t-" + uuid4().hex[:24]
    user_id = bootstrap_administrator(database_dsn, USERNAME, "测试管理员", password)
    user = {"id": str(user_id), "username": USERNAME, "display_name": "测试管理员", "role": "admin", "status": "active"}
    settings = replace(read_settings({"DATABASE_URL": TEST_DATABASE}), database_url=database_dsn, port=5715)
    app = create_app(settings)

    async def csrf(client) -> str:
        response = await client.get("/api/v1/auth/csrf")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        return response.json()["data"]["csrf_token"]

    async def check():
        async with app.router.lifespan_context(app):
            async with (
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as first,
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as second,
            ):
                assert (await first.get("/api/v1/auth/session")).status_code == 401
                credentials = {"username": f"  {USERNAME.upper()} ", "password": password}
                pre_token = await csrf(first)
                assert first.cookies.get(PREAUTH_COOKIE)
                payload = await encrypted_credentials(first, credentials, {"Origin": ORIGIN, "X-CSRF-Token": pre_token})
                assert (await first.post("/api/v1/auth/login", headers={"Origin": ORIGIN}, json=payload)).status_code == 403
                assert (await first.post("/api/v1/auth/login", headers={
                    "Origin": "https://other.example.test", "X-CSRF-Token": pre_token,
                }, json=payload)).status_code == 403
                wrong = await password_login(first, headers={
                    "Origin": ORIGIN, "X-CSRF-Token": pre_token,
                }, json={"username": USERNAME, "password": "wrong"})
                assert (wrong.status_code, wrong.json()["code"]) == (401, "INVALID_CREDENTIALS")
                assert wrong.json()["message"] == "用户名或密码不正确。"
                for client, token in [(first, pre_token), (second, await csrf(second))]:
                    response = await password_login(client, headers={
                        "Origin": ORIGIN, "X-CSRF-Token": token,
                    }, json=credentials)
                    assert response.status_code == 200
                    assert response.json()["data"]["user"] == user
                    flags = response.headers.get_list("set-cookie")[0]
                    assert all(flag in flags for flag in ["HttpOnly", "Secure", "SameSite=lax", "Path=/api/v1"])
                    assert "Max-Age=604800" in flags.split("; ")
                    assert not client.cookies.get(PREAUTH_COOKIE)
                first_session = first.cookies.get(SESSION_COOKIE)
                second_session = second.cookies.get(SESSION_COOKIE)
                assert first_session and second_session and first_session != second_session
                session = (await second.get("/api/v1/auth/session")).json()["data"]
                assert session["user"] == user
                assert set(session["capabilities"]) == {"catalog.read", "team.manage", *ALL_OPERATIONS, *ALL_PAGES}
                assert set(session["pages"]) == ALL_PAGES
                logins = await second.get("/api/v1/audit-events", params={"scope": "security", "action": "login"})
                assert logins.status_code == 200, logins.text
                login_records = logins.json()["data"]
                assert "login" in login_records["available_actions"] and login_records["total"] == 2
                assert all(
                    row["actor"] == {"id": str(user_id), "name": "测试管理员", "kind": "employee"}
                    and row["outcome"] == "success" and row["occurred_at"]
                    for row in login_records["items"]
                )
                assert (await second.get("/api/v1/audit-events", params={"action": "login"})).json()["data"]["total"] == 0
                with psycopg.connect(database_dsn) as verification:
                    rows = verification.execute(
                        "SELECT token_digest, expires_at - created_at FROM user_sessions"
                    ).fetchall()
                    assert {row[0] for row in rows} == {cookie_digest(first_session), cookie_digest(second_session)}
                    assert all(lifetime == timedelta(days=7) for _, lifetime in rows)
                assert (await first.post("/api/v1/auth/logout", headers={
                    "Origin": ORIGIN, "X-CSRF-Token": pre_token,
                })).status_code == 403
                assert (await first.post("/api/v1/auth/logout", headers={
                    "Origin": ORIGIN, "X-CSRF-Token": await csrf(first),
                })).status_code == 204
                assert not first.cookies.get(SESSION_COOKIE)
                assert (await first.post("/api/v1/auth/logout", headers={"Origin": ORIGIN})).status_code == 204
                assert (await first.get("/api/v1/auth/session", headers={
                    "Cookie": f"{SESSION_COOKIE}={first_session}",
                })).status_code == 401
                assert (await second.get("/api/v1/auth/session")).status_code == 200
                with psycopg.connect(database_dsn) as connection:
                    connection.execute(
                        "UPDATE app_users SET auth_version = auth_version + 1 WHERE id = %s",
                        (user_id,),
                    )
                assert (await second.get("/api/v1/auth/session")).status_code == 401
        with psycopg.connect(database_dsn) as connection:
            rows = connection.execute("SELECT action, COUNT(*) FROM audit_events GROUP BY action").fetchall()
            assert dict(rows) == {"bootstrap_admin": 1, "login": 2, "login_failed": 1, "logout": 1}

    run(check())


def test_admin_creates_members_and_editor_can_only_change_own_password(database_dsn):
    admin_password = "t-" + uuid4().hex[:24]
    editor_password = "t-" + uuid4().hex[:24]
    replacement_password = "t-" + uuid4().hex[:24]
    reset_password = "t-" + uuid4().hex[:24]
    admin_id = bootstrap_administrator(database_dsn, USERNAME, "测试管理员", admin_password)
    settings = replace(read_settings({"DATABASE_URL": TEST_DATABASE}), database_url=database_dsn)
    app = create_app(settings)
    users_path = "/api/v1/team/users"
    password_path = "/api/v1/me/password"
    session_path = "/api/v1/auth/session"

    async def write_headers(client):
        response = await client.get("/api/v1/auth/csrf")
        assert response.status_code == 200
        return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["data"]["csrf_token"]}

    async def login(client, username, password):
        return await password_login(client, headers=await write_headers(client), json={
            "username": username, "password": password,
        })

    async def check():
        transport = httpx.ASGITransport(app=app)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=transport, base_url=ORIGIN) as admin,
            httpx.AsyncClient(transport=transport, base_url=ORIGIN) as editor,
            httpx.AsyncClient(transport=transport, base_url=ORIGIN) as second_editor,
        ):
            assert (await admin.get(users_path)).status_code == 401
            assert (await login(admin, USERNAME, admin_password)).status_code == 200
            entry = {"username": "  Editor.01 ", "password": editor_password}
            assert (await admin.post(users_path, headers={"Origin": ORIGIN}, json=entry)).status_code == 403
            admin_headers = await write_headers(admin)
            response = await admin.post(users_path, headers=admin_headers, json=entry)
            assert response.status_code == 201
            assert editor_password not in response.text and "password_hash" not in response.text
            member = response.json()["data"]
            assert set(member) == {"id", "username", "display_name", "role", "status", "created_at", "updated_at"}
            assert (member["username"], member["display_name"], member["role"], member["status"]) == (
                "editor.01", "editor.01", "editor", "active",
            )
            duplicate = await admin.post(users_path, headers=admin_headers, json=entry)
            assert (duplicate.status_code, duplicate.json()["code"]) == (409, "USERNAME_TAKEN")
            last_admin = await admin.patch(f"{users_path}/{admin_id}/access", headers=admin_headers, json={
                "version": 1, "role": "editor", "status": "active",
            })
            assert (last_admin.status_code, last_admin.json()["code"]) == (403, "ACCESS_DENIED")
            next_admin = await admin.post(users_path, headers=admin_headers, json={
                "username": "admin.02", "password": "t-" + uuid4().hex[:24], "role": "admin",
            })
            assert (next_admin.status_code, next_admin.json()["code"]) == (403, "ACCESS_DENIED")
            members = await admin.get(users_path, params={"q": "EDITOR", "role": "editor", "status": "active", "page_size": 10})
            assert members.status_code == 200
            listed = members.json()["data"]
            assert listed["total"] == 1 and listed["page_size"] == 10 and listed["items"][0]["id"] == member["id"]
            assert editor_password not in members.text and "password_hash" not in members.text

            for client in (editor, second_editor):
                assert (await login(client, member["username"], editor_password)).status_code == 200
            assert set((await editor.get(session_path)).json()["data"]["capabilities"]) == {"catalog.read", *ALL_OPERATIONS, *EDITOR_PAGES}
            brands = await editor.get("/api/v1/brands")
            assert brands.status_code == 200
            brand_id = brands.json()["data"]["items"][0]["id"]
            assert (await editor.get(users_path)).status_code == 403
            editor_headers = await write_headers(editor)
            draft_model = await editor.post(f"/api/v1/brands/{brand_id}/models", headers={
                **editor_headers, "Idempotency-Key": uuid4().hex,
            }, json={"factory_model": "TEST-STAFF-DRAFT", "brand_model": "专员测试型号"})
            assert draft_model.status_code == 201
            assert (await editor.post(users_path, headers=editor_headers, json={
                "username": "editor-raises-role", "password": "t-" + uuid4().hex[:24], "role": "admin",
            })).status_code == 403
            assert (await editor.post("/api/v1/brands", headers=editor_headers, json={})).status_code == 403
            publish_path = f"/api/v1/brands/{uuid4()}/batches/{uuid4()}/confirm-publish"
            assert (await editor.post(publish_path, headers=editor_headers, json={})).status_code == 403

            permissions_path = f'{users_path}/{member["id"]}/permissions'
            missing = await admin.get(f"{users_path}/{uuid4()}/permissions")
            assert (missing.status_code, missing.json()["code"]) == (404, "MEMBER_NOT_FOUND")
            initial = (await admin.get(permissions_path)).json()["data"]
            assert set(initial["permissions"]) == ALL_OPERATIONS
            assert set(initial["pages"]) == EDITOR_PAGES
            assert (await second_editor.get(permissions_path)).status_code == 403
            granted = ["variant.create", "batch.create"]
            requested_pages = ["page.brands", "page.models", "page.sites"]
            granted_pages = sorted(requested_pages)
            body = {"version": initial["version"], "permissions": granted, "pages": requested_pages}
            assert (await editor.put(permissions_path, headers=editor_headers, json=body)).status_code == 403
            assert (await admin.put(permissions_path, headers=admin_headers, json={**body, "permissions": ["team.manage"]})).status_code == 422
            assert (await admin.put(permissions_path, headers=admin_headers, json={**body, "pages": ["team.manage"]})).status_code == 422
            updated = await admin.put(permissions_path, headers=admin_headers, json=body)
            assert updated.status_code == 200
            assert set(updated.json()["data"]["permissions"]) == set(granted)
            assert sorted(updated.json()["data"]["pages"]) == granted_pages
            assert not any(item["required"] for item in updated.json()["data"]["available_pages"])
            preserved = await admin.put(permissions_path, headers=admin_headers, json={
                "version": updated.json()["data"]["version"], "permissions": granted,
            })
            assert preserved.json()["data"] == updated.json()["data"]
            assert (await admin.put(permissions_path, headers=admin_headers, json=body)).status_code == 409
            assert (await admin.put(f"{users_path}/{admin_id}/permissions", headers=admin_headers, json=body)).status_code == 403
            session = (await editor.get(session_path)).json()["data"]
            assert session["capabilities"] == ["catalog.read", "variant.create", *granted_pages]
            assert session["pages"] == granted_pages
            assert (await editor.get("/api/v1/brands")).status_code == 200
            sites = await editor.get("/api/v1/brand-domains")
            assert sites.status_code == 200 and sites.json()["data"]["total"] == 6
            site = sites.json()["data"]["items"][0]
            site_path = f"/api/v1/brands/{site['brand_id']}/domains/{site['id']}"
            assert (await editor.get(site_path)).status_code == 200
            assert (await editor.patch(site_path, headers=editor_headers, json={"platform": "shopify"})).status_code == 403
            assert (await editor.post(f"{site_path}/verify", headers=editor_headers)).status_code == 403
            assert (await editor.post(f"/api/v1/brands/{site['brand_id']}/domains", headers=editor_headers, json={
                "host": "service.acceptance-check.com", "platform": "custom", "official_site_url": "https://example.com",
            })).status_code == 403
            blocked = await editor.post(f"/api/v1/brands/{brand_id}/models", headers={
                **editor_headers, "Idempotency-Key": uuid4().hex,
            }, json={"brand_model": "不得写入的测试型号"})
            assert (blocked.status_code, blocked.json()["code"]) == (403, "ACCESS_DENIED")
            assert (await second_editor.post("/api/v1/file-upload-sessions", headers=await write_headers(second_editor), json={})).status_code == 403

            change = {"current_password": editor_password, "new_password": replacement_password}
            assert (await editor.post(password_path, headers={"Origin": ORIGIN}, json=change)).status_code == 403
            invalid = await editor.post(password_path, headers=editor_headers, json={**change, "current_password": "wrong"})
            assert (invalid.status_code, invalid.json()["code"]) == (403, "CURRENT_PASSWORD_INVALID")
            assert (await editor.post(password_path, headers=editor_headers, json={**change, "new_password": editor_password})).status_code == 422
            changed = await editor.post(password_path, headers=editor_headers, json=change)
            assert changed.status_code == 204 and not editor.cookies.get(SESSION_COOKIE)
            assert (await second_editor.get(session_path)).status_code == 401
            assert (await admin.get(session_path)).status_code == 200
            assert (await login(editor, member["username"], editor_password)).status_code == 401
            assert (await login(editor, member["username"], replacement_password)).status_code == 200
            access_path = f'{users_path}/{member["id"]}/access'
            reset_path = f'{users_path}/{member["id"]}/reset-password'
            access = {"version": updated.json()["data"]["version"], "role": "editor", "status": "disabled"}
            assert (await editor.patch(access_path, headers=await write_headers(editor), json=access)).status_code == 403
            disabled = await admin.patch(access_path, headers=admin_headers, json=access)
            assert disabled.status_code == 200
            assert (await editor.get(session_path)).status_code == 401
            assert (await login(editor, member["username"], replacement_password)).status_code == 401
            assert (await admin.post(reset_path, headers=admin_headers, json={"password": reset_password})).status_code == 204
            assert (await admin.patch(access_path, headers=admin_headers, json={
                **access, "version": disabled.json()["data"]["version"], "status": "active",
            })).status_code == 200
            assert (await login(editor, member["username"], reset_password)).status_code == 200
        with psycopg.connect(database_dsn) as connection:
            account = connection.execute(
                "SELECT password_hash, auth_version FROM app_users WHERE id = %s", (member["id"],),
            ).fetchone()
            assert account[0].startswith("scrypt-v1$") and reset_password not in account[0] and account[1] == 5
            audit = connection.execute("""
                SELECT action, actor_id, changes FROM audit_events
                WHERE object_id = %s ORDER BY occurred_at
            """, (member["id"],)).fetchall()
            assert audit == [
                ("member_create", admin_id, {"after": {"username": "editor.01", "role": "editor", "status": "active"}}),
                ("member_permissions_update", admin_id, {
                    "before": {"username": "editor.01", "permissions": sorted(ALL_OPERATIONS), "pages": sorted(EDITOR_PAGES)},
                    "after": {"username": "editor.01", "permissions": sorted(granted), "pages": granted_pages},
                }),
                ("password_change", UUID(member["id"]), {}),
                ("member_access_update", admin_id, {
                    "before": {"username": "editor.01", "role": "editor", "status": "active"},
                    "after": {"username": "editor.01", "role": "editor", "status": "disabled"},
                }),
                ("member_password_reset", admin_id, {}),
                ("member_access_update", admin_id, {
                    "before": {"username": "editor.01", "role": "editor", "status": "disabled"},
                    "after": {"username": "editor.01", "role": "editor", "status": "active"},
                }),
            ]

    run(check())


def test_local_backends_on_different_ports_keep_independent_sessions(database_dsn):
    password = "t-" + uuid4().hex[:24]
    bootstrap_administrator(database_dsn, USERNAME, "测试管理员", password)
    settings = replace(read_settings({
        "DATABASE_URL": TEST_DATABASE, "PBDMPS_ALLOW_INSECURE_LOCAL_AUTH": "1",
    }), database_url=database_dsn)
    primary = create_app(settings)
    preview = create_app(replace(settings, port=5715))
    primary_origin = "http://127.0.0.1:5666"
    preview_origin = "http://127.0.0.1:5776"
    session_path = "/api/v1/auth/session"
    credentials = {"username": USERNAME, "password": password}

    async def auth_headers(client, origin):
        response = await client.get(f"{origin}/api/v1/auth/csrf")
        assert response.status_code == 200
        return {"Origin": origin, "X-CSRF-Token": response.json()["data"]["csrf_token"]}

    async def check():
        async with (
            primary.router.lifespan_context(primary),
            preview.router.lifespan_context(preview),
            httpx.AsyncClient(mounts={
                primary_origin: httpx.ASGITransport(app=primary),
                preview_origin: httpx.ASGITransport(app=preview),
            }) as browser,
        ):
            primary_headers = await auth_headers(browser, primary_origin)
            preview_headers = await auth_headers(browser, preview_origin)
            assert browser.cookies.get(PREAUTH_COOKIE)
            assert browser.cookies.get(f"{PREAUTH_COOKIE}_5715")
            first_login = await password_login(browser, base=primary_origin, headers=primary_headers, json=credentials)
            assert first_login.status_code == 200
            primary_session = (await browser.get(primary_origin + session_path)).json()["data"]["id"]
            assert (await browser.get(preview_origin + session_path)).status_code == 401

            preview_login = await password_login(browser, base=preview_origin, headers=preview_headers, json=credentials)
            assert preview_login.status_code == 200
            assert browser.cookies.get(SESSION_COOKIE)
            assert browser.cookies.get(f"{SESSION_COOKIE}_5715")
            assert (await browser.get(preview_origin + session_path)).status_code == 200
            preview_logout = await browser.post(f"{preview_origin}/api/v1/auth/logout", headers=await auth_headers(browser, preview_origin))
            assert preview_logout.status_code == 204
            assert (await browser.get(preview_origin + session_path)).status_code == 401

            with psycopg.connect(database_dsn) as verification:
                verification.execute("""
                    UPDATE user_sessions
                    SET created_at = created_at - interval '16 minutes',
                        last_seen_at = last_seen_at - interval '16 minutes',
                        expires_at = expires_at - interval '16 minutes'
                    WHERE id = %s
                """, (primary_session,))
            session = await browser.get(primary_origin + session_path)
            assert session.status_code == 200
            assert session.json()["data"]["id"] == primary_session
            assert not browser.cookies.get(f"{SESSION_COOKIE}_5715")

    run(check())


def test_login_attempt_limit_is_persisted_without_raw_identifiers(database_dsn, monkeypatch):
    from app.modules.auth import routes

    fixed_time = datetime(2026, 12, 3, 2, 0, 10, tzinfo=timezone.utc)

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed_time.astimezone(tz) if tz else fixed_time.replace(tzinfo=None)

    monkeypatch.setattr(routes, "datetime", FixedDateTime)
    settings = replace(read_settings({"DATABASE_URL": TEST_DATABASE}), database_url=database_dsn)
    app = create_app(settings)
    bucket = f"account:{cookie_digest(USERNAME).hex()}"
    with psycopg.connect(database_dsn) as connection:
        connection.execute("""
            INSERT INTO auth_login_limits (bucket, window_start, attempts) VALUES (%s, %s, 6)
        """, (bucket, fixed_time.replace(second=0)))

    async def check():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
                csrf = (await client.get("/api/v1/auth/csrf")).json()["data"]["csrf_token"]
                result = await password_login(client, headers={
                    "Origin": ORIGIN, "X-CSRF-Token": csrf,
                }, json={"username": f"  {USERNAME.upper()} ", "password": "wrong"})
                assert (result.status_code, result.json()["code"]) == (429, "RATE_LIMITED")
                assert result.headers["Retry-After"] == "50"

    run(check())
    with psycopg.connect(database_dsn) as connection:
        assert connection.execute("SELECT bucket, attempts FROM auth_login_limits WHERE bucket NOT LIKE 'question:%'").fetchall() == [(bucket, 6)]
