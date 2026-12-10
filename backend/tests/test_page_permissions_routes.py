from uuid import uuid4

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


async def assert_denied(client, path, page):
    response = await client.get(path)
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "PAGE_ACCESS_DENIED"
    assert page in response.json()["details"]["missing_pages"]


def test_page_guard_denies_full_catalog_but_allows_batch_selectors(database_dsn):
    async def check():
        async with catalog_users(database_dsn) as (admin, editor, user_id):
            brand = await brand_row(admin, "charmast")
            prefix = f"{BRANDS}/{brand['id']}"
            model_path, model, variant = await sample(admin, prefix)
            await grant_pages(admin, user_id, ("page.batches",))

            assert (await editor.get(f"{prefix}/batches")).status_code == 200
            assert (await editor.get("/api/v1/catalog/owners")).status_code == 200
            assert (await editor.get("/api/v1/catalog/content-layout")).status_code == 200
            assert (await editor.get("/api/v1/files")).status_code == 200
            assert (await editor.post("/api/v1/file-upload-sessions", json={})).json()["code"] == "ACCESS_DENIED"
            assert (await editor.get(f"{model_path}/variants/{variant['id']}/batch-defaults")).status_code == 200
            for path, page in [
                (BRANDS, "page.brands"),
                (f"{prefix}/profile-draft", "page.brands"),
                (f"{prefix}/models", "page.models"),
                (model_path, "page.models"),
                (f"{model_path}/variants", "page.models"),
                (f"{model_path}/scan-page-preview", "page.models"),
                (f"{prefix}/product-templates", "page.templates"),
                ("/api/v1/batch-links", "page.links"),
                ("/api/v1/audit-events", "page.audit"),
                ("/api/v1/dashboard/summary", "page.workspace"),
            ]:
                await assert_denied(editor, path, page)

            brand_options = (await editor.get("/api/v1/catalog/brand-options")).json()["data"]["items"]
            assert set(brand_options[0]) == {"id", "code", "internal_name", "status", "public_name", "primary_domain"}
            model_options = (await editor.get(f"{prefix}/model-options")).json()["data"]["items"]
            assert model_options == [{
                key: model[key] for key in ("id", "brand_model", "factory_model", "model_key", "status")
            }]
            variant_urls = f"{prefix}/model-options/{model['id']}/variant-options"
            variant_option = (await editor.get(f"{variant_urls}/{variant['id']}")).json()["data"]
            assert variant_option == {key: variant[key] for key in ("id", "color_name", "color_key", "status")}

            await grant_pages(admin, user_id, ("page.links",))
            assert (await editor.get("/api/v1/batch-links")).status_code == 200
            assert (await editor.get(f"{prefix}/model-options")).status_code == 200
            await assert_denied(editor, f"{prefix}/batches", "page.batches")
            await assert_denied(editor, "/api/v1/catalog/owners", "page.batches")

            await grant_pages(admin, user_id, ("page.audit",))
            assert (await editor.get("/api/v1/audit-events")).status_code == 200
            assert (await editor.get("/api/v1/audit-events", params={"scope": "security"})).status_code == 403
            await assert_denied(editor, f"{prefix}/model-options", "page.models")
            assert (await admin.get("/api/v1/audit-events", params={"scope": "security"})).status_code == 200

    run(check())


def test_import_precheck_reports_missing_batch_page_without_writing(database_dsn):
    async def check():
        async with catalog_users(database_dsn) as (admin, editor, user_id):
            brand = await brand_row(admin, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            await grant_pages(admin, user_id, ("page.models",), (
                "model.import", "model.create", "model.content.edit", "variant.create", "batch.create",
            ))
            row = await preview_product(editor, models, "黑色")
            assert any("批次列表" in issue for issue in row["errors"])
            result = await editor.post(
                f"{models}/import", json={"items": [confirmed(row)]}, headers={"Idempotency-Key": uuid4().hex},
            )
            assert result.status_code == 403 and result.json()["code"] == "PAGE_ACCESS_DENIED", result.text
            assert (await editor.get(models)).json()["data"]["total"] == 0

    run(check())
