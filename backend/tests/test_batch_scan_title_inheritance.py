from contextlib import AsyncExitStack
from dataclasses import replace

import psycopg

from app.modules.catalog.publication_page import render_page
from test_batch_delete_and_audit import reserve_address
from test_batch_links import brand_row, verify_existing_domain
from test_batch_publication import publication_batch, read_preview
from test_batch_reviews import other_admin, send_review
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import sample
from test_file_library import config
from test_staff_authentication import database_dsn, run


def payload(response, expected=200):
    assert response.status_code == expected, response.text
    return response.json()["data"]


def version(response):
    return {"If-Match": response.headers["etag"]}


def content_form(view):
    return {key: view[key] for key in ("locale", "basic_info", "content", "attachments")}


def test_batch_inherits_pinned_title_overrides_and_freezes_published_settings(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), emergency_publication_languages={"charmast": ("en",)},
                           publication_review_required=True)
        async with brand_client(database_dsn, settings=settings, super_admin=True) as (editor, _), AsyncExitStack() as stack:
            reviewer = await other_admin(editor, editor._transport, stack, "batch-title-reviewer")
            brand = await brand_row(editor, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            model_path, _, variant = await sample(editor, brand_path)
            model_draft = f"{model_path}/draft/content"
            _, legacy_path = await publication_batch(editor, brand, variant, "TITLE-LEGACY",
                                                     basic={"rated_voltage": "3.7 V"})
            legacy_content = await editor.get(f"{legacy_path}/draft/content")
            with psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    UPDATE public.content_revisions SET source_data = source_data - 'inherited_scan_layout'
                    WHERE id = %s
                """, (payload(legacy_content)["revision_id"],))

            template = f"{brand_path}/scan-template"
            brand_layout = {
                "h1": "品牌 {{battery_model}}", "title": "资料 {{batch_code}}",
                "hidden_sections": ["manufacturer"], "colors": {"heading": "#123456"},
            }
            saved_template = await editor.put(template, headers=version(await editor.get(template)),
                                              json={"layout": brand_layout})
            payload(saved_template)
            pending = await editor.post(f"{template}/reviews", headers=version(saved_template))
            payload(pending, 201)
            payload(await reviewer.post(f"{template}/reviews/decision", headers=version(pending),
                                        json={"decision": "approve"}))

            current_model = await editor.get(model_draft)
            result = await editor.put(model_draft, headers=version(current_model), json={
                **content_form(payload(current_model)), "layout": {"h1": "型号 {{factory_model}}"},
            })
            model_view = payload(result)
            assert model_view["inherited_layout"] == brand_layout
            inherited = {**brand_layout, "h1": "型号 {{factory_model}}"}

            legacy = await editor.get(f"{legacy_path}/draft/content")
            legacy_view = payload(legacy)
            legacy_form = content_form(legacy_view)
            assert legacy_view["can_adopt_layout"] is True and legacy_view["inherited_layout"] == {}
            preview_path = f"{legacy_path}/draft/content-preview"
            original = payload(await editor.post(preview_path, json=legacy_form))
            assert "<h1>型号 000X-A</h1>" not in original["html"]
            preview = payload(await editor.post(preview_path, json={**legacy_form, "inherit_current_layout": True}))
            assert preview["inherited_layout"] == inherited and "<h1>型号 —</h1>" in preview["html"]
            assert "000X-A" not in preview["html"]
            assert payload(await editor.get(f"{legacy_path}/draft/content"))["can_adopt_layout"] is True
            adopted = payload(await editor.put(f"{legacy_path}/draft/content", headers=version(legacy), json={
                **legacy_form, "inherit_current_layout": True,
            }))
            assert adopted["inherited_layout"] == inherited and adopted["can_adopt_layout"] is False

            batch, path = await publication_batch(editor, brand, variant, "TITLE-NEW", basic={"rated_voltage": "3.7 V"})
            draft_path = f"{path}/draft/content"
            draft = await editor.get(draft_path)
            view = payload(draft)
            assert view["layout"] == {} and view["inherited_layout"] == inherited
            batch_layout = {"h1": "批次 {{batch_code}}", "hidden_sections": [],
                            "colors": {"table_background": "#eeeeee"}}
            updated = payload(await editor.put(draft_path, headers=version(draft), json={
                **content_form(view), "layout": batch_layout,
            }))
            assert updated["layout"] == batch_layout
            verify_existing_domain(database_dsn, brand["id"])
            await reserve_address(editor, brand, batch)
            preview = await read_preview(editor, path)
            assert preview["blockers"] == []
            assert preview["layout_titles"] == {"h1": "批次 TITLE-NEW", "title": "资料 TITLE-NEW"}
            assert preview["layout"]["colors"] == {"heading": "#123456", "table_background": "#eeeeee"}
            review = payload(await send_review(editor, path, preview), 201)
            frozen = review["submitted"]
            assert frozen["identity"]["factory_model"] == "000X-A"
            assert frozen["title_format"] == 1
            html = render_page(frozen, {}, dynamic_titles=True).decode()
            assert "<h1>批次 TITLE-NEW</h1>" in html
            assert f'<title>Battery Information · {frozen["identity"]["model"]}</title>' in html
            assert 'id="manufacturer"' in html

            model_after = await editor.get(model_draft)
            payload(await editor.put(model_draft, headers=version(model_after), json={
                **content_form(payload(model_after)), "layout": {"h1": "后续 {{battery_model}}", "title": "后续资料"},
            }))
            _, later_path = await publication_batch(editor, brand, variant, "TITLE-LATER",
                                                     basic={"rated_voltage": "3.7 V"})
            later = payload(await editor.get(f"{later_path}/draft/content"))
            assert later["inherited_layout"]["h1"] == "后续 {{battery_model}}"
            assert later["inherited_layout"]["title"] == "后续资料"
            prior = payload(await editor.get(draft_path))
            assert prior["inherited_layout"] == inherited and prior["layout"] == batch_layout
            refreshed = payload(await editor.get(f"/api/v1/batch-reviews/{review['id']}"))
            assert refreshed["submitted"] == frozen

    run(check())
