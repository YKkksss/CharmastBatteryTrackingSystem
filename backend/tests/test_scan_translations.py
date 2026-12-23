from asyncio import gather
from contextlib import AsyncExitStack
from dataclasses import replace
from uuid import uuid4

import psycopg
import pytest

from app.config import PUBLICATION_LOCALES
from scan_translation_fixtures import fill_qr_test_translations
from test_batch_links import brand_row
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS, brand_client
from test_brand_scan_templates import create_code, version
from test_catalog_entries import create
from test_catalog_operation_permissions import catalog_users, grant
from test_file_library import config
from test_staff_authentication import database_dsn, run


def translation_patch(progress, locale, values):
    revisions = progress["revisions"].get(locale, {})
    return {
        "locale": locale,
        "values": values,
        "source_units": {key: progress["source_units"][key] for key in values},
        "expected_revisions": {key: revisions.get(key) for key in values},
    }


async def latest_audit(client, object_id, action):
    endpoint = "/api/v1/audit-events"
    result = await client.get(endpoint, params={"object_id": object_id, "action": action})
    assert result.status_code == 200
    event = result.json()["data"]["items"][0]
    detail = await client.get(f"{endpoint}/{event['id']}")
    assert detail.status_code == 200
    return detail.json()["data"]


def test_qr_audit_records_changed_titles_layout_and_manual_translation(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, operator_id):
            brand = (await brand_row(client, "charmast"))["id"]
            model = await create(client, f"{BRANDS}/{brand}/models", brand_model="审计字段样本")
            collection = f"{BRANDS}/{brand}/models/{model['id']}/qr-codes"
            code = await create_code(client, collection)
            qr = f"{collection}/{code['id']}"
            original = await client.get(f"{qr}/content")
            page = original.json()["data"]
            payload = {
                "locale": "zh-CN", "basic_info": page["basic_info"], "attachments": [],
                "title_overrides": {"h1": "旧标题"},
                "layout": {"colors": {"heading": "#000000"},
                           "home_url": "https://example.test/old?x-amz-signature=private-fixture"},
                "content": {"sections": {"safety": {"title": "安全", "groups": {"warnings": [
                    {"id": str(uuid4()), "values": {"text": "旧正文"}},
                ]}}}},
            }
            saved = await client.put(f"{qr}/content", headers=version(original), json=payload)
            assert saved.status_code == 200, saved.text
            payload["title_overrides"]["h1"] = "新标题"
            payload["layout"]["colors"]["heading"] = "#111111"
            payload["layout"]["home_url"] = "https://example.test/new?token=private-fixture"
            payload["content"]["sections"]["safety"]["groups"]["warnings"][0]["values"]["text"] = "新正文"
            updated = await client.put(f"{qr}/content", headers=version(saved), json=payload)
            assert updated.status_code == 200, updated.text

            audit = await latest_audit(client, code["id"], "model_qr_content_update")
            assert audit["actor"]["id"] == str(operator_id)
            changes = {tuple(row["path"]): (row["before"]["value"], row["after"]["value"]) for row in audit["field_changes"]}
            assert changes[("title_overrides", "h1")] == ("旧标题", "新标题")
            assert changes[("layout", "colors", "heading")] == ("#000000", "#111111")
            assert changes[("sections", "safety", "groups", "warnings", "1", "values", "text")] == ("旧正文", "新正文")
            assert changes[("layout", "home_url")] == ("https://example.test/old", "https://example.test/new")
            assert "private-fixture" not in str(audit)

            endpoint = f"{qr}/translations"
            progress = (await client.get(endpoint)).json()["data"]
            previous = await client.patch(endpoint, json=translation_patch(progress, "en", {"layout.h1": "Old heading"}))
            assert previous.status_code == 200, previous.text
            edited = await client.patch(endpoint, json=translation_patch(
                previous.json()["data"], "en", {"layout.h1": "New heading"},
            ))
            assert edited.status_code == 200, edited.text
            audit = await latest_audit(client, code["id"], "model_qr_translation_edit")
            assert audit["field_changes"] == [{
                "path": ["translations", "en", "layout.h1", "text"],
                "before": {"present": True, "value": "Old heading"},
                "after": {"present": True, "value": "New heading"},
            }]

    run(check())


