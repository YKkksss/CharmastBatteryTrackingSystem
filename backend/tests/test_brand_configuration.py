from base64 import b64encode
from contextlib import asynccontextmanager
from dataclasses import replace
from io import BytesIO
from uuid import uuid4

import httpx
import psycopg
from login_helpers import password_login
import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from app.config import read_settings
from app.errors import ApiError
from app.main import create_app
from app.modules.auth.bootstrap import bootstrap_administrator
from app.modules.auth.super_admin import assign_super_admin
from app.modules.catalog.logos import normalized_logo
from test_staff_authentication import ORIGIN, TEST_DATABASE, database_dsn, run


BRANDS = "/api/v1/brands"
INITIAL = {
    "charmast": ("charmast.com", "#46BDCB"),
    "vrurc": ("vrurcpower.com", "#2189ff"),
    "veger": ("vegerpower.com", "#0FA0FA"),
    "orfeika": ("orfeika.com", "#1B489B"),
    "coowisty": ("coowisty.com", "#df581e"),
    "viyisi": ("viyisilife.com", "#000000"),
}


@pytest.mark.parametrize("source_format", ("JPEG", "PNG", "WEBP", "BMP", "GIF", "TIFF", "AVIF", "ICO"))
def test_logo_raster_formats_normalize_to_png(source_format):
    source = BytesIO()
    with Image.new("RGB", (64, 48), (20, 150, 15)) as logo:
        settings = {"sizes": [(64, 48)]} if source_format == "ICO" else {}
        logo.save(source, format=source_format, **settings)
    with Image.open(BytesIO(normalized_logo(source.getvalue()))) as saved:
        assert saved.format == "PNG" and saved.size == (64, 48)
        assert saved.mode == "RGBA" and saved.getpixel((24, 20))[1] > 100


def test_logo_gif_keeps_first_frame():
    animated = BytesIO()
    with Image.new("RGB", (16, 16), "red") as first, Image.new("RGB", (16, 16), "blue") as second:
        first.save(animated, format="GIF", save_all=True, append_images=[second], duration=50)
    with Image.open(BytesIO(normalized_logo(animated.getvalue()))) as saved:
        assert saved.getpixel((0, 0)) == (255, 0, 0, 255)
        assert not saved.is_animated


