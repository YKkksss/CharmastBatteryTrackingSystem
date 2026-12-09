from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import psycopg
import pytest
from pydantic import ValidationError

from app.modules.catalog.entry_content import BASIC_FIELDS
from app.modules.catalog.product_content import (
    LAYOUT, NUMBERED_SECTIONS, ContentForm, PreviewProductContent, ProductContent,
    apply_form, form_from_document, project_content, visible_files,
)
from app.modules.catalog.publication_page import render_page
from app.modules.catalog.publication_worker import approved_files
from test_batch_attachments import attachment, upload_file
from test_batch_delete_and_audit import reserve_address
from test_batch_links import brand_row, verify_existing_domain
from test_batch_publication import publication_batch, read_preview, submit
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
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


def test_draft_projection_includes_all_empty_visible_fields_and_preserves_group_columns():
    document = {"product_content": {}}
    projection = project_content(document, [], {}, "en", BASIC_FIELDS, draft_preview=True)
    sections = {item["key"]: item for item in projection["sections"]}
    assert list(sections) == list(NUMBERED_SECTIONS)
    assert [item["number"] for item in sections.values()] == [f"{number:02d}" for number in range(1, 13)]
    assert {row["key"] for row in sections["basic"]["rows"]} >= set(BASIC_FIELDS)
    assert all(not row["value"] for row in sections["basic"]["rows"])
    manufacturer_fields = next(item["fields"] for item in LAYOUT if item["key"] == "manufacturer")
    assert [row["key"] for row in sections["manufacturer"]["rows"]] == [entry["key"] for entry in manufacturer_fields]
    public_sections = {
        item["key"]: item for item in project_content(document, [], {}, "en", BASIC_FIELDS)["sections"]
    }
    assert public_sections["basic"]["rows"] == sections["basic"]["rows"]
    assert public_sections["manufacturer"]["rows"] == sections["manufacturer"]["rows"]
    assert not public_sections["composition"]["groups"]

    product_fields = {
        "sections": {
            "composition": {"groups": {"components": [{"id": str(uuid4()), "values": {"proportion": "5%"}}]}},
            "manufacturer": {"fields": {"name": {"value": "Example factory"}, "website": {"value": "https://"}}},
            "reports": {"groups": {"links": [{"id": str(uuid4()), "values": {"url": "invalid link"}}]}},
            "safety": {"custom": [{"id": str(uuid4()), "kind": "https", "value": "also invalid"}]},
        },
    }
    for key in ("manufacturer", "reports", "safety"):
        with pytest.raises(ValidationError, match="HTTPS"):
            ProductContent.model_validate({"sections": {key: product_fields["sections"][key]}})
    preview = PreviewProductContent.model_validate(product_fields)
    projection = project_content({"product_content": preview.model_dump(mode="json")}, [], {}, "en", BASIC_FIELDS,
                                 draft_preview=True)
    sections = {item["key"]: item for item in projection["sections"]}
    component = sections["composition"]["groups"][0]["rows"][0]
    assert component["values"] == {"name": "", "proportion": "5%", "note": ""}
    assert sections["manufacturer"]["rows"][0]["value"] == "Example factory"
    assert next(row for row in sections["manufacturer"]["rows"] if row["key"] == "website")["href"] is None
    assert sections["reports"]["groups"][0]["rows"][0]["href"] is None
    assert sections["safety"]["rows"][0]["href"] is None


