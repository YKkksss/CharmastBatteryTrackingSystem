from contextlib import AsyncExitStack
from uuid import uuid4

from app.modules.auth.permissions import ALL_OPERATIONS, ALL_PAGES
from test_batch_reviews import other_admin
from test_brand_configuration import brand_client
from test_staff_authentication import database_dsn, run


USERS = "/api/v1/team/users"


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
            assert (await owner.put(junior + "/permissions", json=grant)).status_code == 409
            assert (await owner.patch(junior + "/access", json={**access, "version": 2})).status_code == 200
            assert (await first.put(junior + "/permissions", json={**grant, "version": 3})).status_code == 200
            peer = next(row["id"] for row in members if row["username"] == "admin-two")
            assert (await owner.post(f"{USERS}/{peer}/reset-password", json=password)).status_code == 204
            assert (await second.get(USERS)).status_code == 401
            assert (await owner.patch(f"{USERS}/{peer}/access", json={**access, "role": "admin"})).status_code == 200

    run(check())
