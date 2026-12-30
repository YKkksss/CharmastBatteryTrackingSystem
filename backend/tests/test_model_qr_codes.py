from base64 import b64decode
from contextlib import AsyncExitStack
from dataclasses import replace
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.errors import CheckViolation

from app.modules.catalog import qr_images
from app.modules.catalog.batch_attachments import attachment_fields
from app.modules.catalog.qr_images import encode_qr, verify_qr
from app.modules.catalog.scan_content_exchange import export_scan_content, import_scan_content
from test_batch_links import brand_row, verify_existing_domain
from test_brand_scan_templates import create_code, version
from test_brand_configuration import BRANDS, brand_client
from test_batch_reviews import other_admin
from test_file_library import FILES, config, png_bytes, ready_upload, register
from test_catalog_entries import create
from scan_translation_fixtures import fill_qr_test_translations
from test_staff_authentication import database_dsn, run


def test_qr_titles_inherit_pinned_model_defaults_and_reset_independently(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), publication_review_required=True)
        async with brand_client(database_dsn, settings=settings, super_admin=True) as (owner, _), AsyncExitStack() as stack:
            reviewer = await other_admin(owner, owner._transport, stack, "qr-title-reviewer")
            brand = (await brand_row(owner, "charmast"))["id"]
            base = f"{BRANDS}/{brand}"
            template = f"{base}/scan-template"
            draft = await owner.put(template, headers=version(await owner.get(template)), json={
                "layout": {"h1": "品牌 {{battery_model}}", "title": "{{brand_name}} {{battery_model}}"},
            })
            assert draft.status_code == 200, draft.text
            submitted = await owner.post(f"{template}/reviews", headers=version(draft))
            approved = await reviewer.post(f"{template}/reviews/decision", headers=version(submitted),
                                           json={"decision": "approve"})
            assert approved.status_code == 200, approved.text

            model = await create(owner, f"{base}/models", brand_model="型号 45")
            model_url = f"{base}/models/{model['id']}/draft/content"
            model_draft = await owner.get(model_url)
            fields = ("locale", "basic_info", "content", "attachments")
            data = {key: model_draft.json()["data"][key] for key in fields}
            first_default = {"h1": "型号模板 {{battery_model}}"}
            model_saved = await owner.put(model_url, headers=version(model_draft), json={**data, "layout": first_default})
            assert model_saved.status_code == 200, model_saved.text

            collection = f"{base}/models/{model['id']}/qr-codes"
            first = await create_code(owner, collection)
            first_page = f"{collection}/{first['id']}/content"
            initial = await owner.get(first_page)
            current = initial.json()["data"]
            assert current["inherited_layout"] == {
                **first_default, "title": "{{brand_name}} {{battery_model}}",
            }
            assert current["title_overrides"] == {}

            new_default = await owner.put(model_url, headers=version(model_saved), json={
                **data, "layout": {"h1": "新型号默认 {{battery_model}}"},
            })
            assert new_default.status_code == 200, new_default.text
            second = await create_code(owner, collection)
            second_page = f"{collection}/{second['id']}/content"
            assert (await owner.get(second_page)).json()["data"]["layout"]["h1"] == "新型号默认 {{battery_model}}"
            assert (await owner.get(first_page)).json()["data"]["layout"]["h1"] == first_default["h1"]

            payload = {key: current[key] for key in fields}
            customized = await owner.put(first_page, headers=version(initial), json={
                **payload, "title_overrides": {"h1": "逐码 {{battery_model}}", "title": "自定义 {{battery_model}}"},
            })
            assert customized.status_code == 200, customized.text
            reset = {"title": "自定义 {{battery_model}}"}
            preview = await owner.post(f"{first_page}/preview", json={**payload, "title_overrides": reset})
            assert preview.status_code == 200, preview.text
            html = preview.json()["data"]["html"]
            assert "<h1>型号模板 型号 45</h1>" in html
            assert "<title>Battery Information · 型号 45</title>" in html
            saved = await owner.put(first_page, headers=version(customized), json={**payload, "title_overrides": reset})
            assert saved.status_code == 200, saved.text
            assert saved.json()["data"]["layout"] == {**first_default, **reset}
            assert (await owner.get(collection)).json()["data"]["items"][-1]["url"] == first["url"]

    run(check())