def test_removed_sections_survive_storage_and_do_not_expose_attachments():
    assert "removed_sections" not in ProductContent().model_dump()
    form = ContentForm.model_validate({
        "locale": "en", "basic_info": {"rated_capacity": "5000 mAh"},
        "content": {
            "order": ["basic", "reports", "specifications"],
            "removed_sections": ["basic", "reports"],
            "sections": {"reports": {"title": "Deleted reports"}},
        },
    })
    document = apply_form({}, form)
    stored = form_from_document(document, "en")
    assert stored["content"]["removed_sections"] == ["basic", "reports"]
    assert stored["content"]["order"] == ["specifications"]
    assert "reports" not in stored["content"]["sections"]
    assert stored["basic_info"]["rated_capacity"] == "5000 mAh"
    assets = [{"role": "report"}, {"role": "product_image"}]
    assert visible_files(document, assets) == [{"role": "product_image"}]
    for draft in (False, True):
        projection = project_content(document, [{"key": "rated_capacity", "value": "5000 mAh"}], {}, "en", BASIC_FIELDS,
                                     draft_preview=draft)
        sections = projection["sections"]
        assert all(item["key"] not in {"basic", "reports"} for item in sections)
        assert sections[0]["key"] == "specifications" and sections[0]["number"] == "01"
        assert any(item["value"] == "5000 mAh" for item in sections[0]["rows"])


def test_template_live_preview_keeps_empty_sections_and_persists_removed_presets(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "coowisty")
            prefix = f"{BRANDS}/{brand['id']}"
            payload = {"locale": "en", "basic_info": {}, "attachments": [], "content": {}}
            live = await response_data(await client.post(f"{prefix}/product-template-preview", json=payload))
            assert all(item["en"] in live["html"] for item in LAYOUT if item["key"] != "summary")

            payload["content"] = {"removed_sections": ["manufacturer", "reports"]}
            payload["basic_info"]["country_of_origin"] = "Preview origin"
            live = await response_data(await client.post(f"{prefix}/product-template-preview", json=payload))
            assert "Preview origin" in live["html"] and 'id="manufacturer"' not in live["html"]
            payload["attachments"] = [{
                "slot_key": str(uuid4()), "file_version_id": str(uuid4()), "grant_id": str(uuid4()),
                "display_name": "Removed report", "role": "report",
            }]
            template = await response_data(await client.post(
                f"{prefix}/product-templates", json={**payload, "name": "Template with removed section"},
                headers={"Idempotency-Key": uuid4().hex},
            ), 201)
            saved = await response_data(await client.get(f"{prefix}/product-templates/{template['id']}"))
            assert saved["content"]["removed_sections"] == ["manufacturer", "reports"]
            assert saved["attachments"] == []

    run(check())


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