@pytest.mark.parametrize("coverage", ["bilingual", "stale", "complete"])
def test_qr_translation_coordinates_draft_and_frozen_review(database_dsn, tmp_path, coverage):
    async def check():
        settings = replace(config(tmp_path), publication_review_required=True)
        async with brand_client(database_dsn, settings=settings, super_admin=True) as (owner, _), AsyncExitStack() as stack:
            reviewer = await other_admin(owner, owner._transport, stack, "translation-reviewer")
            brand = (await brand_row(owner, "charmast"))["id"]
            model = await create(owner, f"{BRANDS}/{brand}/models", brand_model="QR-DEMO-25")
            collection = f"{BRANDS}/{brand}/models/{model['id']}/qr-codes"
            code = await create_code(owner, collection)
            qr = f"{collection}/{code['id']}"
            endpoint = f"{qr}/translations"
            original = await owner.get(f"{qr}/content")
            payload = {key: original.json()["data"][key] for key in ("locale", "basic_info", "content", "attachments")}
            payload.update(locale="zh-CN", title_overrides={"h1": "电池 {{battery_model}}"})
            payload["basic_info"]["rated_capacity"] = "5000 mAh"
            payload["content"].setdefault("sections", {})["safety"] = {"visible": True, "title": "安全警告"}
            saved = await owner.put(f"{qr}/content", headers=version(original), json=payload)
            assert saved.status_code == 200, saved.text

            async def submit():
                return await owner.post(f"{qr}/reviews", headers=version(await owner.get(f"{qr}/content")))

            missing = await submit()
            assert missing.status_code == 409 and missing.json()["code"] == "SCAN_TRANSLATION_ENGLISH_REQUIRED"
            assert missing.json()["details"]["languages"][0]["locale"] == "en"
            response = await owner.post(endpoint, json={"locales": ["en"]})
            assert response.status_code == 200, response.text
            data = response.json()["data"]
            units = data["source_units"]
            assert len(data["languages"]) == 25
            assert {item["locale"] for item in data["languages"] if item["status"] == "queued"} == {"en"}
            assert "basic.rated_capacity" not in units
            assert units["sections.safety.title"] == "安全警告"
            assert units["layout.h1"] == "电池 {{battery_model}}"
            waiting = await submit()
            assert waiting.status_code == 409 and waiting.json()["code"] == "SCAN_TRANSLATION_RUNNING"

            stale_patch = translation_patch(data, "en", {"layout.h1": "Battery {{battery_model}}"})
            stale_patch["source_units"]["layout.h1"] = "先前的原文"
            stale = await owner.patch(endpoint, json=stale_patch)
            assert stale.status_code == 409 and stale.json()["code"] == "SCAN_TRANSLATION_SOURCE_CHANGED", stale.text
            invalid = await owner.patch(endpoint, json=translation_patch(data, "en", {"layout.h1": "Changed title"}))
            assert invalid.status_code == 422, invalid.text
            translations = {**units, "layout.h1": "Battery {{battery_model}}", "sections.safety.title": "Battery warnings"}
            result = await owner.patch(endpoint, json=translation_patch(data, "en", translations))
            assert result.status_code == 200, result.text
            english = await owner.get(f"{qr}/preview", params={"locale": "en"})
            assert english.status_code == 200, english.text
            html = english.json()["data"]["html"]
            assert '<html lang="en"' in html and "<h1>Battery QR-DEMO-25</h1>" in html and "5000 mAh" in html
            if coverage == "bilingual":
                submitted = await submit()
                assert submitted.status_code == 201, submitted.text
                frozen = await reviewer.get(f"{qr}/reviews/comparison", params={"locale": "en"})
                assert frozen.status_code == 200, frozen.text
                assert set(frozen.json()["data"]["locales"]) == {"zh-CN", "en"}
                return

            await fill_qr_test_translations(owner, database_dsn, qr)
            updated = await owner.put(f"{qr}/content", headers=version(await owner.get(f"{qr}/content")), json={
                **payload, "title_overrides": {"h1": "最新电池 {{battery_model}}"},
            })
            assert updated.status_code == 200, updated.text
            outdated = await submit()
            assert outdated.status_code == 409 and outdated.json()["code"] == "SCAN_TRANSLATION_ENGLISH_REQUIRED"
            assert outdated.json()["details"]["languages"][0]["status"] == "stale"
            preview = await owner.get(f"{qr}/preview", params={"locale": "en"})
            assert preview.status_code == 200, preview.text
            html = preview.json()["data"]["html"]
            assert '<html lang="en"' in html and '<h1>最新电池 QR-DEMO-25</h1>' in html
            assert '<h1>Battery QR-DEMO-25</h1>' not in html
            progress = (await owner.get(endpoint)).json()["data"]
            revised = await owner.patch(endpoint, json=translation_patch(
                progress, "en", {"layout.h1": "Current battery {{battery_model}}",
                                 "ui.top": "Return to page top"},
            ))
            assert revised.status_code == 200, revised.text
            if coverage == "complete":
                await fill_qr_test_translations(owner, database_dsn, qr)
            submitted = await submit()
            assert submitted.status_code == 201, submitted.text
            submission = submitted.json()["data"]
            assert submission["url"] == code["url"]
            frozen = await reviewer.get(f"{qr}/reviews/comparison", params={"locale": "en"})
            assert frozen.status_code == 200, frozen.text
            comparison = frozen.json()["data"]
            expected = PUBLICATION_LOCALES if coverage == "complete" else {"zh-CN", "en"}
            assert set(comparison["locales"]) == expected
            if coverage == "stale":
                assert any(row["status"] == "stale" for row in comparison["translation_progress"])
            assert comparison["locale"] == "en" and comparison["current_html"] is None
            assert {item["status"] for item in comparison["language_changes"]} == {"added"}
            assert "<h1>Current battery QR-DEMO-25</h1>" in comparison["proposed_html"]
            assert "Return to page top" in comparison["proposed_html"]
            assert {"section": "页面文案", "field": "回到顶部", "before": None,
                    "after": "Return to page top"} in comparison["changes"]
            review_center = f"/api/v1/model-qr-reviews/{submission['review_id']}"
            reviewed = await reviewer.get(review_center, params={"locale": "en"})
            assert reviewed.status_code == 200, reviewed.text
            assert reviewed.json()["data"]["comparison"] == comparison
            locked = await owner.patch(endpoint, json=translation_patch(
                revised.json()["data"], "en", {"layout.h1": "Edit {{battery_model}}"},
            ))
            assert locked.status_code == 409, locked.text

    run(check())


