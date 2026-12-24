from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.errors import ApiError
from app.modules.catalog.entry_content import BASIC_FIELDS, basic_info_view
from app.modules.catalog.model_import_template import apply_import_template
from app.modules.catalog.product_content import (
    ContentForm,
    apply_form,
    content_image_slots,
    form_from_document,
    missing_required_fields,
    project_content,
    visible_files,
)
from app.modules.catalog.scan_content_exchange import export_scan_content, import_scan_content


def custom_field(kind, value, label="Test field"):
    return {"id": str(uuid4()), "label": label, "kind": kind, "value": value}


def document_with_fields(*fields, **content):
    body = {"locale": "en", "basic_info": {"rated_capacity": "8–12 Ah"}, "content": {
        "sections": {"basic": {"custom": fields}}, **content,
    }}
    return apply_form({}, ContentForm.model_validate(body))


def test_structured_fields_round_trip_and_use_shared_measurement():
    list_items = [{"id": str(uuid4()), "value": text} for text in ("First", "Second", "Third")]
    column = str(uuid4())
    table_rows = [{"id": str(uuid4()), "values": {column: value}} for value in ("0", "1")]
    measurement = custom_field("measurement", {"number": "0.00", "unit": "kg"})
    month = custom_field("month", "2026-12")
    listing = custom_field("list", {"items": list_items})
    table = custom_field("table", {"columns": [{"id": column, "label": "Result"}], "rows": table_rows})
    legacy = custom_field("text", "8–12 Ah")
    document = document_with_fields(measurement, month, legacy, listing, table,
                                    basic_measurements={"rated_capacity": {"number": "10.0", "unit": "Ah"}})
    assert basic_info_view(document)["rated_capacity"] == "10.0 Ah"
    assert apply_form(document, ContentForm.model_validate(form_from_document(document, "en"))) == document
    layout = {
        "field_order": {"basic": ["rated_capacity", month["id"], measurement["id"]]},
        "row_order": {f"basic.{listing['id']}": [list_items[2]["id"]]},
        "hidden_rows": {f"basic.{listing['id']}": [list_items[1]["id"]]},
    }
    public = project_content(document, [], {}, "en", BASIC_FIELDS, layout=layout)
    sections = {section["key"]: section["rows"] for section in public["sections"]}
    assert [row["value"] for row in sections["basic"][:3]] == ["10.0 Ah", "2026-12", "0.00 kg"]
    assert next(row["value"] for row in sections["specifications"] if row["key"] == "rated_capacity") == "10.0 Ah"
    rows = {row["key"]: row for row in sections["basic"]}
    assert rows[legacy["id"]]["value"] == "8–12 Ah"
    assert [item["value"] for item in rows[listing["id"]]["structured"]["items"]] == ["Third", "First"]
    assert rows[table["id"]]["structured"]["rows"][0]["values"] == {column: "0"}


@pytest.mark.parametrize(("kind", "value"), [
    ("measurement", {"number": "1,15", "unit": "kg"}),
    ("month", "2026-13"),
    ("image", {"slot_key": "remote.png"}),
    ("table", {"rows": [{"id": str(uuid4()), "values": {str(uuid4()): "unknown column"}}]}),
])
def test_rejects_invalid_structured_field_values(kind, value):
    with pytest.raises(ValidationError):
        document_with_fields(custom_field(kind, value))


def test_qr_manufacture_date_is_independent_from_batch_identity():
    content = {"basic": {"fields": {"manufacture_date": {"value": "2026-12"}}}}
    document = document_with_fields(sections=content, basic_hidden=["manufacture_month"])
    public = project_content(document, [], {"manufacture_month": "2025-10"}, "en", BASIC_FIELDS)
    basic = next(section for section in public["sections"] if section["key"] == "basic")
    assert next(row["value"] for row in basic["rows"] if row["key"] == "manufacture_date") == "2026-12"
    assert all(row["key"] != "manufacture_month" for row in basic["rows"])


@pytest.mark.parametrize("value", ["2026-12", "2026-12-11"])
def test_qr_manufacture_date_accepts_month_or_day(value):
    content = {"basic": {"fields": {"manufacture_date": {"value": value}}}}
    document = document_with_fields(sections=content)
    public = project_content(document, [], {}, "en", BASIC_FIELDS)
    basic = next(section for section in public["sections"] if section["key"] == "basic")
    assert next(row["value"] for row in basic["rows"] if row["key"] == "manufacture_date") == value


@pytest.mark.parametrize("value", ["2026-13", "2026-02-29", "2026-12-1", "2026/12"])
def test_qr_manufacture_date_rejects_invalid_format(value):
    content = {"basic": {"fields": {"manufacture_date": {"value": value}}}}
    with pytest.raises(ValidationError):
        document_with_fields(sections=content)


