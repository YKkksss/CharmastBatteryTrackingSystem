from asyncio import gather
from contextlib import AsyncExitStack
from uuid import uuid4

import httpx
import psycopg
import pytest

from app.modules.auth import super_admin_transfer
from login_helpers import seal_password
from test_brand_configuration import brand_client
from test_catalog_operation_permissions import login
from test_member_hierarchy import USERS
from test_staff_authentication import ORIGIN, database_dsn, run


SESSION = "/api/v1/auth/session"
EMAIL = "owner@example.com"


async def create_member(owner, username="successor", role="admin"):
    password = "Aa9-" + uuid4().hex[:19]
    response = await owner.post(USERS, json={"username": username, "password": password, "role": role})
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"], password


def mailbox(database_dsn, owner_id, monkeypatch):
    with psycopg.connect(database_dsn) as conn:
        conn.execute("UPDATE app_users SET email=%s WHERE id=%s", (EMAIL, owner_id))
    sent = []

    def capture(settings, recipient, action, code):
        assert recipient == EMAIL
        sent.append(code)

    monkeypatch.setattr(super_admin_transfer, "send_code", capture)
    return sent


async def request_proof(owner, path, method, version, *, password=None, sent=None):
    options = {"method": method, "version": version}
    result = await owner.post(path + "/request", json=options)
    assert result.status_code == 200, result.text
    data = result.json()["data"]
    proof = {**options, "challenge": data["challenge"]}
    if method == "password":
        proof["encrypted_password"] = seal_password(password, data["challenge"], data["public_key"])
    else:
        assert data["resend_after"] == 60 and len(sent) == 1
        proof["code"] = sent[0]
    return proof


@pytest.mark.parametrize("method", ["password", "email"])
def test_transfer_once_revokes_sessions_and_resets_grants(database_dsn, monkeypatch, method):
    async def check():
        password = "Aa9-" + uuid4().hex[:19]
        async with brand_client(database_dsn, super_admin=True, password=password) as (owner, uid), AsyncExitStack() as stack:
            target, target_password = await create_member(owner)
            sent = mailbox(database_dsn, uid, monkeypatch) if method == "email" else None
            grant = await owner.put(f"{USERS}/{target}/permissions", json={"version": 1, "pages": [], "permissions": []})
            assert grant.status_code == 200
            peers = []
            for user, secret in [("brand-admin", password), ("successor", target_password), ("successor", target_password)]:
                client = await stack.enter_async_context(httpx.AsyncClient(transport=owner._transport, base_url=ORIGIN))
                await login(client, user, secret)
                peers.append(client)

            path = f"{USERS}/{target}/transfer"
            proof = await request_proof(owner, path, method, grant.json()["data"]["version"], password=password, sent=sent)
            results = await gather(owner.post(path, json=proof), owner.post(path, json=proof))
            assert [r.json()["data"]["transferred"] for r in results if r.status_code == 200] == [True]
            assert sum(400 <= r.status_code < 500 for r in results) == 1
            for client in [owner, *peers]:
                assert (await client.get(SESSION)).status_code == 401

            with psycopg.connect(database_dsn) as conn:
                rows = conn.execute("""
                    SELECT id::text, role, operation_permissions, page_permissions FROM app_users ORDER BY role
                """).fetchall()
                assert rows == [(str(uid), "admin", None, None), (target, "super_admin", None, None)]
                assert conn.execute("SELECT count(*) FROM user_sessions WHERE revoked_at IS NULL").fetchone() == (0,)
                events = conn.execute("""
                    SELECT actor_id, object_id FROM audit_events
                    WHERE action='transfer_super_admin' AND outcome='success'
                """).fetchall()
                assert events == [(uid, target)]

    run(check())


def test_transfer_requires_current_owner_and_active_admin(database_dsn):
    async def check():
        password = "Aa9-" + uuid4().hex[:19]
        async with brand_client(database_dsn, super_admin=True, password=password) as (owner, uid), \
                httpx.AsyncClient(transport=owner._transport, base_url=ORIGIN) as admin:
            target, secret = await create_member(owner)
            await login(admin, "successor", secret)
            other, _ = await create_member(owner, "other-admin")
            editor, _ = await create_member(owner, "junior", "editor")
            path = f"{USERS}/{target}/transfer"
            options = {"method": "password", "version": 1}
            for member in (uid, editor):
                result = await owner.post(f"{USERS}/{member}/transfer/request", json=options)
                assert 400 <= result.status_code < 500
            assert (await admin.post(path + "/request", json=options)).status_code == 403
            wrong = await request_proof(owner, path, "password", 1, password=secret)
            assert 400 <= (await owner.post(path, json=wrong)).status_code < 500
            proof = await request_proof(owner, path, "password", 1, password=password)
            assert (await admin.post(path, json=proof)).status_code == 403
            assert 400 <= (await owner.post(f"{USERS}/{other}/transfer", json=proof)).status_code < 500
            stale = await request_proof(owner, path, "password", 1, password=password)
            disable = {"status": "disabled", "role": "admin", "version": 1}
            assert (await owner.patch(f"{USERS}/{target}/access", json=disable)).status_code == 200
            assert 400 <= (await owner.post(path, json=stale)).status_code < 500
            assert 400 <= (await owner.post(path + "/request", json={**options, "version": 2})).status_code < 500
            assert (await owner.get(SESSION)).json()["data"]["user"]["role"] == "super_admin"

    run(check())


@pytest.mark.parametrize("case", ["attempts", "expired", "changed"])
def test_transfer_email_is_limited_and_bound_to_owner(database_dsn, monkeypatch, case):
    async def check():
        async with brand_client(database_dsn, super_admin=True) as (owner, uid):
            target, _ = await create_member(owner)
            path = f"{USERS}/{target}/transfer"
            sent = mailbox(database_dsn, uid, monkeypatch)
            proof = await request_proof(owner, path, "email", 1, sent=sent)
            again = await owner.post(path + "/request", json={"method": "email", "version": 1})
            assert again.status_code == 429 and len(sent) == 1
            if case == "attempts":
                wrong = {**proof, "code": "000001" if proof["code"] == "000000" else "000000"}
                for _ in range(5):
                    assert 400 <= (await owner.post(path, json=wrong)).status_code < 500
            else:
                with psycopg.connect(database_dsn) as conn:
                    if case == "expired":
                        conn.execute("UPDATE super_admin_transfer_challenges SET expires_at=now()-interval '1 minute'")
                    else:
                        conn.execute("UPDATE app_users SET email='other@example.com' WHERE id=%s", (uid,))
            assert 400 <= (await owner.post(path, json=proof)).status_code < 500
            assert (await owner.get(SESSION)).json()["data"]["user"]["role"] == "super_admin"

    run(check())
