import asyncio
from contextlib import AsyncExitStack
from copy import deepcopy
from functools import partial
from uuid import UUID, uuid4

import psycopg
import pytest

from app.config import AliyunMTSettings, PUBLICATION_LOCALES
from app.modules.catalog.bulk_exchange_codec import read_exchange
from app.modules.translation import aliyun_mt, translate_worker
from app.modules.translation.aliyun_mt import Translation
from app.modules.translation.engine import TRANSLATION_JOB, store_units
from app.worker import run_one
from test_batch_links import brand_row
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS, brand_client
from test_brand_scan_templates import create_code, version
from test_bulk_exchange import ROOT, confirm, detail, idempotency, run_job, upload
from test_catalog_entries import create
from test_file_library import config
from test_scan_translations import latest_audit, translation_patch
from test_staff_authentication import database_dsn, run


@pytest.mark.parametrize("file_format", ["csv", "xlsx"])
def test_complete_exchange_restores_actual_scan_translations(database_dsn, tmp_path, monkeypatch, file_format):
    def translate_one(text, source, target, settings):
        return Translation(text.replace("运输说明", "Transport instructions"), None)

    def translate_batch(texts, source, target, settings):
        return [translate_one(text, source, target, settings).text for text in texts]

    def reject_provider(*args, **kwargs):
        pytest.fail("本机集成测试只能使用翻译服务替身")

    monkeypatch.setattr(aliyun_mt, "Client", reject_provider)
    monkeypatch.setattr(translate_worker, "translate", translate_one)
    monkeypatch.setattr(translate_worker, "translate_batch", translate_batch)

    def translate_pending():
        handler = partial(translate_worker.run_translation, dsn=database_dsn, settings=AliyunMTSettings())
        with psycopg.connect(database_dsn, autocommit=True) as connection:
            while run_one(connection, {TRANSLATION_JOB: handler}):
                pass

    async def check():
        settings = config(tmp_path, publication_review_required=True)
        async with brand_client(database_dsn, settings=settings, super_admin=True) as (client, _), AsyncExitStack() as stack:
            reviewer = await other_admin(client, client._transport, stack, "phase09-reviewer")
            brand_id = (await brand_row(client, "charmast"))["id"]
            model = await create(client, f"{BRANDS}/{brand_id}/models", brand_model="EX-25")
            collection = f"{BRANDS}/{brand_id}/models/{model['id']}/qr-codes"
            code = await create_code(client, collection)
            qr = f"{collection}/{code['id']}"
            field = "layout.h1"
            custom = str(uuid4())
            original = await client.get(f"{qr}/content")
            data = original.json()["data"]
            payload = {
                "locale": "zh-CN", "basic_info": data["basic_info"], "attachments": [],
                "title_overrides": {"h1": "旧电池 {{battery_model}}"},
                "content": {"sections": {"safety": {"visible": True, "title": "安全事项", "custom": [
                    {"id": custom, "label": "说明", "kind": "textarea", "value": "运输说明，避免潮湿。" * 170},
                ]}}, "order": ["safety", "basic"]},
            }
            saved = await client.put(f"{qr}/content", headers=version(original), json=payload)
            assert saved.status_code == 200, saved.text

            async def edit(target, state, value):
                response = await client.patch(f"{target}/translations", json=translation_patch(state, "en", {field: value}))
                assert response.status_code == 200, response.text
                return response.json()["data"]

            async def progress(target):
                response = await client.get(f"{target}/translations")
                assert response.status_code == 200, response.text
                return response.json()["data"]

            await edit(qr, await progress(qr), "Previous battery {{battery_model}}")
            payload["title_overrides"]["h1"] = "新电池 {{battery_model}}"
            saved = await client.put(f"{qr}/content", headers=version(await client.get(f"{qr}/content")), json=payload)
            assert saved.status_code == 200, saved.text
            stale = (await progress(qr))["stale_units"]
            assert stale["en"][field] == {"text": "Previous battery {{battery_model}}", "origin": "manual"}
            await edit(qr, await progress(qr), "Current battery {{battery_model}}")
            queued = await client.post(f"{qr}/translations", json={})
            assert queued.status_code == 200, queued.text
            await asyncio.to_thread(translate_pending)
            translated = await progress(qr)
            assert {item["locale"] for item in translated["languages"]} == PUBLICATION_LOCALES
            assert {item["status"] for item in translated["languages"]} == {"source", "ready"}, translated["languages"]

            async def export_row():
                exported = await client.post(f"{ROOT}/exports", headers=idempotency(), json={
                    "dataset": "full", "format": file_format, "model_id": model["id"],
                })
                assert exported.status_code == 202, exported.text
                await run_job(database_dsn)
                identifier = exported.json()["data"]["id"]
                artifact = await client.get(f"{ROOT}/runs/{identifier}/artifacts/data")
                assert artifact.status_code == 200, artifact.text
                record, = read_exchange(artifact.content, "full", file_format)["qr_pages"]
                return record

            row = await export_row()
            archive = row["content"]["scan_translations"]
            assert {item["locale"] for item in archive["units"]} == PUBLICATION_LOCALES - {"zh-CN"}
            assert sum(len(item["translated_text"]) for item in archive["units"]) > 32_767
            assert set(item["origin"] for item in archive["units"]) == {"manual", "automatic"}
            assert len({item["source_hash"] for item in archive["units"] if item["field_key"] == field}) == 2

            async def precheck(record, mode, expected="ready"):
                run_id = await upload(client, "full", file_format, {"qr_pages": [record]}, mode=mode)
                await run_job(database_dsn)
                response, result = await detail(client, run_id)
                assert result["status"] == expected, (await client.get(f"{ROOT}/runs/{run_id}/rows")).text
                return run_id, response, result

            invalid_row = deepcopy(row)
            current = next(item for item in invalid_row["content"]["scan_translations"]["units"]
                           if item["translated_text"] == "Current battery {{battery_model}}")
            current["translated_text"] = "Missing model variable"
            invalid_id, _, _ = await precheck(invalid_row, "update_drafts", "invalid")
            invalid = (await client.get(f"{ROOT}/runs/{invalid_id}/rows")).json()["data"]["items"]
            assert invalid[0]["issues"][0]["code"] == "SCAN_TRANSLATION_VALUE"

            update_id, response, result = await precheck(row, "update_drafts")
            current_version = (await client.get(f"{qr}/content")).json()["data"]["version"]
            async with await psycopg.AsyncConnection.connect(database_dsn) as connection:
                await store_units(connection, "qr", UUID(code["id"]), "zh-CN", translated["source_units"], "en",
                                  {"sections.safety.title": "Updated safety information"}, "automatic")
            assert (await client.get(f"{qr}/content")).json()["data"]["version"] == current_version
            assert (await confirm(client, update_id, response, result)).status_code == 202
            await run_job(database_dsn)
            assert (await detail(client, update_id))[1]["status"] == "failed"
            assert (await progress(qr))["units"]["en"]["sections.safety.title"] == "Updated safety information"
            invalid_id, _, _ = await precheck(row, "update_drafts", "invalid")
            conflict = (await client.get(f"{ROOT}/runs/{invalid_id}/rows")).json()["data"]["items"]
            assert conflict[0]["issues"][0]["code"] == "SCAN_TRANSLATION_CONFLICT"

            latest = await export_row()
            current = next(item for item in latest["content"]["scan_translations"]["units"]
                           if item["translated_text"] == "Current battery {{battery_model}}")
            current["translated_text"] = "Imported battery {{battery_model}}"
            latest["url"] = "https://other.example/invalid-address"
            update_id, response, result = await precheck(latest, "update_drafts")
            assert (await confirm(client, update_id, response, result)).status_code == 202
            await run_job(database_dsn)
            assert (await detail(client, update_id))[1]["status"] == "succeeded"
            updated = await progress(qr)
            assert updated["units"]["en"][field] == "Imported battery {{battery_model}}"
            assert updated["origins"]["en"][field] == "manual"
            assert updated["revisions"]["en"][field] != translated["revisions"]["en"][field]
            audit = await latest_audit(client, code["id"], "model_qr_content_update")
            assert audit["metadata"]["bulk_run_id"] == update_id
            assert audit["metadata"]["source_sheet"] == "qr_pages"
            assert audit["metadata"]["source_row"] == 2
            assert audit["field_changes"] == [{
                "path": ["translations", "en", field, "text"],
                "before": {"present": True, "value": "Current battery {{battery_model}}"},
                "after": {"present": True, "value": "Imported battery {{battery_model}}"},
            }]

            copied = {key: value for key, value in row.items() if key not in {"id", "version", "url", "status"}}
            copy_id, response, result = await precheck(copied, "create_drafts")
            assert (await confirm(client, copy_id, response, result)).status_code == 202
            await run_job(database_dsn)
            assert (await detail(client, copy_id))[1]["status"] == "succeeded"
            listing = (await client.get(collection)).json()["data"]["items"]
            copied_code = next(item for item in listing if item["id"] != code["id"])
            copied_qr = f"{collection}/{copied_code['id']}"
            copied_progress = await progress(copied_qr)
            assert copied_progress["units"] == translated["units"]
            assert copied_progress["origins"] == translated["origins"]
            assert copied_progress["revisions"]["en"][field] != translated["revisions"]["en"][field]
            assert copied_code["published_at"] is None and copied_code["status"] == "draft"
            original_code = next(item for item in listing if item["id"] == code["id"])
            assert original_code["url"] == code["url"] and original_code["version"] == current_version + 1
            assert original_code["published_at"] is None
            preview = await client.get(f"{copied_qr}/preview", params={"locale": "en"})
            assert preview.status_code == 200, preview.text
            assert "Current battery EX-25" in preview.json()["data"]["html"]
            assert "Transport instructions" in preview.json()["data"]["html"]

            copied_content = await client.get(f"{copied_qr}/content")
            review = await client.post(f"{copied_qr}/reviews", headers=version(copied_content))
            assert review.status_code == 201, review.text
            comparison = await reviewer.get(f"{copied_qr}/reviews/comparison", params={"locale": "en"})
            assert comparison.status_code == 200, comparison.text
            assert set(comparison.json()["data"]["locales"]) == PUBLICATION_LOCALES
            assert review.json()["data"]["url"] == copied_code["url"]

    run(check())
