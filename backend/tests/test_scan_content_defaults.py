from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.catalog.scan_content_defaults import initial_content_defaults
from app.modules.catalog.scan_layout import BrandTemplateLayout, initial_scan_document
from app.modules.catalog.scan_translation import source_units, system_translation_units, template_translation_page


@pytest.mark.parametrize("locale", ["zh-CN", "en"])
def test_category_fields_fill_legacy_templates_once_and_keep_model_content(locale):
    defaults = initial_content_defaults()
    expected = defaults.pop("category")["field_values"]
    layout = {"content_defaults": defaults}
    section = initial_scan_document({}, layout, locale)["product_content"]["sections"]["category"]
    assert list(section["fields"]) == ["name", "category", "replaceable", "permitted", "prohibited", "instructions", "exemption"]
    assert {key: item["value"] for key, item in section["fields"].items() if item["visible"]} == expected
    assert not section["custom"]
    assert set(expected.values()) <= set(source_units(template_translation_page(layout, locale)).values())
    row = {"id": str(uuid4()), "values": {"name": "Extra", "statement": "Other"}, "visible": True}
    document = {"product_content": {"sections": {"category": {
        "fields": {"name": {"value": "Model declaration"}, "permitted": {"visible": False, "value": ""}},
        "groups": {"statements": [row]},
    }}}}
    defaults["category"] = {"title": "Brand", "items": [], "field_values": {"category": "Custom", "instructions": ""}}
    page = initial_scan_document(document, layout, locale)
    section = page["product_content"]["sections"]["category"]
    assert section["title"] == "Brand"
    assert section["fields"]["name"]["value"] == "Model declaration"
    assert section["fields"]["category"]["value"] == "Custom"
    assert section["fields"]["instructions"]["value"] == ""
    assert not section["fields"]["permitted"]["visible"]
    assert section["groups"]["statements"][0]["values"] == row["values"]
    assert initial_scan_document(page, layout, locale) == page
    assert "category" not in initial_scan_document(
        {"product_content": {"removed_sections": ["category"]}}, layout, locale,
    )["product_content"]["sections"]


@pytest.mark.parametrize("locale", ["zh-CN", "en"])
def test_symbol_and_safety_defaults_for_old_templates_and_new_pages(locale):
    saved = initial_content_defaults()
    del saved["specifications"], saved["safety"]
    layout = {"content_defaults": saved}
    page = initial_scan_document({}, layout, locale)
    sections = page["product_content"]["sections"]
    assert len(sections["specifications"]["custom"]) == 4
    assert len(sections["safety"]["custom"]) == 2
    assert "safety" not in saved
    units = system_translation_units(locale)
    for name in ("specifications", "safety"):
        assert units[f"sections.{name}.title"] == sections[name]["title"]
        for item in sections[name]["custom"]:
            assert units[f"sections.{name}.fields.{item['id']}.value"] == item["value"]
    assert initial_scan_document(page, layout, locale) == page


def test_symbol_and_safety_overrides_are_not_reinserted():
    defaults = initial_content_defaults()
    defaults["safety"]["items"] = []
    items = defaults["specifications"]["items"]
    items.pop()
    items[0]["visible"] = False
    items[1]["value"] = "品牌自定内容"
    page = template_translation_page({"content_defaults": defaults}, "en")
    sections = {section["key"]: section for section in page["page_content"]["sections"]}
    assert not sections["safety"]["rows"]
    rows = sections["specifications"]["rows"]
    assert [row["key"] for row in rows] == [items[1]["id"], items[2]["id"]]
    assert rows[0]["value"] == "品牌自定内容"


def test_model_specific_content_takes_priority_over_generic_defaults():
    symbol_slot = str(uuid4())
    content = {"sections": {
        "composition": {"groups": {"components": [{"id": str(uuid4()), "values": {"name": "Al"}}]}},
        "substances": {"groups": {"limits": [{"id": str(uuid4()), "values": {"name": "Hg", "limit": "0.0001"}}]}},
        "waste": {
            "title": "回收说明",
            "fields": {"collection": {"value": "原有回收说明"}},
            "groups": {"symbols": [{"id": str(uuid4()), "values": {}, "image_slot_key": symbol_slot}]},
        },
        "declaration": {"visible": False, "fields": {"reference": {"value": "AB-12"}}},
    }, "removed_sections": ["extinguishing"]}
    page = initial_scan_document({"product_content": content}, {}, "zh-CN")
    sections = page["product_content"]["sections"]
    assert not sections["composition"]["custom"] and not sections["substances"]["custom"]
    assert sections["composition"]["groups"]["components"][0]["values"]["name"] == "Al"
    assert sections["substances"]["groups"]["limits"][0]["values"]["limit"] == "0.0001"
    assert "extinguishing" not in sections
    assert sections["waste"]["title"] == "回收说明"
    assert sections["waste"]["fields"]["collection"]["value"] == "原有回收说明"
    assert "分类收集" not in [item["label"] for item in sections["waste"]["custom"]]
    assert sections["waste"]["fields"]["symbols"]["visible"]
    assert sections["waste"]["groups"]["symbols"][0]["image_slot_key"] == symbol_slot
    assert not sections["declaration"]["visible"]
    assert sections["declaration"]["fields"]["reference"]["value"] == "AB-12"
    assert "custom" not in content["sections"]["composition"]


def test_bilingual_defaults_preserve_edits_and_only_translate_public_values():
    defaults = initial_content_defaults()
    defaults["waste"]["items"][0]["value"] = "Brand policy"
    layout = {"content_defaults": defaults}
    for locale, title in [("zh-CN", "废物预防与管理"), ("en", "Waste prevention and management")]:
        section = initial_scan_document({}, layout, locale)["product_content"]["sections"]["waste"]
        assert section["title"] == title
        assert section["custom"][0]["value"] == "Brand policy"
        values = source_units(template_translation_page(layout, locale)).values()
        assert "Brand policy" in values and section["custom"][1]["value"] in values
        assert section["custom"][-1]["value"] not in values
    assert not initial_scan_document({}, {"content_defaults": {}}, "zh-CN")["product_content"]["sections"]


def test_default_fields_validate_scope_and_identifiers():
    defaults = initial_content_defaults()
    with pytest.raises(ValidationError):
        BrandTemplateLayout(content_defaults={"unknown": defaults["waste"]})
    defaults["waste"]["items"].append(defaults["composition"]["items"][0])
    with pytest.raises(ValidationError):
        BrandTemplateLayout(content_defaults=defaults)
