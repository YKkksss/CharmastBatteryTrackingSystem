from contextlib import AsyncExitStack
from uuid import uuid4

import psycopg

from app.config import PUBLICATION_LOCALES
from test_batch_links import brand_row
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS
from test_brand_scan_templates import create_code, decide_named_template, submit_named_template, version
from test_catalog_entries import create
from test_catalog_operation_permissions import catalog_users
from test_staff_authentication import database_dsn, run


def test_template_reviews_freeze_comparison_and_language_states(database_dsn):
    async def check():
        async with catalog_users(database_dsn, super_admin=True) as (admin, editor, _), AsyncExitStack() as stack:
            approver = await other_admin(admin, admin._transport, stack, "template-compare")
            brand = (await brand_row(admin, "charmast"))["id"]
            other = (await brand_row(admin, "veger"))["id"]
            brand_path = f"{BRANDS}/{brand}"
            models = f"{brand_path}/models"
            model = await create(admin, models, brand_model="对比前型号")
            codes = f"{models}/{model['id']}/qr-codes"
            original_code = await create_code(admin, codes)
            old_page = (await editor.get(f"{codes}/{original_code['id']}/content")).json()["data"]
            base = f"{brand_path}/scan-template/templates"
            foreign_base = f"{BRANDS}/{other}/scan-template/templates"
            other_templates = (await editor.get(foreign_base)).json()["data"]
            layout = {
                "h1": "审核前标题", "variant": "wide", "colors": {"heading": "#112233"},
                "section_order": ["manufacturer", "basic"], "hidden_fields": {"basic": ["rated_voltage"]},
                "hidden_attachments": [str(uuid4())],
            }
            draft = await admin.post(base, json={"name": "审核对比模板", "layout": layout})
            assert draft.status_code == 201, draft.text
            template_id = draft.json()["data"]["id"]
            path = f"{base}/{template_id}"
            translate_path = f"{path}/translations"
            reviews = "/api/v1/scan-template-reviews"
            profile = f"{brand_path}/profile-draft"
            status = (await admin.get(translate_path)).json()["data"]
            patch = {
                "locale": "de", "values": {"layout.h1": "Erste Fassung"},
                "source_units": {"layout.h1": status["source_units"]["layout.h1"]},
                "expected_revisions": {"layout.h1": None},
            }
            saved = await admin.patch(translate_path, json=patch)
            assert saved.status_code == 200, saved.text
            queued = await admin.post(translate_path, json={"locales": ["fr"]})
            assert queued.status_code == 200, queued.text
            with psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    UPDATE public.background_jobs
                    SET state = 'failed', last_error = 'translation_permission_revoked', finished_at = now()
                    WHERE kind = 'translation.scan' AND payload->>'subject_id' = %s
                """, (template_id,))

            async def comparison(response, *, locale=None):
                review = response.json()["data"]["review"]["id"]
                result = await approver.get(f"{reviews}/{review}/comparison", params={"locale": locale} if locale else None)
                assert result.status_code == 200, result.text
                return result.json()["data"]

            pending = await submit_named_template(editor, path, draft, "content")
            initial = await comparison(pending, locale="de")
            assert initial["kind"] == "create" and initial["before"] is None and initial["after"]["version"] == 1
            assert {row["locale"] for row in initial["translation_progress"]} == PUBLICATION_LOCALES
            statuses = {row["locale"]: row for row in initial["translation_progress"]}
            assert statuses["de"]["status"] == "partial" and statuses["de"]["done"] == 1
            assert statuses["fr"]["status"] == "failed" and statuses["fr"]["error"] == "translation_permission_revoked"
            assert initial["translation_changes"] == [
                {"section": "版式与标题", "field": "页面主标题", "before": None, "after": "Erste Fassung"}
            ]
            assert {row["field"] for row in initial["changes"]} >= {"页面主标题", "主标题颜色", "隐藏附件", "栏目顺序"}
            assert await comparison(pending, locale="de") == initial
            await decide_named_template(admin, path, pending, status=403)
            first = await decide_named_template(approver, path, pending)
            first_revision = first.json()["data"]["approved_revision_id"]
            profile_response = await admin.get(profile)
            changed_profile = await admin.patch(profile, headers=version(profile_response), json={"primary_color": "#224466"})
            assert changed_profile.status_code == 200, changed_profile.text
            assert await comparison(pending, locale="de") == initial

            updated_layout = {**layout, "h1": "送审后标题", "colors": {"heading": "#334455"},
                              "section_order": ["basic", "manufacturer"], "hidden_fields": {}}
            saved = await editor.put(path, headers=version(first), json={"layout": updated_layout})
            assert saved.status_code == 200, saved.text
            second_pending = await submit_named_template(editor, path, saved, "content")
            changed = await comparison(second_pending, locale="de")
            fields = {row["field"]: row for row in changed["changes"]}
            assert changed["kind"] == "update" and changed["before"]["version"] == 1
            assert changed["after"]["version"] == 2 and changed["materials_comparable"]
            assert fields["页面主标题"]["before"] == "审核前标题" and fields["页面主标题"]["after"] == "送审后标题"
            assert fields["主标题颜色"]["after"] == "#334455" and fields["品牌主色"]["after"] == "#224466"
            assert fields["基本信息 · 隐藏字段"]["after"] is None
            assert "栏目顺序" in fields
            assert any(row["before"] == "Erste Fassung" and row["after"] is None for row in changed["translation_changes"])
            assert next(row for row in changed["translation_progress"] if row["locale"] == "de")["status"] == "stale"
            second = await decide_named_template(approver, path, second_pending)

            activation = await submit_named_template(editor, path, second, "activate")
            activating = await comparison(activation)
            assert activating["kind"] == "activate" and activating["baseline"] == "active"
            assert activating["after"]["version"] == 2 and not activating["materials_comparable"]
            assert activating["impact"]["models"] == [{"id": model["id"], "brand_model": "对比前型号"}]
            assert activating["impact"]["existing_pages_updated"] == 0
            await decide_named_template(approver, path, activation, "return", status=422)
            returned = await decide_named_template(approver, path, activation, "return", reason="从历史版本恢复后再提交")
            removal = await submit_named_template(editor, path, returned, "delete")
            deleting = await comparison(removal, locale="de")
            assert deleting["kind"] == "delete" and deleting["after"] is None
            assert deleting["before"]["version"] == 2 and deleting["impact"]["models"] == []
            returned = await decide_named_template(approver, path, removal, "return", reason="保留旧模板用于对照")
            restored = await editor.post(f"{path}/revisions/{first_revision}/restore", headers=version(returned), json={})
            assert restored.status_code == 200, restored.text
            restore = await submit_named_template(editor, path, restored, "content", activate_on_approval=True)
            restoring = await comparison(restore, locale="de")
            assert restoring["kind"] == "restore" and restoring["restored_from_version"] == 1
            assert restoring["after"]["version"] == 3
            effective = await decide_named_template(approver, path, restore)
            new_code = await create_code(admin, codes)
            assert new_code["template_revision_id"] == effective.json()["data"]["active_revision_id"]
            assert (await editor.get(f"{codes}/{original_code['id']}/content")).json()["data"] == old_page
            assert (await editor.get(foreign_base)).json()["data"] == other_templates
            old_id = pending.json()["data"]["review"]["id"]
            with psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    UPDATE public.brand_scan_template_reviews SET comparison_snapshot = NULL WHERE id = %s
                """, (old_id,))
            legacy = await comparison(pending)
            assert not legacy["available"] and legacy["translation_progress"] == initial["translation_progress"]

    run(check())
