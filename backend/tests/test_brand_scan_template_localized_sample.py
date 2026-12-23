from contextlib import AsyncExitStack
from uuid import UUID, uuid4

import psycopg
import pytest

from app.modules.catalog.scan_translation import system_translation_units, unit_options
from app.modules.translation.engine import register_translation_source, store_units
from test_batch_attachments import attachment, upload_file
from test_batch_links import brand_row
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS, brand_client
from test_brand_scan_templates import create_code, version
from test_catalog_entries import create
from test_file_library import config, pdf_bytes
from test_scan_translations import translation_patch
from test_staff_authentication import database_dsn, run


async def get_data(client, path):
    response = await client.get(path)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def seed_test_copy(client, database_dsn, path, scope, subject, locale, *, skip=()):
    progress = await get_data(client, path)
    original = progress["source_units"]
    source_locale = progress["source_locale"]
    system = system_translation_units(locale)
    translations = {key: system.get(key, f"{locale} {text}") for key, text in original.items() if key not in skip}
    async with await psycopg.AsyncConnection.connect(database_dsn) as connection:
        options = unit_options(source_locale, original)
        await register_translation_source(connection, scope, UUID(subject), source_locale, original, **options)
        await store_units(connection, scope, UUID(subject), source_locale, original, locale, translations, "automatic", **options)


async def manual_translation(client, path, locale, values):
    response = await client.patch(path, json=translation_patch(await get_data(client, path), locale, values))
    assert response.status_code == 200, response.text


