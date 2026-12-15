from uuid import uuid4

import pytest

from app.errors import ApiError
from app.modules.catalog.model_qr_diff import compare_qr_snapshots
from app.modules.catalog.model_qr_history import snapshot_comparison


def test_diff_keeps_empty_public_fields_distinct_from_hidden_fields_and_identifies_attachment_revisions():
    attachment = {"display_name": "安全报告", "slot_key": "report-1", "version_label": "正式版"}
    common_field = {"key": "rated_voltage", "label": "Rated voltage", "value": "9 V"}

    def snapshot(rows, version):
        return {"approved": {
            "page_content": {"sections": [{
                "key": "specifications", "title": "电池特性数据表", "rows": rows,
            }]},
            "attachments": [{**attachment, "file_version_id": version}],
        }}

    current = snapshot([common_field, {"key": "rated_capacity", "label": "Rated capacity", "value": ""}], "old")
    proposed = snapshot([{**common_field, "value": "12 V"}], "new")

    assert compare_qr_snapshots(current, proposed) == [
        {"section": "电池特性数据表", "field": "额定电压", "before": "9 V", "after": "12 V"},
        {"section": "电池特性数据表", "field": "额定容量", "before": "", "after": None},
        {"section": "公开附件", "field": "安全报告",
         "before": "安全报告\n版本 正式版\n版本标识 old", "after": "安全报告\n版本 正式版\n版本标识 new"},
    ]


def test_text_only_changes_distinguish_field_names_from_values_and_compare_table_headers():
    def snapshot(button, label, fixed_header, custom_header):
        return {"approved": {
            "locale": "en",
            "ui_labels": {"download": button},
            "page_content": {"sections": [{
                "key": "materials", "title": "Materials",
                "rows": [{
                    "key": "assessment", "label": label, "kind": "table",
                    "structured": {
                        "columns": [{"id": "value", "label": custom_header}],
                        "rows": [{"id": "assessment-row", "values": {"value": "10"}}],
                    },
                }],
                "groups": [{
                    "key": "material_limits", "title": "Limits",
                    "columns": [{"key": "level", "label": fixed_header}],
                    "rows": [{"id": "limit-row", "values": {"level": "20"}}],
                }],
            }]},
        }}

    before = snapshot("Download", "Assessment", "Level", "Concentration")
    after = snapshot("Get file", "Safety assessment", "Maximum level", "Content")
    assert compare_qr_snapshots(before, after) == [
        {"section": "页面文案", "field": "下载附件", "before": "Download", "after": "Get file"},
        {"section": "Materials", "field": "Safety assessment · 字段名称", "before": "Assessment",
         "after": "Safety assessment"},
        {"section": "Materials", "field": "Safety assessment · 表头", "before": "Concentration", "after": "Content"},
        {"section": "Materials", "field": "Limits · 表头", "before": "Level", "after": "Maximum level"},
    ]


def test_comparison_uses_language_union_and_previews_only_existing_languages():
    def snapshot(version, languages, german_label):
        return {"version": version, "approved": {
            "locale": "en",
            "required_languages": languages,
            "translations": {"de": {"ui_labels": {"choose_language": german_label}}},
            "identity": {"brand_name": "Charmast"},
            "brand_theme": {},
            "basic_info": [],
            "attachments": [],
        }}

    brand = uuid4()
    before = snapshot(1, ["en", "de", "fr"], "Sprache")
    after = snapshot(2, ["en", "de", "es"], "Sprache auswählen")
    german = snapshot_comparison(before, after, brand, "de")

    assert german["locales"] == ["en", "de", "es", "fr"]
    assert german["language_changes"] == [
        {"locale": "en", "status": "unchanged"},
        {"locale": "de", "status": "modified"},
        {"locale": "es", "status": "added"},
        {"locale": "fr", "status": "removed"},
    ]
    assert german["changes"] == [
        {"section": "页面文案", "field": "选择语言", "before": "Sprache", "after": "Sprache auswählen"},
    ]
    assert 'lang="de"' in german["current_html"] and 'lang="de"' in german["proposed_html"]
    spanish = snapshot_comparison(before, after, brand, "es")
    assert spanish["current_html"] is None and 'lang="es"' in spanish["proposed_html"]
    french = snapshot_comparison(before, after, brand, "fr")
    assert 'lang="fr"' in french["current_html"] and french["proposed_html"] is None
    with pytest.raises(ApiError) as unavailable:
        snapshot_comparison(before, after, brand, "it")
    assert unavailable.value.code == "MODEL_QR_REVIEW_LANGUAGE_UNAVAILABLE"
