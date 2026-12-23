from uuid import uuid4

import psycopg

from app.modules.auth.permissions import EDITOR_PAGES
from test_batch_links import brand_row
from test_brand_configuration import BRANDS
from test_catalog_entries import sample
from test_catalog_operation_permissions import catalog_users
from test_model_import import confirmed, preview_product
from test_staff_authentication import database_dsn, run


async def grant_pages(admin, user_id, pages, permissions=()):
    path = f"/api/v1/team/users/{user_id}/permissions"
    current = (await admin.get(path)).json()["data"]
    response = await admin.put(path, json={
        "version": current["version"], "permissions": list(permissions), "pages": list(pages),
    })
    assert response.status_code == 200, response.text


def test_enabled_staff_can_read_business_pages_across_brands(database_dsn):
    async def check():
        async with catalog_users(database_dsn) as (admin, editor, user_id):
            brand = await brand_row(admin, "charmast")
            prefix = f"{BRANDS}/{brand['id']}"
            model_path, model, variant = await sample(admin, prefix)
            await grant_pages(admin, user_id, EDITOR_PAGES)

            assert (await editor.get(f"{prefix}/batches")).status_code == 200
            assert (await editor.get("/api/v1/catalog/owners")).status_code == 200
            assert (await editor.get("/api/v1/catalog/content-layout")).status_code == 200
            assert (await editor.get("/api/v1/files")).status_code == 200
            assert (await editor.post("/api/v1/file-upload-sessions", json={})).json()["code"] == "ACCESS_DENIED"
            assert (await editor.get(f"{model_path}/variants/{variant['id']}/batch-defaults")).status_code == 200
            for path in (
                f"{prefix}/profile-draft", f"{prefix}/models", model_path, f"{model_path}/variants",
                f"{model_path}/scan-page-preview", "/api/v1/batch-links",
                "/api/v1/audit-events", "/api/v1/dashboard/summary", "/api/v1/brand-domains",
                "/api/v1/analytics/visits?from_date=2026-12-01&to_date=2026-12-31",
            ):
                response = await editor.get(path)
                assert response.status_code == 200, (path, response.text)
            brands = (await editor.get(BRANDS)).json()["data"]["items"]
            assert len(brands) == 6
            for workspace in brands:
                assert (await editor.get(f"{BRANDS}/{workspace['id']}/profile-draft")).status_code == 200
                assert (await editor.get(f"{BRANDS}/{workspace['id']}/models")).status_code == 200
                assert (await editor.get(f"{BRANDS}/{workspace['id']}/batches")).status_code == 200

            brand_options = (await editor.get("/api/v1/catalog/brand-options")).json()["data"]["items"]
            assert set(brand_options[0]) == {"id", "code", "internal_name", "status", "public_name", "primary_domain"}
            model_options = (await editor.get(f"{prefix}/model-options")).json()["data"]["items"]
            assert model_options == [{
                key: model[key] for key in ("id", "brand_model", "factory_model", "model_key", "status")
            }]
            variant_urls = f"{prefix}/model-options/{model['id']}/variant-options"
            variant_option = (await editor.get(f"{variant_urls}/{variant['id']}")).json()["data"]
            assert variant_option == {key: variant[key] for key in ("id", "color_name", "color_key", "status")}

            assert (await editor.get("/api/v1/audit-events", params={"scope": "security"})).status_code == 403
            assert (await admin.get("/api/v1/audit-events", params={"scope": "security"})).status_code == 200
            assert (await editor.get("/api/v1/team/users")).status_code == 403
            assert set((await editor.get("/api/v1/auth/session")).json()["data"]["pages"]) == EDITOR_PAGES
            await grant_pages(admin, user_id, [])
            assert (await editor.get("/api/v1/auth/session")).json()["data"]["pages"] == []
            for path in (
                BRANDS, f"{prefix}/models", f"{prefix}/batches", "/api/v1/files", "/api/v1/brand-domains",
                "/api/v1/model-qr-codes", "/api/v1/audit-events", "/api/v1/dashboard/summary",
                "/api/v1/analytics/visits?from_date=2026-12-01&to_date=2026-12-31", "/api/v1/notifications",
            ):
                response = await editor.get(path)
                assert response.status_code == 403, (path, response.text)
            assert (await editor.get("/api/v1/me/profile")).status_code == 200

    run(check())


def test_import_respects_batch_page_until_explicitly_granted(database_dsn):
    async def check():
        async with catalog_users(database_dsn) as (admin, editor, user_id):
            brand = await brand_row(admin, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            operations = ("model.import", "model.create", "model.content.edit", "variant.create", "batch.create")
            with psycopg.connect(database_dsn) as connection:
                connection.execute(
                    "UPDATE public.app_users SET page_permissions = %s, operation_permissions = %s WHERE id = %s",
                    (["page.models"], list(operations), user_id),
                )
            row = await preview_product(editor, models, "黑色")
            assert any("建档批次" in issue for issue in row["errors"])
            result = await editor.post(
                f"{models}/import", json={"items": [confirmed(row)]}, headers={"Idempotency-Key": uuid4().hex},
            )
            assert result.status_code == 403 and result.json()["details"]["missing_permissions"] == ["batch.create"]
            assert (await editor.get(models)).json()["data"]["total"] == 0
            assert (await editor.get(f"{BRANDS}/{brand['id']}/batches")).status_code == 403

            await grant_pages(admin, user_id, ("page.models", "page.batches"), operations)
            row = await preview_product(editor, models, "黑色")
            assert not row["errors"]
            imported = await editor.post(
                f"{models}/import", json={"items": [confirmed(row)]}, headers={"Idempotency-Key": uuid4().hex},
            )
            assert imported.status_code == 201, imported.text

    run(check())