def test_svg_logo_rasterizes_internal_vector_references():
    source = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">
        <defs><rect id="logo" width="50" height="50"/><linearGradient id="brand">
        <stop offset="0" stop-color="green"/><stop offset="1" stop-color="green"/>
        </linearGradient></defs><style>.brand { fill: url(#brand); }</style><use class="brand" href="#logo"/>
    </svg>'''
    with Image.open(BytesIO(normalized_logo(source))) as saved:
        assert saved.format == "PNG" and saved.size == (512, 256)
        assert saved.getpixel((90, 90)) == (0, 128, 0, 255)
        assert saved.getpixel((480, 90))[3] == 0


@pytest.mark.parametrize("source", (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="2049" height="10"/>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><use href="https://example.test/logo.svg"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><image href="file:///logo.png"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><style>@import "https://example.test/style.css";</style></svg>',
    b'<!DOCTYPE svg [<!ENTITY name "sample">]><svg xmlns="http://www.w3.org/2000/svg">&name;</svg>',
))
def test_svg_logo_rejects_unsafe_or_oversized_input(source):
    with pytest.raises(ApiError) as failure:
        normalized_logo(source)
    assert failure.value.status_code == 422


@asynccontextmanager
async def brand_client(dsn, *, settings=None, super_admin=False, password=None):
    if password is None:
        password = "local-" + uuid4().hex[:24]
    user_id = bootstrap_administrator(dsn, "brand-admin", "品牌管理员", password)
    if super_admin:
        assign_super_admin(dsn, "brand-admin")
    settings = replace(settings or read_settings({"DATABASE_URL": TEST_DATABASE}), database_url=dsn)
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            assert (await client.get(BRANDS)).status_code == 401
            token = (await client.get("/api/v1/auth/csrf")).json()["data"]["csrf_token"]
            response = await password_login(client, headers={"Origin": ORIGIN, "X-CSRF-Token": token},
                json={"username": "brand-admin", "password": password},
            )
            assert response.status_code == 200
            token = (await client.get("/api/v1/auth/csrf")).json()["data"]["csrf_token"]
            client.headers.update({"Origin": ORIGIN, "X-CSRF-Token": token})
            yield client, user_id


def test_initial_brand_data_and_independent_draft_edits(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, user_id):
            result = await client.get(BRANDS)
            assert result.status_code == 200
            brands = result.json()["data"]["items"]
            assert {brand["code"] for brand in brands} == INITIAL.keys()
            for brand in brands:
                code, brand_id = brand["code"], brand["id"]
                domain, primary_color = INITIAL[code]
                assert brand["planned_domain"] == f"service.{domain}"
                assert brand["primary_domain"] is None and brand["domain_state"] == "pending"
                assert brand["public_name"] is None and brand["default_template_subject_id"]
                assert brand["draft_logo_file_id"] is None
                draft = await client.get(f"{BRANDS}/{brand_id}/profile-draft")
                assert draft.headers["etag"] == '"1"'
                assert draft.json()["data"] == {
                    "public_name": code, "official_website_url": f"https://{domain}",
                    "primary_color": primary_color, "logo_file_id": None, "version": 1,
                }
            brand = next(item for item in brands if item["code"] == "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            draft_path = f"{brand_path}/profile-draft"
            detail = await client.get(brand_path)
            assert detail.headers["etag"] == '"1"'
            assert (await client.patch(brand_path, json={"internal_name": "公司内名称"})).status_code == 428
            changed = await client.patch(
                brand_path, headers={"If-Match": detail.headers["etag"]},
                json={"internal_name": "公司内名称", "description": "内部分工"},
            )
            assert changed.status_code == 200 and changed.json()["data"]["internal_name"] == "公司内名称"
            assert changed.headers["etag"] == '"2"'
            stale = await client.patch(
                brand_path, headers={"If-Match": '"1"'}, json={"internal_name": "不应覆盖"},
            )
            assert stale.status_code == 412
            assert (await client.get(draft_path)).json()["data"]["public_name"] == "charmast"
            for invalid in ({"public_name": "Charmast"}, {"official_website_url": "http://example.test"}):
                rejected = await client.patch(draft_path, headers={"If-Match": '"1"'}, json=invalid)
                assert rejected.status_code == 422
            draft = await client.patch(
                draft_path, headers={"If-Match": '"1"'},
                json={"official_website_url": "https://example.test/company", "primary_color": "#1234AB"},
            )
            assert draft.status_code == 200 and draft.headers["etag"] == '"2"'
            assert draft.json()["data"]["primary_color"] == "#1234AB"
            assert (await client.get(brand_path)).json()["data"]["public_name"] is None
            assert (await client.get(f"{BRANDS}/{uuid4()}/profile-draft")).status_code == 404
            with psycopg.connect(database_dsn) as connection:
                events = dict(connection.execute(
                    "SELECT action, count(*) FROM audit_events WHERE actor_id = %s AND brand_id = %s GROUP BY action",
                    (user_id, brand["id"]),
                ).fetchall())
                assert events == {"brand_update": 1, "brand_profile_update": 1}

    run(check())


def test_expand_workspaces_and_keep_logo_private_and_versioned(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            body = {"code": "new-brand", "internal_name": "新品牌"}
            headers = {"Idempotency-Key": str(uuid4())}
            created = await client.post(BRANDS, json=body, headers=headers)
            assert created.status_code == 201
            replay = await client.post(BRANDS, json=body, headers=headers)
            assert replay.status_code == 201 and replay.json()["data"] == created.json()["data"]
            conflict = await client.post(BRANDS, json={**body, "internal_name": "重放时改名"}, headers=headers)
            assert conflict.status_code == 409
            brand = created.json()["data"]
            assert all(brand[key] is None for key in ("primary_domain", "planned_domain", "public_name"))
            all_brands = (await client.get(BRANDS)).json()["data"]
            assert all_brands["total"] == 7
            other_id = next(item["id"] for item in all_brands["items"] if item["code"] == "veger")
            draft_path = f"{BRANDS}/{brand['id']}/profile-draft"
            draft = await client.get(draft_path)
            assert draft.headers["etag"] == '"1"' and draft.json()["data"]["public_name"] is None
            content = BytesIO()
            metadata = PngInfo()
            metadata.add_text("staff-note", "only for test")
            with Image.new("RGBA", (600, 300), "#46bdcb") as image:
                image.save(content, format="PNG", pnginfo=metadata)
            valid_headers = {"If-Match": '"1"', "Content-Type": "image/jpg"}
            assert (await client.put(f"{draft_path}/logo", headers=valid_headers, content=b"not an image")).status_code == 422
            assert (await client.put(f"{draft_path}/logo", headers=valid_headers, content=b"x" * (2 * 1024 * 1024 + 1))).status_code == 413
            uploaded = await client.put(f"{draft_path}/logo", headers=valid_headers, content=content.getvalue())
            assert uploaded.status_code == 200 and uploaded.headers["etag"] == '"2"'
            logo = uploaded.json()["data"]["logo_file_id"]
            assert logo
            duplicate = await client.put(
                f"{draft_path}/logo", headers={**valid_headers, "If-Match": '"2"'}, content=content.getvalue(),
            )
            assert duplicate.status_code == 200 and duplicate.json()["data"]["logo_file_id"] == logo
            logo_path = f"{draft_path}/logo-files/{logo}"
            preview = await client.get(logo_path)
            assert preview.headers["content-type"] == "image/png"
            assert preview.headers["cache-control"] == "private, no-store"
            with Image.open(BytesIO(preview.content)) as image:
                assert image.size == (512, 256) and "staff-note" not in image.info
            other_path = f"{BRANDS}/{other_id}/profile-draft"
            assert (await client.get(f"{other_path}/logo-files/{logo}")).status_code == 404
            assert (await client.patch(other_path, headers={"If-Match": '"1"'}, json={"logo_file_id": logo})).status_code == 404
            anonymous = await client.get(logo_path, headers={"Cookie": ""})
            assert anonymous.status_code == 401
            removed = await client.patch(
                draft_path, headers={"If-Match": duplicate.headers["etag"]}, json={"logo_file_id": None},
            )
            assert removed.status_code == 200 and removed.json()["data"]["logo_file_id"] is None
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute("SELECT count(*) FROM public.brand_logo_files").fetchone() == (1,)
                assert connection.execute(
                    "SELECT count(*) FROM public.content_revisions WHERE logo_file_id = %s", (logo,),
                ).fetchone()[0] >= 1

    run(check())


def test_brand_settings_save_rolls_back_on_conflict_and_keeps_names_independent(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, user_id):
            content = BytesIO()
            with Image.new("RGBA", (20, 20), "#46bdcb") as image:
                image.save(content, format="PNG")
            payload = {
                "code": "bundle-test", "description": None,
                "profile": {"public_name": "初始公开名称"},
                "logo": {"content_type": "image/jpeg", "data": b64encode(content.getvalue()).decode("ascii")},
            }
            headers = {"Idempotency-Key": uuid4().hex}
            created = await client.post(f"{BRANDS}/settings", json=payload, headers=headers)
            assert created.status_code == 201, created.json()
            brand = created.json()["data"]
            assert brand["internal_name"] == "初始公开名称" and brand["public_name"] is None
            brand_path = f"{BRANDS}/{brand['id']}"
            draft_path = f"{brand_path}/profile-draft"
            settings_path = f"{brand_path}/settings"
            draft = (await client.get(draft_path)).json()["data"]
            assert draft["logo_file_id"] and draft["version"] == 2
            assert brand["draft_logo_file_id"] == draft["logo_file_id"]
            listing = (await client.get(BRANDS, params={"q": payload["code"]})).json()["data"]["items"]
            assert len(listing) == 1 and listing[0]["draft_logo_file_id"] == draft["logo_file_id"]
            replay = await client.post(f"{BRANDS}/settings", json=payload, headers=headers)
            assert replay.status_code == 201 and replay.json()["data"] == brand
            with psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    UPDATE public.brand_create_requests SET response_data = response_data - 'draft_logo_file_id'
                    WHERE actor_id = %s AND request_key = %s
                """, (user_id, headers["Idempotency-Key"]))
            legacy_replay = await client.post(f"{BRANDS}/settings", json=payload, headers=headers)
            assert legacy_replay.status_code == 201 and legacy_replay.json()["data"] == brand
            assert (await client.get(draft_path)).json()["data"] == draft
            mismatch = await client.post(
                f"{BRANDS}/settings", headers=headers,
                json={**payload, "profile": {"public_name": "另一个公开名称"}},
            )
            assert mismatch.status_code == 409

            changes = {
                "workspace_version": brand["version"], "profile_version": draft["version"],
                "internal_name": "内部项目名", "description": "仅员工可见",
                "profile": {"public_name": "更新后的公开名", "logo_file_id": None},
            }
            stale = await client.put(settings_path, json={**changes, "profile_version": 1})
            assert stale.status_code == 412
            assert (await client.get(brand_path)).json()["data"] == brand
            assert (await client.get(draft_path)).json()["data"] == draft
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute(
                    "SELECT count(*) FROM audit_events WHERE actor_id = %s AND brand_id = %s AND action = 'brand_update'",
                    (user_id, brand["id"]),
                ).fetchone() == (0,)
            bad_image = await client.put(settings_path, json={
                **changes, "profile": {"public_name": "更新后的公开名"},
                "logo": {"content_type": "image/png", "data": "bm90IGEgcG5n"},
            })
            assert bad_image.status_code == 422
            assert (await client.get(brand_path)).json()["data"] == brand

            saved = await client.put(settings_path, json=changes)
            assert saved.status_code == 200 and saved.json()["data"]["internal_name"] == "内部项目名"
            assert saved.json()["data"]["draft_logo_file_id"] is None
            after = (await client.get(draft_path)).json()["data"]
            assert after["logo_file_id"] is None and after["public_name"] == "更新后的公开名"
            changed_public = await client.put(settings_path, json={
                "workspace_version": saved.json()["data"]["version"], "profile_version": after["version"],
                "description": "仅员工可见", "profile": {"public_name": "再次更新公开名"},
            })
            assert changed_public.status_code == 200 and changed_public.json()["data"]["internal_name"] == "内部项目名"
            current = (await client.get(draft_path)).json()["data"]
            assert current["public_name"] == "再次更新公开名"
            with Image.new("RGB", (20, 20), "#e78a42") as image:
                replacement = BytesIO()
                image.save(replacement, format="PNG")
            replaced = await client.put(settings_path, json={
                "workspace_version": saved.json()["data"]["version"], "profile_version": current["version"],
                "description": "仅员工可见", "profile": {"public_name": current["public_name"]},
                "logo": {"content_type": "image/png", "data": b64encode(replacement.getvalue()).decode("ascii")},
            })
            assert replaced.status_code == 200
            new_logo = replaced.json()["data"]["draft_logo_file_id"]
            assert new_logo and new_logo != brand["draft_logo_file_id"]
            listing = (await client.get(BRANDS, params={"q": payload["code"]})).json()["data"]["items"]
            assert len(listing) == 1 and listing[0]["draft_logo_file_id"] == new_logo
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute("SELECT count(*) FROM public.brand_logo_files").fetchone() == (2,)

    run(check())
