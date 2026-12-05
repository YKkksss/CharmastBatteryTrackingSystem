from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import psycopg

from app.modules.catalog.publication_page import render_page
from app.modules.catalog.publication_worker import approved_files
from test_batch_attachments import attachment, upload_file
from test_batch_delete_and_audit import reserve_address
from test_batch_links import brand_row, verify_existing_domain
from test_batch_publication import publication_batch, read_preview, submit
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import sample
from test_file_library import config, pdf_bytes, png_bytes
from test_staff_authentication import database_dsn, run


async def response_data(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["data"]


def content_form():
    return {
        "locale": "en", "basic_info": {"product_name": "Reference battery", "rated_capacity": "5000 mAh"},
        "attachments": [], "content": {
            "order": ["basic", "composition", "reports"],
            "sections": {
                "summary": {"fields": {"heading": {"value": "Battery handbook"}}},
                "composition": {"groups": {"components": [
                    {"id": str(uuid4()), "values": {"name": "Copper", "proportion": "12%"}},
                    {"id": str(uuid4()), "visible": False, "values": {"name": "Hidden material"}},
                ]}},
                "reports": {"visible": False},
                "safety": {"groups": {"warnings": [{"id": str(uuid4()), "values": {"text": "<script>literal sample</script>"}}]}},
            },
        },
    }


def test_product_template_lists_search_and_paginate_across_brands(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            first_brand = await brand_row(client, "charmast")
            second_brand = await brand_row(client, "veger")
            catalog = "/api/v1/catalog/product-templates"
            name = "Shared template name"
            input_rows = [(first_brand, name, "Alpha"), (second_brand, name, "Beta")]
            input_rows.extend((first_brand, f"Pagination example {index}", "") for index in range(9))
            templates = []
            for brand, template_name, description in input_rows:
                response = await client.post(
                    f"{BRANDS}/{brand['id']}/product-templates",
                    json={**content_form(), "name": template_name, "description": description},
                    headers={"Idempotency-Key": uuid4().hex},
                )
                templates.append(await response_data(response, 201))

            page_one = await response_data(await client.get(catalog, params={"page_size": 10}))
            page_two = await response_data(await client.get(catalog, params={"page_size": 10, "page": 2}))
            assert page_one["total"] == page_two["total"] == 11
            assert len(page_one["items"]) == 10 and len(page_two["items"]) == 1
            assert [item["id"] for page in (page_one, page_two) for item in page["items"]] == [
                item["id"] for item in reversed(templates)
            ]
            assert (await response_data(await client.get(catalog, params={"q": name})))["total"] == 2
            matches = await response_data(await client.get(catalog, params={"q": "Beta"}))
            assert [item["brand_id"] for item in matches["items"]] == [second_brand["id"]]
            scoped = f"{BRANDS}/{first_brand['id']}/product-templates"
            matches = await response_data(await client.get(scoped, params={"q": name}))
            assert [item["id"] for item in matches["items"]] == [templates[0]["id"]]
            assert (await response_data(await client.get(scoped, params={"q": "Beta"})))["total"] == 0
            client.cookies.clear()
            assert (await client.get(catalog)).status_code == 401

    run(check())


def test_product_template_versions_and_batch_editor_share_the_public_renderer(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), emergency_publication_languages={"charmast": ("en",)})
        async with brand_client(database_dsn, settings=settings) as (client, _):
            layout = await response_data(await client.get("/api/v1/catalog/content-layout"))
            assert len(layout["sections"]) == 13
            brand = await brand_row(client, "charmast")
            other = await brand_row(client, "veger")
            prefix = f"{BRANDS}/{brand['id']}"
            model_path, model, variant = await sample(client, prefix)
            other_model, _, _ = await sample(client, f"{BRANDS}/{other['id']}")
            photo = await upload_file(client, database_dsn, tmp_path, brand["id"], "battery.png", "image/png", png_bytes("navy"))
            document = await upload_file(client, database_dsn, tmp_path, brand["id"], "report.pdf", "application/pdf", pdf_bytes())
            refs = [{**attachment(photo, "Product image"), "role": "product_image"},
                    {**attachment(document, "Hidden report"), "role": "report"}]
            source = content_form()
            source["attachments"] = refs
            body = {**source, "name": "Reusable battery", "description": "Initial version"}
            key = {"Idempotency-Key": uuid4().hex}
            first_template = await response_data(await client.post(f"{prefix}/product-templates", json=body, headers=key), 201)
            replay = await response_data(await client.post(f"{prefix}/product-templates", json=body, headers=key), 201)
            assert replay == first_template
            selection = {"template_id": first_template["id"]}
            assert (await client.put(f"{other_model}/product-template", json=selection, headers={"If-Match": '"1"'})).status_code == 404
            linked = await response_data(await client.put(f"{model_path}/product-template", json=selection, headers={"If-Match": '"1"'}))
            assert linked["product_template_id"] == first_template["id"] and linked["version"] == model["version"] + 1
            defaults = await response_data(await client.get(f"{model_path}/variants/{variant['id']}/batch-defaults"))
            assert defaults["source"]["revision_id"] == first_template["revision_id"]
            assert defaults["source"]["kind"] == "product_template"
            first_batch, first_path = await publication_batch(client, brand, variant, "TEMPLATE-A")
            assert first_batch["source"]["revision_id"] == first_template["revision_id"]
            first = await response_data(await client.get(f"{first_path}/draft/content"))
            assert first["basic_info"]["rated_capacity"] == "5000 mAh"
            assert [item["role"] for item in first["attachments"]] == ["product_image", "report"]

            edited = deepcopy(body)
            edited["basic_info"]["rated_capacity"] = "8000 mAh"
            edited["content"]["sections"]["composition"]["groups"]["components"][0]["values"]["name"] = "Nickel"
            template_path = f"{prefix}/product-templates/{first_template['id']}"
            second_template = await response_data(await client.put(template_path, json=edited, headers={"If-Match": '"1"'}))
            assert second_template["version"] == 2
            assert (await client.put(template_path, json=edited, headers={"If-Match": '"1"'})).status_code == 412
            _, second_path = await publication_batch(client, brand, variant, "TEMPLATE-B")
            second = await response_data(await client.get(f"{second_path}/draft/content"))
            assert second["basic_info"]["rated_capacity"] == "8000 mAh"
            assert second["batch"]["source"]["revision_id"] == second_template["revision_id"]
            assert await response_data(await client.get(f"{first_path}/draft/content")) == first

            live = await response_data(await client.post(f"{first_path}/draft/content-preview", json=source))
            assert "Battery handbook" in live["html"] and "Copper" in live["html"] and "class=\"hero\"" in live["html"]
            assert "Hidden report" not in live["html"] and "Hidden material" not in live["html"]
            assert "&lt;script&gt;literal sample" in live["html"] and '<img class="published-image"' in live["html"]
            invalid = deepcopy(source)
            invalid["attachments"][0]["role"] = "declaration"
            assert (await client.put(f"{first_path}/draft/content", json=invalid, headers={"If-Match": '"1"'})).status_code == 422
            assert await response_data(await client.get(f"{first_path}/draft/content")) == first
            source["basic_info"]["rated_capacity"] = "4900 mAh"
            saved = await response_data(await client.put(f"{first_path}/draft/content", json=source, headers={"If-Match": '"1"'}))
            assert saved["version"] == 2 and saved["batch"]["source"]["revision_id"] == first_template["revision_id"]
            assert (await client.put(f"{first_path}/draft/content", json=source, headers={"If-Match": '"1"'})).status_code == 412

            verify_existing_domain(database_dsn, brand["id"])
            await reserve_address(client, brand, first_batch)
            preview = await read_preview(client, first_path)
            assert [item["slot_key"] for item in preview["attachments"]] == [refs[0]["slot_key"]]
            confirmed = await response_data(await submit(client, first_path, preview), 201)
            with psycopg.connect(database_dsn) as connection:
                reviewed = connection.execute("""
                    SELECT review_data FROM public.emergency_publication_confirmations WHERE id = %s
                """, (confirmed["id"],)).fetchone()[0]
                files = approved_files(connection, {"brand_id": brand["id"], "draft_revision_id": saved["revision_id"]}, reviewed)
                assert list(files) == [refs[0]["slot_key"]]
            page = render_page(reviewed, {refs[0]["slot_key"]: "files/product.png"}).decode()
            assert "4900 mAh" in page and "Copper" in page and "Battery handbook" in page
            assert all(item not in page for item in ("Hidden material", "Hidden report", "Nickel", "<script>literal"))

    run(check())
