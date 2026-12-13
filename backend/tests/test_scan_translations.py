from contextlib import AsyncExitStack
from dataclasses import replace

from test_batch_links import brand_row
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS, brand_client
from test_brand_scan_templates import create_code, version
from test_catalog_entries import create
from test_file_library import config
from test_staff_authentication import database_dsn, run


def test_qr_translation_coordinates_draft_and_frozen_review(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), publication_review_required=True)
        async with brand_client(database_dsn, settings=settings) as (owner, _), AsyncExitStack() as stack:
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

            response = await owner.post(endpoint, json={"locales": ["en"]})
            assert response.status_code == 200, response.text
            data = response.json()["data"]
            units = data["source_units"]
            assert len(data["languages"]) == 25
            assert {item["locale"] for item in data["languages"] if item["status"] == "queued"} == {"en"}
            assert "basic.rated_capacity" not in units
            assert units["sections.safety.title"] == "安全警告"
            assert units["layout.h1"] == "电池 {{battery_model}}"

            stale = await owner.patch(endpoint, json={"locale": "en", "values": {"layout.h1": "Battery {{battery_model}}"},
                                                       "source_units": {"layout.h1": "先前的原文"}})
            assert stale.status_code == 409, stale.text
            invalid = await owner.patch(endpoint, json={"locale": "en", "values": {"layout.h1": "Changed title"}})
            assert invalid.status_code == 422, invalid.text
            translations = {**units, "layout.h1": "Battery {{battery_model}}", "sections.safety.title": "Battery warnings"}
            result = await owner.patch(endpoint, json={"locale": "en", "values": translations, "source_units": units})
            assert result.status_code == 200, result.text
            english = await owner.get(f"{qr}/preview", params={"locale": "en"})
            assert english.status_code == 200, english.text
            html = english.json()["data"]["html"]
            assert '<html lang="en"' in html and "<h1>Battery QR-DEMO-25</h1>" in html and "5000 mAh" in html
            submitted = await owner.post(f"{qr}/reviews", headers=version(await owner.get(f"{qr}/content")))
            assert submitted.status_code == 201, submitted.text
            frozen = await reviewer.get(f"{qr}/reviews/comparison", params={"locale": "en"})
            assert frozen.status_code == 200, frozen.text
            assert set(frozen.json()["data"]["locales"]) == {"zh-CN", "en"}
            assert "<h1>Battery QR-DEMO-25</h1>" in frozen.json()["data"]["proposed_html"]
            locked = await owner.patch(endpoint, json={"locale": "en", "values": {"layout.h1": "Edit {{battery_model}}"}})
            assert locked.status_code == 409, locked.text

    run(check())


def test_new_qr_reuses_matching_titles_from_approved_template(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (owner, _), AsyncExitStack() as stack:
            reviewer = await other_admin(owner, owner._transport, stack, "template-translation-reviewer")
            brand = (await brand_row(owner, "charmast"))["id"]
            base = f"{BRANDS}/{brand}"
            templates = f"{base}/scan-template/templates"
            draft = await owner.post(templates, json={"name": "Translation test", "layout": {"h1": "Battery {{battery_model}}"}})
            assert draft.status_code == 201, draft.text
            template = f"{templates}/{draft.json()['data']['id']}"
            units = (await owner.get(f"{template}/translations")).json()["data"]["source_units"]
            saved = await owner.patch(f"{template}/translations", json={
                "locale": "fr", "values": {**units, "layout.h1": "Batterie {{battery_model}}"},
            })
            assert saved.status_code == 200, saved.text
            submitted = await owner.post(f"{template}/reviews", headers=version(draft), json={
                "operation": "content", "activate_on_approval": True,
            })
            assert submitted.status_code == 201, submitted.text
            review = submitted.json()["data"]["review"]["id"]
            approved = await reviewer.post(f"{template}/reviews/{review}/decision", headers=version(submitted),
                                           json={"decision": "approve"})
            assert approved.status_code == 200, approved.text
            model = await create(owner, f"{base}/models", brand_model="INHERIT-25")
            collection = f"{base}/models/{model['id']}/qr-codes"
            qr = await create_code(owner, collection)
            endpoint = f"{collection}/{qr['id']}/translations"
            queued = await owner.post(endpoint, json={"locales": ["fr"]})
            assert queued.status_code == 200, queued.text
            assert queued.json()["data"]["units"]["fr"]["layout.h1"] == "Batterie {{battery_model}}"

    run(check())