def test_new_qr_reuses_partial_template_translations_and_queues_only_missing_fields(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path), super_admin=True) as (owner, owner_id), AsyncExitStack() as stack:
            reviewer = await other_admin(owner, owner._transport, stack, "template-translation-reviewer")
            brand = (await brand_row(owner, "charmast"))["id"]
            base = f"{BRANDS}/{brand}"
            templates = f"{base}/scan-template/templates"
            draft = await owner.post(templates, json={"name": "Translation test", "layout": {"h1": "Battery {{battery_model}}"}})
            assert draft.status_code == 201, draft.text
            template = f"{templates}/{draft.json()['data']['id']}"
            progress = (await owner.get(f"{template}/translations")).json()["data"]
            units = progress["source_units"]
            waste_key = next(key for key, value in units.items() if value.startswith("Avoid deep discharge"))
            partial = {"layout.h1": "Batterie {{battery_model}}", waste_key: "Éviter la décharge profonde."}
            saved = await owner.patch(f"{template}/translations", json=translation_patch(progress, "fr", partial))
            assert saved.status_code == 200, saved.text
            submitted = await owner.post(f"{template}/reviews", headers=version(draft), json={
                "operation": "content", "activate_on_approval": True,
            })
            assert submitted.status_code == 201, submitted.text
            review = submitted.json()["data"]["review"]["id"]
            approved = await reviewer.post(f"{template}/reviews/{review}/decision", headers=version(submitted),
                                           json={"decision": "approve"})
            assert approved.status_code == 200, approved.text
            frozen = (await owner.get(f"{template}/translations")).json()["data"]
            fr = next(item for item in frozen["languages"] if item["locale"] == "fr")
            assert fr["status"] == "partial" and fr["done"] == len(partial)
            assert frozen["units"]["fr"] == partial
            model = await create(owner, f"{base}/models", brand_model="INHERIT-25")
            collection = f"{base}/models/{model['id']}/qr-codes"
            qr = await create_code(owner, collection)
            endpoint = f"{collection}/{qr['id']}/translations"
            queued = await owner.post(endpoint, json={"locales": ["fr"]})
            assert queued.status_code == 200, queued.text
            assert queued.json()["data"]["units"]["fr"] == partial
            with psycopg.connect(database_dsn) as connection:
                job, source_revision = connection.execute("""
                    SELECT task.payload, source.revision::text
                    FROM public.background_jobs task
                    JOIN public.scan_translation_jobs job ON job.job_id = task.id
                    JOIN public.scan_translation_sources source
                        ON source.scope = job.scope AND source.subject_id = job.subject_id
                    WHERE task.kind = 'translation.scan' AND job.scope = 'qr' AND job.subject_id = %s
                """, (qr["id"],)).fetchone()
            assert not (partial.keys() & job["source_units"].keys())
            assert job["actor_id"] == str(owner_id)
            assert job["source_revision"] == source_revision

    run(check())


