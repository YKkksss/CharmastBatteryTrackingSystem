from contextlib import AsyncExitStack
from uuid import uuid4

from app.modules.auth.permissions import ALL_OPERATIONS, ALL_PAGES
from test_batch_reviews import other_admin
from test_brand_configuration import brand_client
from test_staff_authentication import database_dsn, run


USERS = "/api/v1/team/users"


def test_admin_pages_and_operations_can_be_granted_independently(database_dsn):
    async def check():
        async with brand_client(database_dsn, super_admin=True) as (owner, owner_id), AsyncExitStack() as stack:
            admin = await other_admin(owner, owner._transport, stack, "limited-admin")
            admin_id = (await admin.get("/api/v1/auth/session")).json()["data"]["user"]["id"]
            path = f"{USERS}/{admin_id}/permissions"
            assert (await admin.get(path)).status_code == 403
            assert (await admin.get(f"{USERS}/{owner_id}/permissions")).status_code == 403
            initial = (await owner.get(path)).json()["data"]
            assert set(initial["pages"]) == ALL_PAGES
            update = {"permissions": initial["permissions"], "pages": [], "version": initial["version"]}
            assert (await owner.put(path, json=update)).status_code == 200
            assert (await owner.put(path, json=update)).status_code == 409
            for endpoint in (USERS, "/api/v1/files", "/api/v1/system/settings", "/api/v1/auth/login-events"):
                assert (await admin.get(endpoint)).status_code == 403
            session = (await admin.get("/api/v1/auth/session")).json()["data"]
            assert session["pages"] == [] and "file.upload" not in session["capabilities"]
            saved = (await owner.get(path)).json()["data"]
            assert saved["pages"] == [] and saved["permissions"] == initial["permissions"]
            pages = ["page.members", "page.files"]
            assert (await owner.put(path, json={**update, "version": saved["version"], "pages": pages})).status_code == 200
            assert (await admin.get("/api/v1/files")).status_code == 200
            restored = (await admin.get("/api/v1/auth/session")).json()["data"]
            assert "file.upload" in restored["capabilities"]
            body = {"username": "restricted-editor", "password": "Aa9-" + uuid4().hex[:19]}
            editor_id = (await owner.post(USERS, json=body)).json()["data"]["id"]
            target = f"{USERS}/{editor_id}/permissions"
            restricted = (await admin.get(target)).json()["data"]
            assert {item["code"] for item in restricted["available_pages"] if item["assignable"]} == {"page.files"}
            assert (await admin.put(target, json={**update, "version": restricted["version"]})).status_code == 403
            invalid = {**update, "pages": ["page.settings"], "version": restricted["version"]}
            assert (await owner.put(target, json=invalid)).status_code == 403
            valid = {**invalid, "pages": [page for page in restricted["pages"] if page != "page.files"]}
            assert (await admin.put(target, json=valid)).status_code == 200

    run(check())


def test_member_hierarchy_and_existing_sessions(database_dsn):
    async def check():
        async with brand_client(database_dsn, super_admin=True) as (owner, owner_id), AsyncExitStack() as stack:
            first = await other_admin(owner, owner._transport, stack, "admin-one")
            second = await other_admin(owner, owner._transport, stack, "admin-two")
            session = (await owner.get("/api/v1/auth/session")).json()["data"]
            assert session["user"]["role"] == "super_admin"
            assert set(session["capabilities"]) == {"catalog.read", "team.manage", *ALL_OPERATIONS, *ALL_PAGES}
            members = (await first.get(USERS)).json()["data"]["items"]
            assert members[0]["id"] == str(owner_id)
            assert (await owner.get(USERS, params={"role": "super_admin"})).json()["data"]["items"] == members[:1]
            password = {"password": "Aa9-" + uuid4().hex[:19]}
            for actor in (first, owner):
                assert (await actor.post(USERS, json={"username": "forbidden", "role": "super_admin", **password})).status_code == 422
            editor = (await first.post(USERS, json={"username": "junior", "role": "editor", **password})).json()["data"]
            access = {"version": 1, "role": "editor", "status": "disabled"}
            grant = {"version": 1, "permissions": ["model.create"]}
            for member in members:
                path = f"{USERS}/{member['id']}"
                assert (await first.patch(path + "/access", json=access)).status_code == 403
                assert (await first.put(path + "/permissions", json=grant)).status_code == 403
                if member["username"] != "admin-one":
                    assert (await first.post(path + "/reset-password", json=password)).status_code == 403
            assert (await second.get(USERS)).status_code == 200
            junior = f"{USERS}/{editor['id']}"
            promotion = {"version": 1, "role": "admin", "status": "active"}
            assert (await first.patch(junior + "/access", json=promotion)).status_code == 403
            assert (await owner.patch(junior + "/access", json=promotion)).status_code == 200
            assert (await first.patch(junior + "/access", json=access)).status_code == 403
            assert (await first.post(junior + "/reset-password", json=password)).status_code == 403
            assert (await owner.put(junior + "/permissions", json={**grant, "version": 2})).status_code == 200
            assert (await owner.patch(junior + "/access", json={**access, "version": 3})).status_code == 200
            assert (await first.put(junior + "/permissions", json={**grant, "version": 4})).status_code == 200
            peer = next(row["id"] for row in members if row["username"] == "admin-two")
            assert (await owner.post(f"{USERS}/{peer}/reset-password", json=password)).status_code == 204
            assert (await second.get(USERS)).status_code == 401
            assert (await owner.patch(f"{USERS}/{peer}/access", json={**access, "role": "admin"})).status_code == 200

    run(check())