def test_qr_names_are_scoped_and_renaming_preserves_images(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            paths = []
            for label in ("A001", "A002"):
                model = await create(client, models, brand_model=label, factory_model="F001" if label == "A001" else "")
                paths.append(f"{models}/{model['id']}/qr-codes")

            async def issue(path, name, **extra):
                return await client.post(path, headers={"Idempotency-Key": uuid4().hex}, json={"qr_name": name, **extra})

            assert (await client.get(paths[0] + "/copy-options")).json()["data"] == []
            for bad in (" ", "x" * 51):
                assert (await issue(paths[0], bad)).status_code == 422
            first = (await issue(paths[0], "首批")).json()["data"]
            assert (await issue(paths[0], " 首批 ")).status_code == 409
            assert (await issue(paths[1], "首批")).status_code == 201
            source = {"qr_id": first["id"], "version": first["version"]}
            assert (await issue(paths[1], "异型号", source=source)).status_code == 404
            assert (await issue(paths[0], "已过期", source={**source, "version": 200})).status_code == 409
            path = f"{paths[0]}/{first['id']}"
            before = (await client.get(path + "/image")).json()["data"]
            args = {"qr_name": "第二批", "previous_name": "首批"}
            response = await client.patch(path + "/name", json=args)
            assert response.status_code == 200, response.text
            assert (await client.patch(path + "/name", json=args)).status_code == 409
            after = (await client.get(path + "/image")).json()["data"]
            assert before == after
            item = (await client.get("/api/v1/model-qr-codes", params={"q": "第二批"})).json()["data"]["items"][0]
            assert item["url"] == first["url"] and item["qr_name"] == "第二批"
            assert item["created_by_name"] == "品牌管理员"
            options = (await client.get("/api/v1/model-qr-model-options", params={"q": "A001"})).json()["data"]["items"]
            assert options and options[0]["brand_model"] == "A001"
            assert options[0]["factory_model"] == item["factory_model"] == "F001"
            assert options[0]["id"] == item["model_id"]

    run(check())


def test_model_qrs_keep_their_urls_and_have_independent_drafts(database_dsn, tmp_path, monkeypatch):
    generated = {}

    def record_images(url):
        generated[url] = encode_qr(url)
        return generated[url]

    monkeypatch.setattr(qr_images, "encode_qr", record_images)

    async def check():
        async with brand_client(database_dsn, settings=replace(config(tmp_path), publication_review_required=False)) as (client, _):
            brand = await brand_row(client, "charmast")
            model = await create(client, f"{BRANDS}/{brand['id']}/models", brand_model="QR 原始型号")
            model_url = f"{BRANDS}/{brand['id']}/models/{model['id']}"
            base = f"{model_url}/qr-codes"

            async def generate(key):
                response = await client.post(base, headers={"Idempotency-Key": key}, json={})
                assert response.status_code in {200, 201}, response.text
                return response.json()["data"]

            key = uuid4().hex
            first = await generate(key)
            second = await generate(uuid4().hex)
            assert (await generate(key))["id"] == first["id"]
            assert first["url"] != second["url"]
            assert urlsplit(first["url"]).path == f"/battery-info/utopia/m-{UUID(model['id']).hex}"
            assert parse_qs(urlsplit(first["url"]).query) == {"qr": [first["token"]]}
            assert first["image_url"].startswith("data:image/png;base64,")
            assert verify_qr("png", b64decode(first["image_url"].partition(",")[2]), first["url"]) >= 8
            verification = first["generation_verification"]
            assert verification["verified_at"] and verification["image_standard"] == qr_images.QR_IMAGE_STANDARD
            assert set(generated[first["url"]]) == {"png", "svg", "pdf"}
            for file_format, artifact in generated[first["url"]].items():
                assert verification[f"{file_format}_sha256"] == sha256(artifact).hexdigest()
                assert verification["qr_version"] == verify_qr(file_format, artifact, first["url"])
            image = (await client.get(f"{base}/{first['id']}/image")).json()["data"]
            assert image["generation_verification"] == verification

            first_content = f"{base}/{first['id']}/content"
            second_content = f"{base}/{second['id']}/content"
            saved = await client.get(first_content)
            page = saved.json()["data"]
            changed = await client.put(first_content, headers={"If-Match": saved.headers["etag"]}, json={
                "basic_info": {**page["basic_info"], "rated_voltage": "73.1 V"},
                "content": page["content"], "locale": page["locale"], "attachments": [],
            })
            assert changed.status_code == 200, changed.text
            assert (await client.get(second_content)).json()["data"]["basic_info"] != changed.json()["data"]["basic_info"]
            rename = await client.patch(model_url, headers={"If-Match": f'"{model["version"]}"'},
                                        json={"brand_model": "QR 更新型号"})
            assert rename.status_code == 200, rename.text
            preview = await client.get(f"{base}/{first['id']}/preview")
            assert preview.status_code == 200, preview.text
            assert "QR 更新型号" in preview.json()["data"]["html"]
            listed = (await client.get(base)).json()["data"]
            assert {row["url"] for row in listed["items"]} == {first["url"], second["url"]}

            with pytest.raises(CheckViolation), psycopg.connect(database_dsn) as connection:
                connection.execute("UPDATE public.model_qr_codes SET token = %s WHERE id = %s", (uuid4().hex, first["id"]))

            verify_existing_domain(database_dsn, brand["id"])
            published = await client.post(f"{base}/{first['id']}/publish", headers={"If-Match": changed.headers["etag"]}, json={})
            assert published.status_code == 202, published.text
            assert published.json()["data"]["status"] == "publishing"
            deleted = await client.delete(f"{base}/{second['id']}", headers={"If-Match": '"1"'})
            assert deleted.status_code == 200, deleted.text
            replacement = await generate(uuid4().hex)
            assert replacement["url"] != second["url"]
            assert (await client.get(second_content)).status_code == 404

    run(check())



def test_model_qr_creation_requires_both_generated_images_to_decode(database_dsn, monkeypatch):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            model = await create(client, f"{BRANDS}/{brand['id']}/models", brand_model="图片核验测试")
            base = f"{BRANDS}/{brand['id']}/models/{model['id']}/qr-codes"
            headers = {"Idempotency-Key": uuid4().hex}
            checked_formats = []

            def fail_svg(file_format, data, url):
                checked_formats.append(file_format)
                if file_format == "svg":
                    return verify_qr(file_format, encode_qr(f"{url}00")["svg"], url)
                return verify_qr(file_format, data, url)

            with monkeypatch.context() as patch:
                patch.setattr(qr_images, "verify_qr", fail_svg)
                failed = await client.post(base, headers=headers, json={})
            assert failed.status_code == 503, failed.text
            assert failed.json()["code"] == "QR_DECODE_FAILED"
            assert checked_formats == ["png", "svg"]
            assert (await client.get(base)).json()["data"]["total"] == 0

            created = await client.post(base, headers=headers, json={})
            assert created.status_code == 201, created.text
            qr = created.json()["data"]
            assert qr["generation_verification"]["qr_version"] >= 8

            with psycopg.connect(database_dsn) as connection:
                connection.execute("UPDATE public.model_qr_codes SET generation_verification = NULL WHERE id = %s", (qr["id"],))
            replay = await client.post(base, headers=headers, json={})
            assert replay.status_code == 200, replay.text
            assert replay.json()["data"]["url"] == qr["url"]
            assert replay.json()["data"]["generation_verification"] is None

    run(check())


def test_model_qr_formal_review_freezes_page_and_requires_other_admin(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), publication_review_required=True)
        async with brand_client(database_dsn, settings=settings, super_admin=True) as (owner, _), AsyncExitStack() as stack:
            reviewer = await other_admin(owner, owner._transport, stack, "qr-approver")
            brand = await brand_row(owner, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            model = await create(owner, models, brand_model="待审核新码")
            base = f"{models}/{model['id']}/qr-codes"
            issued = await owner.post(base, headers={"Idempotency-Key": uuid4().hex}, json={})
            assert issued.status_code == 201, issued.text
            code = issued.json()["data"]
            path = f"{base}/{code['id']}"
            verify_existing_domain(database_dsn, brand["id"])
            draft = await owner.get(f"{path}/content")
            expected = {"If-Match": draft.headers["etag"]}

            assert (await owner.post(f"{path}/publish", headers=expected)).status_code == 409
            await fill_qr_test_translations(owner, database_dsn, path)
            sent = await owner.post(f"{path}/reviews", headers=expected)
            assert sent.status_code == 201, sent.text
            assert sent.json()["data"]["review_status"] == "pending"
            reviews = "/api/v1/model-qr-reviews"
            params = {"brand_id": brand["id"], "status": "pending", "q": code["token"], "mine": True}
            listed = await owner.get(reviews, params=params)
            assert listed.status_code == 200, listed.text
            first_review, = listed.json()["data"]["items"]
            assert first_review["qr_id"] == code["id"] and not first_review["can_decide"]
            assert (await reviewer.get(reviews, params=params)).json()["data"]["total"] == 0
            details = f"{reviews}/{first_review['id']}"
            allowed = (await reviewer.get(details)).json()["data"]
            assert allowed["can_decide"] and allowed["comparison"]["current_html"] is None
            assert "待审核新码" in allowed["comparison"]["proposed_html"]
            page = draft.json()["data"]
            change = {key: page[key] for key in ("locale", "basic_info", "content", "attachments")}
            assert (await owner.put(f"{path}/content", json=change, headers=expected)).status_code == 409
            renamed = await owner.patch(f"{models}/{model['id']}", headers={"If-Match": f'"{model["version"]}"'},
                                        json={"brand_model": "审核期间更新型号"})
            assert renamed.status_code == 200, renamed.text
            frozen = (await reviewer.get(f"{path}/preview")).json()["data"]["html"]
            assert "待审核新码" in frozen and "审核期间更新型号" not in frozen
            decision = f"{path}/reviews/decision"
            assert (await owner.post(decision, headers=expected, json={"decision": "approve"})).status_code == 403
            returned = await reviewer.post(decision, headers=expected, json={"decision": "return", "reason": "补充电池资料"})
            assert returned.json()["data"]["review_status"] == "returned", returned.text
            assert (await owner.post(f"{path}/reviews", headers=expected)).status_code == 201
            old_round = {"decision": "approve", "expected_review_id": first_review["id"]}
            assert (await reviewer.post(decision, headers=expected, json=old_round)).status_code == 409
            reviewed = (await reviewer.get(details)).json()["data"]
            assert reviewed["status"] == "returned" and reviewed["reason"] == "补充电池资料"
            assert not reviewed["can_decide"] and "待审核新码" in reviewed["comparison"]["proposed_html"]
            next_pending = await reviewer.get(reviews, params={"status": "pending"})
            second_review, = next_pending.json()["data"]["items"]
            approved = await reviewer.post(decision, headers=expected, json={
                "decision": "approve", "expected_review_id": second_review["id"],
            })
            assert approved.status_code == 200, approved.text
            assert approved.json()["data"]["status"] == "publishing"
            assert approved.json()["data"]["url"] == code["url"]
            approved_reviews = await reviewer.get(reviews, params={"status": "approved"})
            completed, = approved_reviews.json()["data"]["items"]
            assert completed["id"] == second_review["id"] and completed["publication_status"] == "publishing"
            with psycopg.connect(database_dsn) as connection:
                queued = connection.execute("SELECT payload FROM background_jobs WHERE kind = 'model_qr.publish'").fetchone()[0]
                assert queued["formal_review"] and queued["approved"]["public_url"] == code["url"]

    run(check())


def test_qr_structured_draft_exchange_and_visible_requirement(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), publication_review_required=True)
        async with brand_client(database_dsn, settings=settings) as (client, _):
            brand = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            model = await create(client, models, brand_model="资料往返测试型号")
            base = f"{models}/{model['id']}/qr-codes"
            source, target = [
                (await client.post(base, headers={"Idempotency-Key": uuid4().hex}, json={})).json()["data"]
                for _ in range(2)
            ]
            verify_existing_domain(database_dsn, brand["id"])
            source_path, target_path = [f"{base}/{item['id']}" for item in (source, target)]
            custom_id, column_id, row_id, image_id, slot = (str(uuid4()) for _ in range(5))
            categories = (await client.get("/api/v1/file-categories?is_active=true&page_size=100")).json()["data"]["items"]
            category = next(item["id"] for item in categories if item["code"] == "symbol")
            upload = await ready_upload(client, database_dsn, tmp_path, "CE.png", "image/png", png_bytes("navy"))
            _, file = await register(client, upload, brand["id"], category, label="CE 标记")
            payload = {
                "locale": "zh-CN", "basic_info": {}, "attachments": [{
                    "slot_key": slot, "file_version_id": file["version"]["id"], "grant_id": file["grant_id"],
                    "display_name": "CE 标记", "role": "symbol",
                }],
                "layout": {"required_fields": {"manufacturer": ["name"]}, "field_order": {"basic": [custom_id, "rated_capacity"]}},
                "content": {
                    "basic_measurements": {"rated_capacity": {"number": "10.0", "unit": "Ah"}},
                    "sections": {"basic": {"custom": [{
                        "id": custom_id, "label": "型号测试", "kind": "table", "value": {
                            "columns": [{"id": column_id, "label": "结果"}], "rows": [{"id": row_id, "values": {column_id: "0001"}}],
                        },
                    }, {"id": image_id, "label": "图片示例", "kind": "image", "value": {"slot_key": slot}}]}},
                },
            }
            saved = await client.put(f"{source_path}/content", headers={"If-Match": '"1"'}, json=payload)
            assert saved.status_code == 200, saved.text
            pushed = await client.post(f"{source_path}/reviews", headers={"If-Match": saved.headers["etag"]})
            assert pushed.status_code == 422, pushed.text
            assert pushed.json()["details"]["fields"][0]["key"] == "name"

            exchange_payloads = []
            export_data = {}
            for extension in ("csv", "xlsx"):
                exported = await client.get(f"{source_path}/content/exchange/{extension}")
                assert exported.status_code == 200, exported.text
                export_data[extension] = exported.content
                imported = await client.post(f"{target_path}/content/exchange/{extension}/preview", content=exported.content)
                assert imported.status_code == 200, imported.text
                exchange_payloads.append(imported.json()["data"])
            assert exchange_payloads[0] == exchange_payloads[1]
            old_target = await client.get(f"{target_path}/content")
            assert old_target.headers["etag"] == '"1"'

            transferred = exchange_payloads[0]
            transferred["layout"]["hidden_fields"] = {"manufacturer": ["name"]}
            transferred["attachments"] = [attachment_fields(item) for item in transferred["attachments"]]
            destination = await client.put(f"{target_path}/content", headers={"If-Match": old_target.headers["etag"]}, json=transferred)
            assert destination.status_code == 200, destination.text
            draft_preview = await client.get(f"{target_path}/preview")
            assert "0001" in draft_preview.json()["data"]["html"]
            assert "10.0 Ah" in draft_preview.json()["data"]["html"]
            await fill_qr_test_translations(client, database_dsn, target_path)
            accepted = await client.post(f"{target_path}/reviews", headers={"If-Match": destination.headers["etag"]})
            assert accepted.status_code == 201, accepted.text
            assert accepted.json()["data"]["url"] == target["url"]

            other_brand = await brand_row(client, "veger")
            other_models = f"{BRANDS}/{other_brand['id']}/models"
            other_model = await create(client, other_models, brand_model="跨品牌资料往返测试型号")
            other_base = f"{other_models}/{other_model['id']}/qr-codes"
            other_qr = await client.post(other_base, headers={"Idempotency-Key": uuid4().hex}, json={})
            other_item = f"{other_base}/{other_qr.json()['data']['id']}/content"
            import_path = f"{other_item}/exchange/xlsx/preview"
            denied = await client.post(import_path, content=export_data["xlsx"])
            assert denied.status_code == 409 and denied.json()["code"] == "FILE_GRANT_REQUIRED", denied.text
            grants = await client.post(f"{FILES}/{file['file']['id']}/versions/{file['version']['id']}/grants", json={
                "brand_id": other_brand["id"], "reason": "验证扫码资料跨品牌引用权限",
            })
            assert grants.status_code == 200, grants.text
            cross_brand_payload = import_scan_content(export_data["xlsx"], "xlsx")
            cross_brand_payload["attachments"][0]["grant_id"] = next(
                grant["id"] for grant in grants.json()["data"]["items"] if grant["brand_id"] == other_brand["id"]
            )
            authorized = await client.post(import_path, content=export_scan_content(cross_brand_payload, "xlsx"))
            assert authorized.status_code == 200, authorized.text
            assert authorized.json()["data"]["attachments"][0]["file_version_id"] == file["version"]["id"]
            assert (await client.get(other_item)).headers["etag"] == '"1"'

    run(check())