def test_model_scan_content_uses_bound_defaults_and_new_batches_only(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, _):
            brand = await brand_row(client, "charmast")
            other = await brand_row(client, "veger")
            prefix = f"{BRANDS}/{brand['id']}"
            model_path, model, variant = await sample(client, prefix)
            path = f"{model_path}/draft/content"
            scan_preview_path = f"{model_path}/scan-page-preview"
            legacy = await response_data(await client.patch(f"{model_path}/default-basics", json={
                "basic_info": {"rated_capacity": "3000 mAh"},
            }, headers={"If-Match": '"1"'}))
            initial = await response_data(await client.get(path))
            assert initial["basic_info"]["rated_capacity"] == "3000 mAh"
            assert initial["version"] == legacy["version"]
            assert initial["source"] == "model"
            assert initial["has_saved_content"] is False
            assert (await client.get(f"{BRANDS}/{other['id']}/models/{model['id']}/draft/content")).status_code == 404
            preview = (await response_data(await client.get(scan_preview_path)))["html"]
            assert preview.count('<section class="panel"') == len(NUMBERED_SECTIONS)
            for number, key in enumerate(NUMBERED_SECTIONS, 1):
                anchor = "documents" if key == "reports" else key
                assert f'id="{anchor}"><h2><span class="section-number">{number:02d}</span>' in preview
            assert '<dt>Postal code</dt><dd class="field-value">—</dd>' in preview
            assert '<dt>Warning</dt><dd class="field-value">—</dd>' in preview
            assert '<dt>HTTPS address</dt><dd class="field-value">—</dd>' in preview

            photo = await upload_file(client, database_dsn, tmp_path, brand["id"], "battery.png", "image/png", png_bytes("navy"))
            source = content_form()
            source["attachments"] = [{**attachment(photo, "Product photo"), "role": "product_image"}]
            template = await response_data(await client.post(f"{prefix}/product-templates", json={
                **source, "name": "Shared model template",
            }, headers={"Idempotency-Key": uuid4().hex}), 201)
            template_path = f"{prefix}/product-templates/{template['id']}"
            linked = await response_data(await client.put(f"{model_path}/product-template", json={
                "template_id": template["id"],
            }, headers={"If-Match": '"1"'}))
            seeded = await response_data(await client.get(path))
            assert seeded["source"] == "product_template"
            assert seeded["has_saved_content"] is False
            assert seeded["version"] == initial["version"] and seeded["revision_id"] == initial["revision_id"]
            assert seeded["basic_info"] == template["basic_info"] and seeded["attachments"] == template["attachments"]
            preview = (await response_data(await client.get(scan_preview_path)))["html"]
            file_link = f'/api/v1/files/{photo["file"]["id"]}/versions/{photo["version"]["id"]}/content'
            assert all(value in preview for value in (
                "Battery handbook", "5000 mAh", model["brand_model"], model["factory_model"],
                'href="about:srcdoc#basic"', 'href="about:srcdoc#manufacturer"', 'id="manufacturer"',
                f'src="{file_link}"', 'download="Product photo.png"',
            ))
            assert all(value not in preview for value in (
                'id="documents"', 'href="about:srcdoc#documents"', "Hidden material", "Batch number", "Manufactured", "<dt>Colour</dt>",
            ))
            assert (await client.get(f"{BRANDS}/{other['id']}/models/{model['id']}/scan-page-preview")).status_code == 404
            assert await response_data(await client.get(path)) == seeded
            _, old_path = await publication_batch(client, brand, variant, "BEFORE-MODEL-EDIT")
            old_batch = await response_data(await client.get(f"{old_path}/draft/content"))
            assert old_batch["batch"]["source"]["kind"] == "product_template"

            source["basic_info"]["rated_capacity"] = "7500 mAh"
            source["content"]["removed_sections"] = ["representative"]
            source["content"]["sections"]["manufacturer"] = {"fields": {
                "name": {"value": "Model supplier"}, "phone": {"value": "Hidden contact", "visible": False},
            }}
            live = await response_data(await client.post(f"{path}-preview", json=source))
            assert all(value in live["html"] for value in (
                model["brand_model"], model["factory_model"], "7500 mAh", "Model supplier",
            ))
            headers = {"If-Match": f'"{seeded["version"]}"'}
            saved = await response_data(await client.put(path, json=source, headers=headers))
            assert saved["version"] == seeded["version"] + 1 and saved["source"] == "model"
            assert saved["has_saved_content"] is True
            assert saved["model"]["version"] == linked["version"] + 1
            assert (await client.put(path, json=source, headers=headers)).status_code == 412
            preview = (await response_data(await client.get(scan_preview_path)))["html"]
            assert all(value in preview for value in ("7500 mAh", "Model supplier"))
            assert all(value not in preview for value in (
                "5000 mAh", "Hidden contact", 'id="representative"', 'href="about:srcdoc#representative"',
            ))

            _, new_path = await publication_batch(client, brand, variant, "AFTER-MODEL-EDIT")
            new_batch = await response_data(await client.get(f"{new_path}/draft/content"))
            assert new_batch["batch"]["source"]["kind"] == "model_default"
            assert new_batch["batch"]["source"]["revision_id"] == saved["revision_id"]
            assert new_batch["basic_info"]["rated_capacity"] == "7500 mAh"
            assert new_batch["content"]["sections"]["manufacturer"]["fields"]["name"]["value"] == "Model supplier"
            assert new_batch["attachments"] == saved["attachments"] == template["attachments"]
            assert await response_data(await client.get(f"{old_path}/draft/content")) == old_batch
            assert await response_data(await client.get(template_path)) == template

    run(check())