@pytest.mark.parametrize(("sample_locale", "template_locale"), [("en", "zh-CN"), ("zh-CN", "en")])
def test_template_preview_combines_current_qr_translations_and_falls_back(database_dsn, tmp_path, sample_locale, template_locale):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path), super_admin=True) as (editor, _), AsyncExitStack() as stack:
            reviewer = await other_admin(editor, editor._transport, stack, "sample-language-reviewer")
            brand = (await brand_row(editor, "charmast"))["id"]
            other_brand = (await brand_row(editor, "veger"))["id"]
            base = f"{BRANDS}/{brand}"
            other_base = f"{BRANDS}/{other_brand}"
            model = await create(editor, f"{base}/models", brand_model="Language sample")
            other_model = await create(editor, f"{other_base}/models", brand_model="Other brand sample")
            collection = f"{base}/models/{model['id']}/qr-codes"
            other_collection = f"{other_base}/models/{other_model['id']}/qr-codes"
            code = await create_code(editor, collection)
            other_code = await create_code(editor, other_collection)
            qr = f"{collection}/{code['id']}"
            content_path, qr_translations = f"{qr}/content", f"{qr}/translations"
            other_path = f"{other_collection}/{other_code['id']}/content"
            other_original = await get_data(editor, other_path)
            file = await upload_file(editor, database_dsn, tmp_path, brand, "sample.pdf", "application/pdf", pdf_bytes())
            report = {**attachment(file, "Sample laboratory report"), "role": "report"}
            slot = report["slot_key"]
            component = str(uuid4())
            hidden = str(uuid4())
            section = "sections.composition"
            hidden_label = f"{section}.fields.{hidden}.label"
            hidden_value = f"{section}.fields.{hidden}.value"
            original = await editor.get(content_path)
            saved = await editor.put(content_path, headers=version(original), json={
                "locale": sample_locale, "basic_info": {"product_name": "Original sample battery", "rated_voltage": "7.31 V"},
                "content": {"sections": {"composition": {
                    "fields": {"description": {"value": "Sample material description"}},
                    "groups": {"components": [{"id": component, "values": {"name": "Original component", "proportion": "25%"}}]},
                    "custom": [{"id": hidden, "label": "Hidden sample label", "value": "Hidden sample value"}],
                }}},
                "attachments": [report],
            })
            assert saved.status_code == 200, saved.text

            root = f"{base}/scan-template"
            templates = f"{root}/templates"
            layout = {"h1": "原文模板 {{battery_model}}" if template_locale == "zh-CN" else "Original template {{battery_model}}",
                      "content_defaults": {}, "hidden_fields": {"composition": [hidden]}}
            created = await editor.post(templates, json={"name": "Preview language template", "layout": layout})
            assert created.status_code == 201, created.text
            template_id = created.json()["data"]["id"]
            template = f"{templates}/{template_id}"
            template_translations = f"{template}/translations"
            configured = await editor.post(template_translations, json={"source_locale": template_locale, "locales": []})
            assert configured.status_code == 200, configured.text
            if template_locale != "en":
                await seed_test_copy(editor, database_dsn, template_translations, "template", template_id, "en")
                await manual_translation(editor, template_translations, "en", {"layout.h1": "English template {{battery_model}}"})
            if sample_locale != "en":
                await seed_test_copy(editor, database_dsn, qr_translations, "qr", code["id"], "en", skip=(hidden_label, hidden_value))

            await seed_test_copy(editor, database_dsn, template_translations, "template", template_id, "de")
            await manual_translation(editor, template_translations, "de", {"layout.h1": "Deutsche Vorlage {{battery_model}}"})
            await seed_test_copy(editor, database_dsn, qr_translations, "qr", code["id"], "de", skip=(hidden_label, hidden_value))
            await manual_translation(editor, qr_translations, "de", {
                f"{section}.fields.description.value": "Geprüfte Materialbeschreibung",
                f"{section}.groups.components.rows.{component}.name": "Geprüfte Komponente",
                f"attachments.{slot}.display_name": "Geprüfter Prüfbericht",
            })
            qr_before = await get_data(editor, content_path)
            translations_before = await get_data(editor, qr_translations)

            async def preview(locale, *, endpoint=f"{root}/preview", payload=None):
                response = await editor.post(endpoint, params={"locale": locale}, json={
                    "sample_qr_id": code["id"], **(payload if payload is not None else {"layout": layout, "template_id": template_id}),
                })
                assert response.status_code == 200, response.text
                return response.json()["data"]

            def check_german(result):
                assert result["fallback"] is None
                assert result["requested_locale"] == result["rendered_locale"] == "de"
                assert {"en", "de"} <= set(result["locales"])
                html = result["html"]
                assert '<html lang="de">' in html and "<h1>Deutsche Vorlage Language sample</h1>" in html
                assert "Geprüfte Materialbeschreibung" in html and "<td>Geprüfte Komponente</td>" in html
                assert "Geprüfter Prüfbericht" in html and "/content" in html
                assert "7.31 V" in html and "<td>25%</td>" in html
                assert "Sample material description" not in html and "Hidden sample value" not in html

            check_german(await preview("de"))
            fallback = await preview("fr")
            assert fallback["fallback"] == "english" and fallback["rendered_locale"] == "en"
            assert fallback["requested_locale"] == "fr" and '<html lang="en">' in fallback["html"]
            missing_template = await preview("de", payload={
                "layout": {**layout, "h1": "修订后未翻译" if template_locale == "zh-CN" else "Untranslated new title"},
                "template_id": template_id,
            })
            assert missing_template["rendered_locale"] != "de" and missing_template["fallback"]
            assert "Deutsche Vorlage" not in missing_template["html"]
            confined = await editor.post(f"{other_base}/scan-template/preview", json={"layout": {}, "sample_qr_id": code["id"]})
            assert confined.status_code == 404, confined.text

            async def enable_layout(draft):
                submitted = await editor.post(f"{template}/reviews", headers=version(draft), json={
                    "operation": "content", "activate_on_approval": True,
                })
                assert submitted.status_code == 201, submitted.text
                review = submitted.json()["data"]["review"]["id"]
                approved = await reviewer.post(f"{template}/reviews/{review}/decision", headers=version(submitted),
                                               json={"decision": "approve"})
                assert approved.status_code == 200, approved.text
                return approved

            v1 = await enable_layout(await editor.get(template))
            v1_id = v1.json()["data"]["active_revision_id"]
            after_enable = await create_code(editor, collection)
            assert after_enable["template_revision_id"] == v1_id
            check_german(await preview("de", endpoint=f"{root}/revisions/{v1_id}/preview", payload={}))
            v2_draft = await editor.put(template, headers=version(v1), json={"layout": {**layout, "h1": "Andere Vorlage"}})
            v2 = await enable_layout(v2_draft)
            restored = await editor.post(f"{template}/revisions/{v1_id}/restore", headers=version(v2), json={})
            assert restored.status_code == 200, restored.text
            v3 = await enable_layout(restored)
            v3_id = v3.json()["data"]["active_revision_id"]
            after_restore = await create_code(editor, collection)
            assert after_restore["template_revision_id"] == v3_id
            assert after_restore["url"] != code["url"]
            check_german(await preview("de", endpoint=f"{root}/revisions/{v3_id}/preview", payload={}))
            assert await get_data(editor, content_path) == qr_before
            assert await get_data(editor, qr_translations) == translations_before
            assert await get_data(editor, other_path) == other_original
            result = await get_data(editor, collection)
            assert next(item["url"] for item in result["items"] if item["id"] == code["id"]) == code["url"]

    run(check())