@pytest.mark.parametrize("scope", ("qr", "template"))
def test_manual_translation_revisions_protect_only_the_changed_fields(database_dsn, scope):
    async def check():
        async with catalog_users(database_dsn) as (first, second, user_id):
            brand = (await brand_row(first, "charmast"))["id"]
            base = f"{BRANDS}/{brand}"
            if scope == "qr":
                await grant(first, user_id, "model.qr.edit")
                model = await create(first, f"{base}/models", brand_model="PARALLEL-TRANSLATION")
                codes = f"{base}/models/{model['id']}/qr-codes"
                code = await create_code(first, codes)
                endpoint = f"{codes}/{code['id']}/translations"
            else:
                await grant(first, user_id, "brand.draft.edit")
                templates = f"{base}/scan-template/templates"
                template = await first.post(templates, json={"name": "并发修订模板", "layout": {"h1": "Battery"}})
                assert template.status_code == 201, template.text
                endpoint = f"{templates}/{template.json()['data']['id']}/translations"

            async def read(client):
                response = await client.get(endpoint)
                assert response.status_code == 200, response.text
                return response.json()["data"]

            shared_key = "ui.contents"
            separate_key = "ui.download"
            first_baseline = await read(first)
            second_baseline = await read(second)
            first_patch = translation_patch(first_baseline, "de", {shared_key: "Inhaltsverzeichnis"})
            assert first_patch["expected_revisions"] == {shared_key: None}
            first_save = await first.patch(endpoint, json=first_patch)
            assert first_save.status_code == 200, first_save.text
            current = first_save.json()["data"]
            revision = current["revisions"]["de"][shared_key]
            assert revision

            second_patch = translation_patch(second_baseline, "de", {
                shared_key: "Seiteninhalt", separate_key: "Herunterladen",
            })
            conflict = await second.patch(endpoint, json=second_patch)
            assert conflict.status_code == 409 and conflict.json()["code"] == "SCAN_TRANSLATION_CONFLICT", conflict.text
            assert conflict.json()["details"]["fields"] == [{
                "key": shared_key, "current_text": "Inhaltsverzeichnis", "current_revision": revision,
            }]
            assert (await read(second))["units"]["de"] == {shared_key: "Inhaltsverzeichnis"}

            different_field = await second.patch(endpoint, json=translation_patch(
                second_baseline, "de", {separate_key: "Herunterladen"},
            ))
            assert different_field.status_code == 200, different_field.text
            different_language = await second.patch(endpoint, json=translation_patch(
                second_baseline, "fr", {shared_key: "Sommaire"},
            ))
            assert different_language.status_code == 200, different_language.text
            resolved = await second.patch(endpoint, json=translation_patch(
                current, "de", {shared_key: "Seiteninhalt"},
            ))
            assert resolved.status_code == 200, resolved.text
            result = resolved.json()["data"]
            assert result["revisions"]["de"][shared_key] != revision
            assert result["units"]["de"] == {shared_key: "Seiteninhalt", separate_key: "Herunterladen"}
            assert result["units"]["fr"][shared_key] == "Sommaire"

            competing_key = "ui.view"
            competing_saves = await gather(
                first.patch(endpoint, json=translation_patch(first_baseline, "de", {competing_key: "Ansehen"})),
                second.patch(endpoint, json=translation_patch(second_baseline, "de", {competing_key: "Anzeigen"})),
            )
            saved, rejected = sorted(competing_saves, key=lambda response: response.status_code)
            assert (saved.status_code, rejected.status_code) == (200, 409), [item.text for item in competing_saves]
            assert rejected.json()["code"] == "SCAN_TRANSLATION_CONFLICT"
            saved_data = saved.json()["data"]
            latest = await read(second)
            assert rejected.json()["details"]["fields"] == [{
                "key": competing_key,
                "current_text": saved_data["units"]["de"][competing_key],
                "current_revision": saved_data["revisions"]["de"][competing_key],
            }]
            assert latest["units"]["de"] == saved_data["units"]["de"]

    run(check())
