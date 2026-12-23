import re
from contextlib import AsyncExitStack
from uuid import uuid4

import psycopg

from scan_translation_fixtures import fill_qr_test_translations
from test_batch_links import brand_row
from test_batch_reviews import other_admin, review_audit_records
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_catalog_operation_permissions import catalog_users
from test_staff_authentication import database_dsn, run


def version(response):
    return {"If-Match": response.headers["etag"]}


async def create_code(client, path):
    response = await client.post(path, headers={"Idempotency-Key": uuid4().hex})
    assert response.status_code == 201, response.text
    return response.json()["data"]


def test_brand_template_preview_numbers_only_visible_sections_in_display_order(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (editor, _):
            brand = (await brand_row(editor, "coowisty"))["id"]
            path = f"{BRANDS}/{brand}/scan-template/preview"

            async def numbers(layout):
                response = await editor.post(path, json={"layout": layout})
                assert response.status_code == 200, response.text
                html = response.json()["data"]["html"]
                headings = re.findall(r'<section class="panel" id="([^"]+)"><h2><span class="section-number">(\d+)</span>', html)
                links = re.findall(r'<span class="toc-number" aria-hidden="true">(\d+)</span><a href="[^"]*#([^"]+)">', html)
                assert [number for _, number in headings] == [f"{index:02d}" for index in range(1, len(headings) + 1)]
                assert [(anchor, number) for number, anchor in links] == headings * 2
                return [anchor for anchor, _ in headings]

            original = await numbers({})
            assert len(original) == 11 and original[:2] == ["basic", "manufacturer"]
            assert original[-1] == "documents" and "declaration" not in original
            assert await numbers({"hidden_sections": ["declaration", "reports"]}) == original[:-1]
            hidden = await numbers({"hidden_sections": ["basic", "composition"]})
            assert hidden == [anchor for anchor in original if anchor not in {"basic", "composition"}]
            reordered = await numbers({"section_order": ["manufacturer", "basic"], "hidden_sections": ["composition"]})
            assert reordered == ["manufacturer", "basic", *hidden[1:]]

    run(check())


def test_template_preview_keeps_hidden_sample_items_selectable_and_new_codes_independent(database_dsn):
    async def check():
        async with brand_client(database_dsn, super_admin=True) as (editor, _), AsyncExitStack() as stack:
            reviewer = await other_admin(editor, editor._transport, stack, "layout-sample-reviewer")
            brand = (await brand_row(editor, "charmast"))["id"]
            base = f"{BRANDS}/{brand}"
            model = await create(editor, f"{base}/models", brand_model="模板排序样本")
            model_path = f"{base}/models/{model['id']}"
            field_id, row_id, slot = [str(uuid4()) for _ in range(3)]
            form = {
                "locale": "en", "basic_info": {},
                "content": {"sections": {
                    "manufacturer": {"custom": [{"id": field_id, "label": "Supplier note", "value": "Hidden supplier note"}]},
                    "composition": {"groups": {"components": [{"id": row_id, "values": {"name": "Sample lithium"}}]}},
                }},
                "attachments": [{"slot_key": slot, "role": "manual", "display_name": "Sample manual",
                                 "external_url": "https://example.com/manual.pdf"}],
            }
            content_path = f"{model_path}/draft/content"
            saved = await editor.put(content_path, headers=version(await editor.get(content_path)), json=form)
            assert saved.status_code == 200, saved.text
            codes = f"{model_path}/qr-codes"
            original = await create_code(editor, codes)
            sample_query = await editor.get("/api/v1/model-qr-codes", params={"brand_id": brand, "q": original["url"]})
            assert sample_query.status_code == 200, sample_query.text
            assert [item["id"] for item in sample_query.json()["data"]["items"]] == [original["id"]]
            layout = {"hidden_fields": {"manufacturer": [field_id]},
                      "hidden_rows": {"composition.components": [row_id]}, "hidden_attachments": [slot]}
            template = f"{base}/scan-template"
            title_layout = {"h1": "{{battery_model}}", "title": "{{batch_code}}"}
            demo = await editor.post(f"{template}/preview", json={"layout": title_layout})
            assert demo.status_code == 200, demo.text
            assert "<h1>DEMO-PB-001</h1>" in demo.json()["data"]["html"]
            assert "<title>Battery Information · DEMO-PB-001</title>" in demo.json()["data"]["html"]
            actual = await editor.post(f"{template}/preview", json={"layout": title_layout, "sample_qr_id": original["id"]})
            assert actual.status_code == 200, actual.text
            assert "<h1>模板排序样本</h1>" in actual.json()["data"]["html"]
            assert "<title>Battery Information · 模板排序样本</title>" in actual.json()["data"]["html"]
            preview = await editor.post(f"{template}/preview", json={"layout": layout, "sample_qr_id": original["id"]})
            assert preview.status_code == 200, preview.text
            result = preview.json()["data"]
            sample = result["layout_sample"]
            assert sample["content"]["sections"]["manufacturer"]["custom"][0]["id"] == field_id
            assert sample["content"]["sections"]["composition"]["groups"]["components"][0]["id"] == row_id
            assert sample["attachments"] == [{"slot_key": slot, "role": "manual", "display_name": "Sample manual"}]
            hidden = ("Hidden supplier note", "Sample lithium", "https://example.com/manual.pdf")
            assert all(value not in result["html"] for value in hidden)
            draft = await editor.put(template, headers=version(await editor.get(template)), json={"layout": layout})
            assert draft.status_code == 200, draft.text
            pending = await editor.post(f"{template}/reviews", headers=version(draft))
            approved = await reviewer.post(f"{template}/reviews/decision", headers=version(pending), json={"decision": "approve"})
            assert approved.status_code == 200, approved.text
            new = await create_code(editor, codes)
            for code, visible in ((original, True), (new, False)):
                detail = f"{codes}/{code['id']}"
                page = await editor.get(f"{detail}/preview")
                assert page.status_code == 200, page.text
                assert all((value in page.json()["data"]["html"]) == visible for value in hidden)
                assert (await editor.get(f"{detail}/content")).json()["data"]["attachments"][0]["slot_key"] == slot
            new_path = f"{codes}/{new['id']}"
            page_content = await editor.get(f"{new_path}/content")
            await fill_qr_test_translations(editor, database_dsn, new_path)
            sent = await editor.post(f"{new_path}/reviews", headers=version(page_content))
            assert sent.status_code == 201, sent.text
            with psycopg.connect(database_dsn) as connection:
                frozen = connection.execute("SELECT snapshot FROM public.model_qr_reviews WHERE qr_id = %s",
                                            (new["id"],)).fetchone()[0]["approved"]
            assert all(item["slot_key"] != slot for item in frozen["attachments"])
            assert frozen["public_url"] == new["url"]

    run(check())


def test_approved_brand_layout_is_assigned_to_new_codes_and_remains_independent(database_dsn):
    async def check():
        async with brand_client(database_dsn, super_admin=True) as (editor, editor_id), AsyncExitStack() as stack:
            reviewer = await other_admin(editor, editor._transport, stack, "template-reviewer")
            brand = (await brand_row(editor, "charmast"))["id"]
            other_brand = (await brand_row(editor, "veger"))["id"]
            brand_path = f"{BRANDS}/{brand}"
            template = f"{brand_path}/scan-template"
            profile = f"{brand_path}/profile-draft"
            website = "https://example.test/brand-home"
            obsolete_home = "https://example.test/old-template-home"
            profile_saved = await editor.patch(profile, headers=version(await editor.get(profile)),
                                               json={"official_website_url": website})
            assert profile_saved.status_code == 200, profile_saved.text
            model = await create(editor, f"{brand_path}/models", brand_model="排版型号")
            codes = f"{brand_path}/models/{model['id']}/qr-codes"
            legacy = await create_code(editor, codes)
            assert legacy["template_revision_id"] is None
            assert (await editor.get(template)).json()["data"]["active"] == {}
            layout = {"variant": "wide", "h1": "首版品牌模板", "colors": {"heading": "#123456"},
                      "section_order": ["manufacturer", "basic"], "hidden_sections": ["reports"],
                      "field_order": {"manufacturer": ["phone", "name"]}}
            initial = await editor.get(template)
            invalid = await editor.put(template, headers=version(initial), json={"layout": {"home_url": "http://example.test/"}})
            assert invalid.status_code == 422
            old_layout = {**layout, "home_url": obsolete_home}
            draft = await editor.put(template, headers=version(initial), json={"layout": old_layout})
            assert draft.status_code == 200, draft.text
            assert draft.json()["data"]["draft"] == layout and draft.json()["data"]["has_changes"]
            preview = await editor.post(f"{template}/preview", json={"layout": old_layout, "sample_qr_id": legacy["id"]})
            assert preview.status_code == 200, preview.text
            html = preview.json()["data"]["html"]
            assert '<h1>首版品牌模板</h1>' in html and 'data-page-layout="wide"' in html
            assert f'class="website" href="{website}"' in html and obsolete_home not in html
            assert html.index('id="manufacturer"') < html.index('id="basic"')
            assert html.count('id="documents"') == 1 and 'id="declaration"' not in html
            awaiting = await editor.post(f"{template}/reviews", headers=version(draft))
            assert awaiting.status_code == 201, awaiting.text
            assert not awaiting.json()["data"]["can_decide"]
            assert (await reviewer.get(template)).json()["data"]["can_decide"]
            assert (await editor.put(template, headers=version(awaiting), json={"layout": {}})).status_code == 409
            decision = f"{template}/reviews/decision"
            denied = await editor.post(decision, headers=version(awaiting), json={"decision": "approve"})
            assert denied.status_code == 403 and denied.json()["code"] == "SCAN_TEMPLATE_SELF_REVIEW"
            before = await create_code(editor, codes)
            assert before["template_revision_id"] is None
            returned = await reviewer.post(decision, headers=version(awaiting), json={"decision": "return", "reason": "先确认标题"})
            assert returned.status_code == 200 and returned.json()["data"]["review_status"] == "returned"
            assert returned.json()["data"]["review_reason"] == "先确认标题"
            again = await editor.post(f"{template}/reviews", headers=version(returned))
            approved = await reviewer.post(decision, headers=version(again), json={"decision": "approve"})
            assert approved.status_code == 200, approved.text
            active = approved.json()["data"]
            assert active["active"] == layout and not active["has_changes"]
            assert (await reviewer.post(decision, headers=version(again), json={"decision": "approve"})).status_code == 412
            assert (await editor.get(f"{BRANDS}/{other_brand}/scan-template")).json()["data"]["active"] == {}

            with psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    UPDATE public.brand_scan_template_revisions
                    SET layout = layout || jsonb_build_object('home_url', %s::text) WHERE id = %s
                """, (obsolete_home, active["active_revision_id"]))
            revision = await editor.post(f"{template}/revisions/{active['active_revision_id']}/preview", json={})
            assert revision.status_code == 200, revision.text
            assert f'class="website" href="{website}"' in revision.json()["data"]["html"]

            first = await create_code(editor, codes)
            sibling = await create_code(editor, codes)
            assert first["template_revision_id"] == sibling["template_revision_id"] == active["active_revision_id"]
            first_path = f"{codes}/{first['id']}"
            sibling_path = f"{codes}/{sibling['id']}"
            first_page = await editor.get(f"{first_path}/content")
            first_data = first_page.json()["data"]
            assert first_data["layout"] == {k: v for k, v in layout.items() if k not in {"section_order", "hidden_sections"}}
            assert first_data["content"]["order"][:2] == ["manufacturer", "basic"]
            assert first_data["content"]["sections"]["reports"]["visible"] is False
            modified = {**first_data["layout"], "variant": "single_column", "h1": "仅当前码排版",
                        "home_url": "https://example.test/one-code", "home_visible": False}
            saved = await editor.put(f"{first_path}/content", headers=version(first_page), json={
                **{key: first_data[key] for key in ("locale", "basic_info", "content", "attachments")}, "layout": modified,
            })
            assert saved.status_code == 200, saved.text
            assert saved.json()["data"]["layout"] == modified
            assert (await editor.get(f"{sibling_path}/content")).json()["data"]["layout"] == first_data["layout"]
            legacy_page = (await editor.get(f"{codes}/{legacy['id']}/content")).json()["data"]
            assert legacy_page["layout"] == {} and legacy_page["template_revision_id"] is None
            preview = await editor.get(f"{first_path}/preview")
            assert preview.status_code == 200 and '<h1>仅当前码排版</h1>' in preview.json()["data"]["html"]
            await fill_qr_test_translations(editor, database_dsn, first_path)
            sent = await editor.post(f"{first_path}/reviews", headers=version(saved))
            assert sent.status_code == 201 and sent.json()["data"]["url"] == first["url"]
            with psycopg.connect(database_dsn) as connection:
                snapshot = connection.execute("SELECT snapshot FROM public.model_qr_reviews WHERE qr_id = %s", (first["id"],)).fetchone()[0]
                assert snapshot["approved"]["template_revision_id"] == active["active_revision_id"]
                assert snapshot["approved"]["layout"] == modified
                assert snapshot["approved"]["public_url"] == first["url"]

            layout_next = {"variant": "brand_default", "h1": "第二版品牌模板", "colors": {"heading": "#654321"}}
            edited = await editor.put(template, headers=version(approved), json={"layout": layout_next})
            next_review = await editor.post(f"{template}/reviews", headers=version(edited))
            next_approved = await reviewer.post(decision, headers=version(next_review), json={"decision": "approve"})
            assert next_approved.status_code == 200, next_approved.text
            newest = await create_code(editor, codes)
            assert newest["template_revision_id"] == next_approved.json()["data"]["active_revision_id"]
            assert newest["template_revision_id"] != sibling["template_revision_id"]
            unchanged = (await editor.get(f"{sibling_path}/content")).json()["data"]
            assert unchanged["template_revision_id"] == sibling["template_revision_id"]
            assert unchanged["layout"] == first_data["layout"]
            pin = await reviewer.post(f"{first_path}/reviews/decision", headers=version(sent), json={"decision": "approve"})
            assert pin.status_code == 200 and pin.json()["data"]["url"] == first["url"]
            qr_submitted, qr_approved = await review_audit_records(reviewer, first["id"], "model_qr_submit", "model_qr_approved")
            assert qr_submitted["review"]["stage"] == "submitted" and qr_approved["review"]["stage"] == "approved"
            for event in (qr_submitted, qr_approved):
                assert event["review"]["model_name"] == model["brand_model"]
                assert event["review"]["qr_token"] == first["token"]
                assert event["metadata"]["model_id"] == model["id"] and event["metadata"]["submitted_by"] == str(editor_id)
            assert qr_approved["metadata"]["review_id"] == qr_submitted["metadata"]["review_id"]
            assert qr_approved["metadata"]["decided_by"] == qr_approved["actor"]["id"] != str(editor_id)
            assert qr_approved["review"]["submitted_name"] == qr_submitted["actor"]["name"]
            with psycopg.connect(database_dsn) as connection:
                payload = connection.execute("""
                    SELECT j.payload FROM public.model_qr_codes q JOIN public.background_jobs j ON j.id = q.job_id
                    WHERE q.id = %s
                """, (first["id"],)).fetchone()[0]
            assert payload["approved"] == snapshot["approved"]
            audit = await editor.get("/api/v1/audit-events", params={"object_id": brand, "object_kind": "brand_scan_template"})
            events = audit.json()["data"]["items"]
            assert {item["action"] for item in events} == {
                "brand_scan_template_update", "brand_scan_template_submit", "brand_scan_template_returned", "brand_scan_template_approved",
            }
            reviewed = await review_audit_records(
                editor, brand, "brand_scan_template_submit", "brand_scan_template_returned", "brand_scan_template_approved",
            )
            assert len(reviewed) == 6
            for response, stage, revision_number in (
                (returned, "returned", 1), (approved, "approved", 2), (next_approved, "approved", 3),
            ):
                review_id = response.json()["data"]["review_id"]
                request, result = [event for event in reviewed if event["metadata"]["review_id"] == review_id]
                assert request["review"]["stage"] == "submitted" and result["review"]["stage"] == stage
                assert request["review"]["revision_number"] == result["review"]["revision_number"] == revision_number
                assert request["metadata"]["submitted_by"] == result["metadata"]["submitted_by"] == str(editor_id)
                assert result["metadata"]["decided_by"] == result["actor"]["id"] != str(editor_id)
                assert result["review"]["submitted_name"] == request["actor"]["name"]
            event = next(item for item in events if item["action"] == "brand_scan_template_update")
            detail = (await editor.get(f"/api/v1/audit-events/{event['id']}")).json()["data"]
            color = next(change for change in detail["field_changes"] if change["path"] == ["colors", "heading"])
            assert color["before"] == {"present": True, "value": "#123456"}
            assert color["after"] == {"present": True, "value": "#654321"}

    run(check())


def test_restore_brand_scan_template_history_creates_an_independently_reviewed_revision(database_dsn):
    async def check():
        async with brand_client(database_dsn, super_admin=True) as (editor, editor_id), AsyncExitStack() as stack:
            reviewer = await other_admin(editor, editor._transport, stack, "template-history-reviewer")
            brand = (await brand_row(editor, "charmast"))["id"]
            other_brand = (await brand_row(editor, "veger"))["id"]
            template = f"{BRANDS}/{brand}/scan-template"
            other_template = f"{BRANDS}/{other_brand}/scan-template"
            revisions, reviews = f"{template}/revisions", f"{template}/reviews"
            decision = f"{reviews}/decision"
            first_layout = {"variant": "wide", "h1": "第一版模板"}
            second_layout = {"variant": "single_column", "h1": "第二版模板"}
            current = await editor.get(template)
            assert (await editor.get(revisions)).json()["data"]["items"] == []
            v1_draft = await editor.put(template, headers=version(current), json={"layout": first_layout})
            v1_pending = await editor.post(reviews, headers=version(v1_draft))
            v1 = v1_pending.json()["data"]["review_id"]
            pending = (await editor.get(revisions)).json()["data"]["items"][0]
            assert (pending["id"], pending["revision_number"], pending["status"]) == (v1, 1, "pending")
            assert pending["effective_at"] is None and not pending["is_active"]
            v1_approved = await reviewer.post(decision, headers=version(v1_pending), json={"decision": "approve"})
            assert v1_approved.status_code == 200, v1_approved.text
            v2_draft = await editor.put(template, headers=version(v1_approved), json={"layout": second_layout})
            v2_pending = await editor.post(reviews, headers=version(v2_draft))
            v2 = v2_pending.json()["data"]["review_id"]
            restore_v1 = f"{revisions}/{v1}/restore"
            frozen = await editor.post(restore_v1, headers=version(v2_pending), json={"replace_draft": True})
            assert frozen.status_code == 409 and frozen.json()["code"] == "SCAN_TEMPLATE_RESTORE_UNAVAILABLE"
            v2_approved = await reviewer.post(decision, headers=version(v2_pending), json={"decision": "approve"})
            assert v2_approved.status_code == 200, v2_approved.text
            model = await create(editor, f"{BRANDS}/{brand}/models", brand_model="历史模板型号")
            codes = f"{BRANDS}/{brand}/models/{model['id']}/qr-codes"
            old_code = await create_code(editor, codes)
            assert old_code["template_revision_id"] == v2
            active_restore = await editor.post(f"{revisions}/{v2}/restore", headers=version(v2_approved), json={})
            assert active_restore.status_code == 409 and active_restore.json()["code"] == "SCAN_TEMPLATE_RESTORE_UNAVAILABLE"
            other_current = await editor.get(other_template)
            assert (await editor.get(f"{other_template}/revisions")).json()["data"]["items"] == []
            assert (await editor.post(f"{other_template}/revisions/{v1}/preview", json={})).status_code == 404
            assert (await editor.post(f"{other_template}/revisions/{v1}/restore", headers=version(other_current), json={})).status_code == 404
            preview = await editor.post(f"{revisions}/{v1}/preview", json={"sample_qr_id": old_code["id"]})
            assert preview.status_code == 200
            assert '<h1>第一版模板</h1>' in preview.json()["data"]["html"]

            unsent = await reviewer.put(template, headers=version(v2_approved), json={"layout": {"h1": "未送审草稿"}})
            assert unsent.status_code == 200, unsent.text
            confirmation = await editor.post(restore_v1, headers=version(unsent), json={})
            assert confirmation.status_code == 409 and confirmation.json()["code"] == "SCAN_TEMPLATE_RESTORE_REPLACE_DRAFT"
            stale = await editor.post(restore_v1, headers=version(v2_approved), json={"replace_draft": True})
            assert stale.status_code == 412
            restored = await editor.post(restore_v1, headers=version(unsent), json={"replace_draft": True})
            assert restored.status_code == 200, restored.text
            data = restored.json()["data"]
            assert data["draft"] == first_layout and data["active"] == second_layout
            assert data["draft_restored_from_revision_id"] == v1 and data["draft_restored_from_revision_number"] == 1
            still_v2 = await create_code(editor, codes)
            assert still_v2["template_revision_id"] == v2
            v3_pending = await editor.post(reviews, headers=version(restored))
            assert v3_pending.status_code == 201, v3_pending.text
            frozen = await editor.post(restore_v1, headers=version(v3_pending), json={"replace_draft": True})
            assert frozen.status_code == 409 and frozen.json()["code"] == "SCAN_TEMPLATE_REVIEW_PENDING"
            self_review = await editor.post(decision, headers=version(v3_pending), json={"decision": "approve"})
            assert self_review.status_code == 403 and self_review.json()["code"] == "SCAN_TEMPLATE_SELF_REVIEW"
            v3_approved = await reviewer.post(decision, headers=version(v3_pending), json={"decision": "approve"})
            assert v3_approved.status_code == 200, v3_approved.text
            active = v3_approved.json()["data"]
            assert active["active_revision_number"] == 3 and active["active"] == first_layout and not active["has_changes"]
            assert active["draft_restored_from_revision_id"] is None
            history = (await editor.get(revisions)).json()["data"]["items"]
            assert [item["revision_number"] for item in history] == [3, 2, 1]
            assert [item["is_active"] for item in history] == [True, False, False]
            restored_item = history[0]
            assert restored_item["id"] == active["active_revision_id"] and restored_item["restored_from_revision_id"] == v1
            assert restored_item["restored_from_revision_number"] == 1
            assert restored_item["restored_by"] == restored_item["submitted_by"] == str(editor_id)
            assert restored_item["restored_by_name"] == restored_item["submitted_by_name"] == "品牌管理员"
            assert restored_item["restored_at"] is not None
            assert restored_item["decided_by"] != restored_item["submitted_by"] and restored_item["decided_by_name"]
            assert restored_item["effective_at"] == restored_item["decided_at"]
            new_code = await create_code(editor, codes)
            assert new_code["template_revision_id"] == restored_item["id"]
            old_page = (await editor.get(f"{codes}/{old_code['id']}/content")).json()["data"]
            new_page = (await editor.get(f"{codes}/{new_code['id']}/content")).json()["data"]
            assert old_page["template_revision_id"] == v2 and old_page["layout"] == second_layout
            assert new_page["layout"] == first_layout
            code_list = (await editor.get(codes)).json()["data"]["items"]
            old_detail = next(item for item in code_list if item["id"] == old_code["id"])
            assert old_detail["url"] == old_code["url"]

            audit = await editor.get("/api/v1/audit-events", params={"object_id": brand, "action": "brand_scan_template_restore"})
            events = audit.json()["data"]["items"]
            assert len(events) == 1 and events[0]["actor"]["id"] == str(editor_id)
            audit_detail = (await editor.get(f"/api/v1/audit-events/{events[0]['id']}")).json()["data"]
            assert audit_detail["metadata"]["restored_from_revision_id"] == v1
            assert any(item["path"] == ["h1"] and item["after"]["value"] == first_layout["h1"]
                       for item in audit_detail["field_changes"])

    run(check())


async def submit_named_template(client, path, response, operation, **body):
    result = await client.post(f"{path}/reviews", headers=version(response), json={"operation": operation, **body})
    assert result.status_code == 201, result.text
    return result


async def decide_named_template(client, path, response, decision="approve", *, status=200, reason=""):
    review_id = response.json()["data"]["review"]["id"]
    result = await client.post(f"{path}/reviews/{review_id}/decision", headers=version(response),
                               json={"decision": decision, "reason": reason})
    assert result.status_code == status, result.text
    return result


def test_template_review_impact_is_confirmed_and_keeps_submission_scope(database_dsn):
    async def check():
        async with catalog_users(database_dsn) as (admin, editor, _):
            brand = (await brand_row(admin, "charmast"))["id"]
            other = (await brand_row(admin, "veger"))["id"]
            models = f"{BRANDS}/{brand}/models"
            base = f"{BRANDS}/{brand}/scan-template"
            model = await create(admin, models, brand_model="AA01")
            archived = await create(admin, models, brand_model="AA02")
            removed = await create(admin, models, brand_model="AA03")
            await create(admin, f"{BRANDS}/{other}/models", brand_model="其他品牌")
            with psycopg.connect(database_dsn) as connection:
                connection.execute("UPDATE public.product_models SET status = 'archived' WHERE id = %s", (archived["id"],))
                connection.execute("UPDATE public.product_models SET status = 'archived', deleted_at = now() WHERE id = %s",
                                   (removed["id"],))
            template = await admin.post(f"{base}/templates", json={"name": "影响范围模板", "layout": {"h1": "测试"}})
            assert template.status_code == 201, template.text
            path = f"{base}/templates/{template.json()['data']['id']}"
            for operation in ("content", "delete"):
                response = await editor.get(f"{base}/review-impact", params={"operation": operation})
                assert response.status_code == 200, response.text
                impact = response.json()["data"]["impact"]
                assert not impact["affects_future_codes"] and impact["models"] == [] and impact["existing_pages_updated"] == 0
            opts = {"operation": "content", "activate_on_approval": True}
            first = (await editor.get(f"{base}/review-impact", params=opts)).json()["data"]
            assert first["impact"]["models"] == [{"id": model["id"], "brand_model": "AA01"}]
            second_model = await create(admin, models, brand_model="ZX01")
            stale = await editor.post(f"{path}/reviews", headers=version(template), json={**opts, "impact_digest": first["digest"]})
            assert stale.status_code == 409 and stale.json()["code"] == "SCAN_TEMPLATE_IMPACT_CHANGED"
            latest = (await editor.get(f"{base}/review-impact", params=opts)).json()["data"]
            submitted = await submit_named_template(editor, path, template, "content", activate_on_approval=True,
                                                    impact_digest=latest["digest"])
            review_id = submitted.json()["data"]["review"]["id"]
            detail = f"/api/v1/scan-template-reviews/{review_id}/impact"
            with psycopg.connect(database_dsn) as connection:
                connection.execute("UPDATE public.product_models SET brand_model = '新名称' WHERE id = %s", (second_model["id"],))
            await create(admin, models, brand_model="送审后新增")
            frozen = (await admin.get(detail)).json()["data"]["impact"]
            assert frozen == latest["impact"]
            assert frozen["models"][-1] == {"id": second_model["id"], "brand_model": "ZX01"}
            assert frozen["brand_id"] == brand and frozen["affects_future_codes"] and frozen["existing_pages_updated"] == 0
            with psycopg.connect(database_dsn) as connection:
                connection.execute("UPDATE public.brand_scan_template_reviews SET impact_snapshot = NULL WHERE id = %s", (review_id,))
            assert (await admin.get(detail)).json()["data"] == {"impact": None}
            assert (await admin.get(f"/api/v1/scan-template-reviews/{uuid4()}/impact")).status_code == 404

    run(check())


def test_named_templates_separate_approval_activation_and_archiving_with_pinned_codes(database_dsn):
    async def check():
        async with catalog_users(database_dsn, super_admin=True) as (admin, editor, _), AsyncExitStack() as stack:
            approver = await other_admin(admin, admin._transport, stack, "named-template-approver")
            brand = (await brand_row(admin, "charmast"))["id"]
            other_brand = (await brand_row(admin, "veger"))["id"]
            brand_path = f"{BRANDS}/{brand}"
            collection = f"{brand_path}/scan-template/templates"
            model = await create(admin, f"{brand_path}/models", brand_model="多模板排版型号")
            codes = f"{brand_path}/models/{model['id']}/qr-codes"

            result = await editor.get(collection)
            assert result.status_code == 200, result.text
            default, = result.json()["data"]["items"]
            assert default["is_default"] and default["is_active"]
            default_path = f"{collection}/{default['id']}"
            initial = await editor.get(default_path)
            assert initial.status_code == 200, initial.text
            forbidden = await editor.post(f"{default_path}/reviews", headers=version(initial), json={"operation": "delete"})
            assert forbidden.status_code == 409
            first_code = await create_code(admin, codes)
            assert first_code["template_revision_id"] == default["active_revision_id"]

            layout = {"h1": "春季版扫码页", "variant": "wide"}
            draft = await admin.post(collection, json={"name": "春季版", "layout": layout})
            assert draft.status_code == 201, draft.text
            spring = draft.json()["data"]
            assert spring["draft"] == layout and spring["approved"] is None and not spring["is_active"]
            spring_path = f"{collection}/{spring['id']}"
            attempt = await editor.post(f"{spring_path}/reviews", headers=version(draft), json={"operation": "activate"})
            assert attempt.status_code == 409
            foreign = await editor.get(f"{BRANDS}/{other_brand}/scan-template/templates/{spring['id']}")
            assert foreign.status_code == 404

            pending = await submit_named_template(editor, spring_path, draft, "content")
            reviews_path = "/api/v1/scan-template-reviews"
            filters = {"brand_id": brand, "q": "春季版", "status": "pending"}
            reviews = await approver.get(reviews_path, params=filters)
            assert reviews.status_code == 200, reviews.text
            assert reviews.json()["data"]["total"] == 1
            listed, = reviews.json()["data"]["items"]
            assert listed["id"] == pending.json()["data"]["review"]["id"]
            assert listed["template_id"] == spring["id"] and listed["template_name"] == "春季版"
            assert listed["operation"] == "content" and listed["can_decide"]
            mine = (await approver.get(reviews_path, params={**filters, "mine": True})).json()["data"]["total"]
            assert mine == 0
            mine = (await editor.get(reviews_path, params={**filters, "mine": True})).json()["data"]["items"]
            assert len(mine) == 1 and not mine[0]["can_decide"]
            denied = await decide_named_template(admin, spring_path, pending, status=403)
            assert denied.json()["code"] == "SCAN_TEMPLATE_SELF_REVIEW"
            await decide_named_template(editor, spring_path, pending, status=403)
            frozen = await editor.put(spring_path, headers=version(pending), json={"layout": {"h1": "修改待审内容"}})
            assert frozen.status_code == 409
            approved = await decide_named_template(approver, spring_path, pending)
            spring = approved.json()["data"]
            assert spring["approved"] == layout and not spring["is_active"]
            spring_revision = spring["approved_revision_id"]
            assert (await create_code(admin, codes))["template_revision_id"] == first_code["template_revision_id"]

            requested = await submit_named_template(editor, spring_path, approved, "activate")
            assert (await create_code(admin, codes))["template_revision_id"] == first_code["template_revision_id"]
            active = await decide_named_template(approver, spring_path, requested)
            assert active.json()["data"]["is_active"] and active.json()["data"]["active_revision_id"] == spring_revision
            spring_code = await create_code(admin, codes)
            assert spring_code["template_revision_id"] == spring_revision
            assert (await editor.get(f"{codes}/{spring_code['id']}/content")).json()["data"]["layout"] == layout
            in_use = await editor.post(f"{spring_path}/reviews", headers=version(active), json={"operation": "delete"})
            assert in_use.status_code == 409

            alternative_layout = {"h1": "夏季版扫码页", "variant": "single_column"}
            alternative = await editor.post(collection, json={"name": "夏季版", "layout": alternative_layout})
            assert alternative.status_code == 201, alternative.text
            alternative_path = f"{collection}/{alternative.json()['data']['id']}"
            combined = await submit_named_template(editor, alternative_path, alternative, "content", activate_on_approval=True)
            summer_active = await decide_named_template(approver, alternative_path, combined)
            summer = summer_active.json()["data"]
            assert summer["is_active"] and summer["active"] == alternative_layout
            assert (await create_code(admin, codes))["template_revision_id"] == summer["active_revision_id"]

            spring_now = await editor.get(spring_path)
            delete_pending = await submit_named_template(admin, spring_path, spring_now, "delete")
            await decide_named_template(admin, spring_path, delete_pending, status=403)
            returned = await decide_named_template(approver, spring_path, delete_pending, "return", reason="请确认是否还在使用")
            assert not returned.json()["data"]["is_archived"]
            delete_again = await submit_named_template(editor, spring_path, returned, "delete")
            archived = await decide_named_template(approver, spring_path, delete_again)
            assert archived.json()["data"]["is_archived"]
            delete_id = delete_again.json()["data"]["review"]["id"]
            approved_rows = await approver.get(reviews_path, params={**filters, "status": "approved", "page_size": 10})
            assert approved_rows.status_code == 200, approved_rows.text
            approved_rows = approved_rows.json()["data"]
            assert approved_rows["total"] == 3 and approved_rows["page_size"] == 10
            newest = approved_rows["items"][0]
            assert newest["id"] == delete_id and newest["is_archived"] and not newest["can_decide"]
            events = await review_audit_records(approver, brand, "brand_scan_template_submit", "brand_scan_template_approved")
            submitted, decided = [event for event in events if event["metadata"]["review_id"] == delete_id]
            assert submitted["review"]["stage"] == "submitted" and decided["review"]["stage"] == "approved"
            for event in (submitted, decided):
                assert event["review"]["template_name"] == "春季版" and event["review"]["operation"] == "delete"
                assert event["metadata"]["template_id"] == spring["id"]
            assert submitted["actor"]["id"] == decided["metadata"]["submitted_by"]
            assert decided["actor"]["id"] == decided["metadata"]["decided_by"] != submitted["actor"]["id"]
            items = (await editor.get(collection)).json()["data"]["items"]
            assert {item["id"] for item in items} == {default["id"], summer["id"]}
            preview = await editor.post(f"{brand_path}/scan-template/revisions/{spring_revision}/preview", json={})
            assert preview.status_code == 200, preview.text
            assert "<h1>春季版扫码页</h1>" in preview.json()["data"]["html"]
            archived_qr = (await editor.get(f"{codes}/{spring_code['id']}/content")).json()["data"]
            assert archived_qr["template_revision_id"] == spring_revision and archived_qr["layout"] == layout
            code_index = (await editor.get(codes)).json()["data"]["items"]
            assert next(item["url"] for item in code_index if item["id"] == spring_code["id"]) == spring_code["url"]

            default_now = await editor.get(default_path)
            reset = await submit_named_template(editor, default_path, default_now, "activate")
            default_again = (await decide_named_template(approver, default_path, reset)).json()["data"]
            assert default_again["is_default"] and default_again["is_active"] and default_again["active"] == {}
            assert (await create_code(admin, codes))["template_revision_id"] is None

    run(check())


def test_named_template_revisions_remain_distinct_from_the_active_layout(database_dsn):
    async def check():
        async with brand_client(database_dsn, super_admin=True) as (editor, _), AsyncExitStack() as stack:
            approver = await other_admin(editor, editor._transport, stack, "named-history-approver")
            brand = (await brand_row(editor, "charmast"))["id"]
            collection = f"{BRANDS}/{brand}/scan-template/templates"
            original_layout = {"h1": "同名模板的首版"}
            new_layout = {"h1": "同名模板的第二版"}
            created = await editor.post(collection, json={"name": "长期维护版", "layout": original_layout})
            assert created.status_code == 201, created.text
            path = f"{collection}/{created.json()['data']['id']}"
            first_pending = await submit_named_template(editor, path, created, "content", activate_on_approval=True)
            first_live = await decide_named_template(approver, path, first_pending)
            v1 = first_live.json()["data"]["active_revision_id"]

            changed = await editor.put(path, headers=version(first_live), json={"layout": new_layout})
            assert changed.status_code == 200, changed.text
            stale_save = await editor.put(path, headers=version(first_live), json={"layout": {"h1": "过期草稿"}})
            assert stale_save.status_code == 412
            content_pending = await submit_named_template(editor, path, changed, "content")
            approved = await decide_named_template(approver, path, content_pending)
            current = approved.json()["data"]
            v2 = current["approved_revision_id"]
            assert v2 != v1 and current["is_active"]
            assert current["approved"] == new_layout and current["active"] == original_layout
            activation = await submit_named_template(editor, path, approved, "activate")
            second_live = await decide_named_template(approver, path, activation)
            assert second_live.json()["data"]["active_revision_id"] == v2
            repeat = await decide_named_template(approver, path, activation, status=412)
            assert repeat.json()["code"] == "VERSION_MISMATCH"

            revisions = (await editor.get(f"{path}/revisions")).json()["data"]["items"]
            assert [(row["id"], row["revision_number"], row["is_active"]) for row in revisions] == [
                (v2, 2, True), (v1, 1, False),
            ]
            restored = await editor.post(f"{path}/revisions/{v1}/restore", headers=version(second_live),
                                         json={"replace_draft": False})
            assert restored.status_code == 200, restored.text
            row = restored.json()["data"]
            assert row["draft"] == original_layout and row["draft_restored_from_revision_number"] == 1
            assert row["approved"] == row["active"] == new_layout
            rollback = await submit_named_template(editor, path, restored, "content", activate_on_approval=True)
            rolled_back = await decide_named_template(approver, path, rollback)
            assert rolled_back.json()["data"]["active"] == original_layout
            assert rolled_back.json()["data"]["active_revision_id"] not in (v1, v2)

    run(check())


def test_category_defaults_on_new_codes_for_all_brands(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (editor, _):
            for code in ("charmast", "vrurc", "veger", "coowisty", "orfeika", "viyisi"):
                brand = (await brand_row(editor, code))["id"]
                base = f"{BRANDS}/{brand}"
                defaults = (await editor.get(f"{base}/scan-template/templates")).json()["data"]["content_defaults"]
                expected = defaults["category"]["field_values"]
                assert len(expected) == 7 and "Article 11(8)" in expected["exemption"]
                model = await create(editor, f"{base}/models", brand_model=f"QA-{code}")
                codes = f"{base}/models/{model['id']}/qr-codes"
                qr = await create_code(editor, codes)
                page = await editor.get(f"{codes}/{qr['id']}/content")
                section = page.json()["data"]["content"]["sections"]["category"]
                assert {key: field["value"] for key, field in section["fields"].items()} == expected
                assert not section["custom"]

    run(check())


def test_brand_content_defaults_are_copied_once_to_new_qr_pages_after_approval(database_dsn):
    async def check():
        async with brand_client(database_dsn, super_admin=True) as (editor, _), AsyncExitStack() as stack:
            reviewer = await other_admin(editor, editor._transport, stack, "content-default-reviewer")
            brand = (await brand_row(editor, "charmast"))["id"]
            base = f"{BRANDS}/{brand}"
            collection = f"{base}/scan-template/templates"
            model = await create(editor, f"{base}/models", brand_model="默认内容继承")
            codes = f"{base}/models/{model['id']}/qr-codes"

            async def new_page():
                code = await create_code(editor, codes)
                url = f"{codes}/{code['id']}/content"
                page = await editor.get(url)
                assert page.status_code == 200, page.text
                return url, page

            defaults = (await editor.get(collection)).json()["data"]["content_defaults"]
            assert defaults["composition"]["items"][0]["value"] == "Lithium, Graphite, Copper, Nickel"
            assert defaults["extinguishing"]["items"][0]["value"] == "Water, CO2, Dry powder, Foam"
            assert [item["value"] for item in defaults["substances"]["items"]] == ["≤0.0005%", "≤0.002%", "≤0.01%"]
            assert [item["visible"] for item in defaults["waste"]["items"]] == [True] * 5 + [False]
            assert defaults["declaration"] == {"title": "相关合规文件", "items": []}
            created = await editor.post(collection, json={"name": "预填资料", "layout": {"content_defaults": defaults}})
            assert created.status_code == 201, created.text
            path = f"{collection}/{created.json()['data']['id']}"
            defaults["composition"]["title"] = "指定材料"
            defaults["category"]["field_values"]["name"] = "Custom declaration"
            defaults["composition"]["items"][0].update(label="材料名称", value="Copper")
            note = {"id": str(uuid4()), "label": "补充说明", "value": "品牌通用说明", "visible": True}
            defaults["composition"]["items"].append(note)
            defaults["extinguishing"]["items"].clear()
            defaults["substances"]["items"][0]["value"] = ""
            draft = await editor.put(path, headers=version(created), json={"layout": {"content_defaults": defaults}})
            assert draft.status_code == 200, draft.text
            pending = await submit_named_template(editor, path, draft, "content", activate_on_approval=True)
            original_path, original = await new_page()
            before = original.json()["data"]["content"]
            assert before["sections"]["category"]["fields"]["name"]["value"].startswith("Removability")
            assert before["sections"]["composition"]["custom"][0]["value"] == "Lithium, Graphite, Copper, Nickel"

            approved = await decide_named_template(reviewer, path, pending)
            active = approved.json()["data"]
            assert active["active"]["content_defaults"] == defaults
            first_path, first = await new_page()
            data = first.json()["data"]
            assert data["template_revision_id"] == active["active_revision_id"]
            assert "content_defaults" not in data["layout"]
            sections = data["content"]["sections"]
            assert sections["category"]["fields"]["name"]["value"] == "Custom declaration"
            assert sections["composition"]["title"] == "指定材料"
            assert [(item["label"], item["value"]) for item in sections["composition"]["custom"]] == [
                ("材料名称", "Copper"), ("补充说明", "品牌通用说明"),
            ]
            assert not sections["extinguishing"]["custom"]
            assert sections["substances"]["custom"][0]["value"] == ""
            assert sections["composition"]["fields"]["description"]["visible"] is False
            sections["composition"]["custom"].pop()
            sections["composition"]["custom"][0]["value"] = ""
            saved = await editor.put(first_path, headers=version(first), json={
                key: data[key] for key in ("locale", "basic_info", "content", "attachments", "layout")
            })
            assert saved.status_code == 200, saved.text
            reloaded = (await editor.get(first_path)).json()["data"]["content"]
            assert reloaded["sections"]["composition"]["custom"] == sections["composition"]["custom"]
            _, sibling = await new_page()
            copied = sibling.json()["data"]["content"]["sections"]["composition"]["custom"]
            assert [item["value"] for item in copied] == ["Copper", "品牌通用说明"]
            assert (await editor.get(original_path)).json()["data"]["content"] == before
            assert (await editor.get(path)).json()["data"]["active"]["content_defaults"] == defaults

    run(check())
