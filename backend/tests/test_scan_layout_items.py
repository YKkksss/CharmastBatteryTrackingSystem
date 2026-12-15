from copy import deepcopy
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.catalog.product_content import ProductContent, visible_files
from app.modules.catalog.publication_page import project_for_page, render_page
from app.modules.catalog.publication_store import ModelQrReleaseRoute, prepare_release
from app.modules.catalog.scan_layout import BrandScanLayout, apply_default_sections, page_layout
from test_publication_page import approved_page


def test_dynamic_layout_orders_only_matching_ids_in_preview_and_release(tmp_path):
    def identifier():
        return str(uuid4())

    extra, hidden_column, hidden_row, first_row, last_row = [identifier() for _ in range(5)]
    custom_group, removed_group, foreign = [identifier() for _ in range(3)]
    file_slots = [identifier() for _ in range(4)]
    doc = {"product_content": {
        "sections": {
            "manufacturer": {
                "fields": {"name": {"value": "Disclosed producer"}, "phone": {"value": "Hidden telephone"}},
                "custom": [{"id": extra, "label": "Custom producer field", "value": "Extra producer", "kind": "text"},
                           {"id": hidden_column, "label": "Hidden producer field", "kind": "text"},
                           {"id": identifier(), "label": "Source hidden", "kind": "text", "visible": False}],
            },
            "composition": {"groups": {"components": [
                {"id": first_row, "values": {"name": "First component"}},
                {"id": hidden_row, "values": {"name": "Hidden component"}},
                {"id": last_row, "values": {"name": "Last component"}},
            ]}},
        },
        "custom_sections": [{"id": custom_group, "title": "Extra section"}, {"id": removed_group, "title": "Hidden section"}],
    }}
    original = deepcopy(doc)
    layout = BrandScanLayout.model_validate({
        "section_order": [foreign, custom_group, "composition", "manufacturer"],
        "hidden_sections": [removed_group],
        "field_order": {"manufacturer": [foreign, extra, "name"]},
        "hidden_fields": {"manufacturer": ["phone", hidden_column], "basic": ["model"]},
        "row_order": {"composition.components": [foreign, last_row]},
        "hidden_rows": {"composition.components": [hidden_row]},
        "attachment_order": [foreign, file_slots[1]], "hidden_attachments": [file_slots[2]],
    }).model_dump(exclude_none=True)
    document = apply_default_sections(doc, layout)
    ProductContent.model_validate(document["product_content"])
    assert doc == original and foreign not in document["product_content"]["order"]
    assert document["product_content"]["order"][:3] == [custom_group, "composition", "manufacturer"]
    files = [{"slot_key": slot, "display_name": f"File {i}", "description": "", "role": "report",
              "external_url": f"https://example.com/{i}.pdf", "visible": i < 3} for i, slot in enumerate(file_slots)]
    approved = approved_page()
    approved["layout"] = page_layout(layout)
    approved["attachments"] = [f for f in visible_files(document, files, approved["layout"]) if f["visible"]]
    assert [f["slot_key"] for f in approved["attachments"]] == [file_slots[1], file_slots[0]]
    approved["page_content"] = project_for_page(document, approved["basic_info"], approved["identity"], "en", layout=approved["layout"])
    approved["qr_token"] = uuid4().hex
    route = ModelQrReleaseRoute("support.charmast.com", f"/battery-info/utopia/m-{uuid4().hex}", approved["qr_token"])
    release, _ = prepare_release(tmp_path, route, uuid4(), approved, {}, None)
    assets = {f["slot_key"]: f["external_url"] for f in approved["attachments"]}
    preview = render_page(approved, assets, model_preview=True).decode()
    for html in (preview, (release / "index.html").read_text(encoding="utf-8")):
        assert html.index("Extra producer") < html.index("Disclosed producer", html.index('id="manufacturer"'))
        assert html.index("Last component") < html.index("First component")
        assert html.index("File 1") < html.index("File 0")
        assert all(value not in html for value in (
            "Hidden producer field", "Hidden telephone", "Hidden component", "Hidden section", "Source hidden",
            "https://example.com/2.pdf", "https://example.com/3.pdf", approved["identity"]["model"],
        ))


@pytest.mark.parametrize("invalid", [
    {"hidden_fields": {"basic": ["invented"]}},
    {"field_order": {"manufacturer": ["phone", "phone"]}},
    {"hidden_rows": {"manufacturer.components": []}},
    {"row_order": {"composition.components": ["current-position-1"]}},
    {"hidden_attachments": [str(uuid4())] * 2},
    {"section_order": ["unknown-section"]},
])
def test_dynamic_layout_rejects_ambiguous_or_unknown_keys(invalid):
    with pytest.raises(ValidationError):
        BrandScanLayout.model_validate(invalid)