def test_excel_template_merge_preserves_structured_fields_and_applies_new_measurements():
    field = custom_field("measurement", {"number": "42", "unit": "g"}, "Weight")
    document = document_with_fields(field, basic_measurements={"rated_capacity": {"number": "10", "unit": "Ah"}})
    supplied = {"locale": "en", "basic_info": {"rated_capacity": "9000 mAh"}, "content": {"sections": {
        "basic": {"custom": [custom_field("text", "40–42 g", "Weight")]},
    }}}
    merged = apply_import_template(supplied, {"source_data": document, "source_locale": "en", "id": str(uuid4())})
    saved = apply_form(document, ContentForm.model_validate({key: merged[key] for key in ("locale", "basic_info", "content")}))
    assert basic_info_view(saved)["rated_capacity"] == "9000 mAh"
    assert [field["value"] for field in saved["product_content"]["sections"]["basic"]["custom"]] == [
        {"number": "42", "unit": "g"}, "40–42 g",
    ]


@pytest.mark.parametrize("file_format", ["csv", "xlsx"])
def test_scan_content_exchange_retains_types_layout_and_image_slots(file_format):
    slot = str(uuid4())
    image = custom_field("image", {"slot_key": slot})
    fields = [image, *(custom_field("textarea", "电池说明🔋\n" * 780) for _ in range(3))]
    document = document_with_fields(*fields, basic_measurements={"rated_capacity": {"number": "10", "unit": "Ah"}})
    payload = {**form_from_document(document, "en"), "layout": {"hidden_fields": {"basic": [image["id"]]}},
               "attachments": [{"slot_key": slot, "file_version_id": str(uuid4()), "grant_id": str(uuid4()),
                                "role": "symbol", "display_name": "图", "visible": True}]}
    assert import_scan_content(export_scan_content(payload, file_format), file_format) == payload
    with pytest.raises(ApiError, match="SCAN_CONTENT_EXCHANGE_INVALID"):
        import_scan_content(b"invalid file", file_format)


def test_custom_text_section_without_attachments_can_be_previewed():
    section_id = str(uuid4())
    section = {"id": section_id, "title": "Importer information",
               "fields": [custom_field("text", "Importer name", "Name")]}
    document = document_with_fields(custom_sections=[section])

    assert visible_files(document, []) == []
    page = project_content(document, [], {}, "en", BASIC_FIELDS)
    preview_section = next(item for item in page["sections"] if item["key"] == section_id)
    assert preview_section["rows"][0]["value"] == "Importer name"


def test_inline_images_follow_custom_section_and_field_visibility():
    section_id, image_slot = str(uuid4()), str(uuid4())
    image = custom_field("image", {"slot_key": image_slot}, "Importer illustration")
    section = {"id": section_id, "title": "Importer information", "fields": [image]}
    document = document_with_fields(custom_sections=[section])
    attachment = {"slot_key": image_slot, "role": "product_image", "visible": True}

    assert content_image_slots(document) == {image_slot}
    assert visible_files(document, [attachment]) == [{**attachment, "content_inline": True}]
    assert visible_files(document, [attachment], {"hidden_sections": [section_id]}) == []
    assert visible_files(document, [attachment], {"hidden_fields": {section_id: [image["id"]]}}) == []


def test_hidden_inline_images_are_removed_from_public_files_and_required_uses_visible_values():
    symbol_slot, image_slot, legacy_slot = (str(uuid4()) for _ in range(3))
    symbol_row = str(uuid4())
    image = custom_field("image", {"slot_key": image_slot}, "Product illustration")
    list_row = {"id": str(uuid4()), "value": "Only visible when enabled"}
    listing = custom_field("list", {"items": [list_row]}, "Safety notices")
    zero = custom_field("measurement", {"number": "0", "unit": "g"})
    incomplete = custom_field("measurement", {"number": "0"}, "Weight")
    content = {"basic": {"custom": [image, listing, zero, incomplete]}, "waste": {"groups": {"symbols": [
        {"id": symbol_row, "values": {"name": "CE"}, "image_slot_key": symbol_slot},
    ]}}}
    document = document_with_fields(sections=content)
    assert content_image_slots(document) == {symbol_slot, image_slot}
    attachments = [{"slot_key": slot, "role": "symbol", "visible": True}
                   for slot in (symbol_slot, image_slot, legacy_slot)]
    layout = {
        "hidden_fields": {"waste": ["symbols"]},
        "hidden_rows": {f"basic.{listing['id']}": [list_row["id"]]},
        "required_fields": {"basic": [image["id"], listing["id"], zero["id"], incomplete["id"]]},
    }
    files = visible_files(document, attachments, layout)
    assert files == [{**attachments[1], "content_inline": True}, attachments[2]]
    fields = missing_required_fields(document, [], {}, "en", layout, files)
    assert [field["label"] for field in fields] == ["Safety notices", "Weight"]
    assert all(field["section"] == "basic" and field["section_label"] == "Basic information" for field in fields)
    layout["hidden_fields"]["basic"] = [listing["id"], incomplete["id"]]
    assert missing_required_fields(document, [], {}, "en", layout, files) == []
    assert [row["key"] for row in missing_required_fields(document, [], {}, "en", layout, [])] == [image["id"]]