def test_optional_factory_model_survives_edits_and_batch_creation(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            path = f"{BRANDS}/{brand['id']}/models"
            model = await create(client, path, brand_model="M-01")
            assert model["factory_model"] == ""
            for invalid in ({"brand_model": ""}, {"brand_model": "M-02", "factory_model": "x" * 121}):
                response = await client.post(path, json=invalid, headers={"Idempotency-Key": uuid4().hex})
                assert response.status_code == 422
            detail = f"{path}/{model['id']}"
            variant = await create(client, f"{detail}/variants", color_name="黑色")
            batch, _ = await publication_batch(client, brand, variant, "NO-FACTORY")
            assert batch["factory_model"] == "" and batch["brand_model"] == "M-01"
            updated = await response_data(await client.patch(
                detail, json={"factory_model": "00076"}, headers={"If-Match": '"1"'},
            ))
            draft = f"{detail}/draft/content"
            headers = {"If-Match": '"1"'}
            source = content_form()
            for fields, expected in (({"brand_model": "M-02"}, "00076"), ({"brand_model": "M-02", "factory_model": ""}, "")):
                preview = await response_data(await client.post(f"{draft}-preview", json={**source, "model_identity": fields}))
                assert ("00076" in preview["html"]) == bool(expected)
                saved = await response_data(await client.put(draft, json={
                    **source, "save_content": False, "model_identity": {**fields, "version": updated["version"]},
                }, headers=headers))
                updated = saved["model"]
                assert updated["factory_model"] == expected and updated["brand_model"] == "M-02"

    run(check())


def test_model_scan_content_saves_identity_and_draft_atomically(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            prefix = f"{BRANDS}/{brand['id']}"
            model_path, model, _ = await sample(client, prefix)
            path = f"{model_path}/draft/content"
            source = content_form()
            template = await response_data(await client.post(f"{prefix}/product-templates", json={
                **source, "name": "Reusable identity example",
            }, headers={"Idempotency-Key": uuid4().hex}), 201)
            linked = await response_data(await client.put(f"{model_path}/product-template", json={
                "template_id": template["id"],
            }, headers={"If-Match": f'"{model["version"]}"'}))
            seeded = await response_data(await client.get(path))
            headers = {"If-Match": f'"{seeded["version"]}"'}

            names = {"brand_model": "New display model", "factory_model": "New factory model"}
            preview = await response_data(await client.post(f"{path}-preview", json={**source, "model_identity": names}))
            assert all(value in preview["html"] for value in names.values())
            assert await response_data(await client.get(path)) == seeded

            renamed = await response_data(await client.put(path, json={
                **source, "save_content": False, "model_identity": {**names, "version": linked["version"]},
            }, headers=headers))
            assert renamed["version"] == seeded["version"] and renamed["revision_id"] == seeded["revision_id"]
            assert renamed["model"]["version"] == linked["version"] + 1
            assert renamed["model"]["model_key"] == model["model_key"]
            assert renamed["source"] == "product_template" and not renamed["has_saved_content"]

            names = {"brand_model": "Final display model", "factory_model": "Final factory model"}
            source["basic_info"]["rated_capacity"] = "7500 mAh"
            pending = {**source, "model_identity": {**names, "version": renamed["model"]["version"]}}
            stale_identity = {**pending, "model_identity": {**names, "version": linked["version"]}}
            assert (await client.put(path, json=stale_identity, headers=headers)).status_code == 412
            stale_headers = {"If-Match": f'"{seeded["version"] + 1}"'}
            assert (await client.put(path, json=pending, headers=stale_headers)).status_code == 412
            assert await response_data(await client.get(path)) == renamed

            saved = await response_data(await client.put(path, json=pending, headers=headers))
            assert saved["version"] == seeded["version"] + 1 and saved["has_saved_content"]
            assert saved["model"]["version"] == renamed["model"]["version"] + 1
            assert saved["model"]["model_key"] == model["model_key"]
            assert all(saved["model"][name] == value for name, value in names.items())
            assert saved["basic_info"]["rated_capacity"] == "7500 mAh"

    run(check())


def test_product_template_versions_and_batch_editor_share_the_public_renderer(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), publication_review_required=False, emergency_publication_languages={"charmast": ("en",)})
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
            assert "<h1>Battery handbook</h1>" in live["html"] and "Copper" in live["html"]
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
