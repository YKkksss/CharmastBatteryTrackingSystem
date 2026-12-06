import asyncio
from uuid import uuid4

import psycopg

from app.modules.catalog.entry_content import basic_info_view, entry_draft, save_entry_basics
from test_batch_attachments import attachment, upload_file
from test_batch_links import brand_row
from test_batch_publication import publication_batch
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_file_library import config, png_bytes
from test_product_content import content_form, response_data
from test_staff_authentication import database_dsn, run


def test_copy_model_freezes_current_data_and_creates_independent_colors(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, actor_id):
            brand = await brand_row(client, "charmast")
            prefix = f"{BRANDS}/{brand['id']}"
            model_path, model, color = await sample(client, prefix)
            silver = await create(client, f"{model_path}/variants", color_name="银色", color_key="silver")
            async with await psycopg.AsyncConnection.connect(database_dsn) as connection:
                row = await entry_draft(connection, brand["id"], "variant_default", silver["id"], locked=True)
                await save_entry_basics(connection, brand["id"], actor_id, row, {"rated_capacity": "6500 mAh"}, adopt=True)
                row = await entry_draft(connection, brand["id"], "variant_default", silver["id"], locked=True)
                await save_entry_basics(connection, brand["id"], actor_id, row, {"rated_capacity": "7000 mAh"})
            await publication_batch(client, brand, color, "ORIGINAL-ONLY")
            photo = await upload_file(client, database_dsn, tmp_path, brand["id"], "battery.png", "image/png", png_bytes("navy"))
            data = content_form()
            data["attachments"] = [{**attachment(photo, "Product photo"), "role": "product_image"}]
            templates_path = f"{prefix}/product-templates"
            template = await response_data(await client.post(
                templates_path, json={**data, "name": "Shared product data"}, headers={"Idempotency-Key": uuid4().hex},
            ), 201)
            await response_data(await client.put(f"{model_path}/product-template", json={"template_id": template["id"]},
                                                 headers={"If-Match": '"1"'}))

            copy_headers = {"Idempotency-Key": uuid4().hex}
            first, second = await asyncio.gather(
                client.post(f"{model_path}/copy", json={}, headers=copy_headers),
                client.post(f"{model_path}/copy", json={}, headers=copy_headers),
            )
            copied = await response_data(first, 201)
            assert copied == await response_data(second, 201)
            copied_path = f"{prefix}/models/{copied['id']}"
            assert first.headers["location"] == copied_path
            assert copied["brand_model"] == f'{model["brand_model"]}（副本）'
            assert copied["factory_model"] == model["factory_model"]
            assert copied["model_key"] != model["model_key"]
            assert copied["product_template_id"] == template["id"]
            assert copied["default_subject_id"] != model["default_subject_id"]
            assert (await client.post(f"{copied_path}/copy", headers=copy_headers)).status_code == 409

            copied_colors = (await response_data(await client.get(f"{copied_path}/variants")))["items"]
            assert {item["color_key"]: item["color_name"] for item in copied_colors} == {"dark": "深灰", "silver": "银色"}
            assert {item["id"] for item in copied_colors}.isdisjoint({color["id"], silver["id"]})
            copied_silver = next(item for item in copied_colors if item["color_key"] == "silver")
            inherited = await response_data(await client.get(f'{copied_path}/variants/{copied_silver["id"]}/batch-defaults'))
            assert inherited["source"]["kind"] == "variant_default"
            assert inherited["basic_info"]["rated_capacity"] == "6500 mAh"
            async with await psycopg.AsyncConnection.connect(database_dsn) as connection:
                copied_draft = await entry_draft(connection, brand["id"], "variant_default", copied_silver["id"])
            assert basic_info_view(copied_draft["source_data"])["rated_capacity"] == "7000 mAh"
            batches = await response_data(await client.get(f"{prefix}/batches", params={"model_id": copied["id"]}))
            assert batches["total"] == 0

            original = await response_data(await client.get(f"{model_path}/draft/content"))
            copy_content_path = f"{copied_path}/draft/content"
            current = await response_data(await client.get(copy_content_path))
            assert current["source"] == "model" and current["revision_id"] != original["revision_id"]
            for key in ("basic_info", "content", "attachments"):
                assert current[key] == original[key]
            data["basic_info"]["rated_voltage"] = "3.7 V"
            updated = await response_data(await client.put(copy_content_path, json=data,
                                                          headers={"If-Match": f'"{current["version"]}"'}))
            assert updated["basic_info"]["rated_voltage"] == "3.7 V"
            assert await response_data(await client.get(f"{model_path}/draft/content")) == original
            model_list = await response_data(await client.get(f"{prefix}/models"))
            assert model_list["total"] == 2

    run(check())
