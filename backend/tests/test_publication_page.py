from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.config import PUBLICATION_LOCALES
from app.modules.catalog import publication_store, publication_verification
from app.modules.catalog.entry_content import FACTORY_LOCATION_LABELS
from app.modules.catalog.product_content import visible_files
from app.modules.catalog.publication_page import BRAND_HOSTS, project_for_page, render_page
from app.modules.catalog.publication_store import (
    RELEASE_LAYOUT, ModelQrReleaseRoute, PublicationError, ReleaseRoute, attachment_name, encoded_json, prepare_release,
    prepare_restored_release,
)
from app.modules.catalog.scan_layout import ScanTitleLayout


def approved_page(locale="en"):
    return {
        "locale": locale,
        "identity": {
            "brand_name": "charmast", "model": "PB100", "color": "Yellow",
            "batch_code": "0001", "manufacture_month": "2026-12",
        },
        "brand_theme": {"primary_color": "#46BDCB", "official_website_url": "https://charmast.com/"},
        "basic_info": [
            {"key": "product_name", "value": "Battery pack <12 Wh>"},
            {"key": "rated_voltage", "value": "3.7 V"},
        ],
        "attachments": [],
    }


@pytest.mark.parametrize("hidden", [None, "reports", "declaration"])
def test_compliance_panel_keeps_visible_fields_and_files(hidden):
    approved = approved_page("zh-CN")
    document = {"sections": {
        "declaration": {"title": "声明与文件", "visible": hidden != "declaration",
                        "fields": {"reference": {"value": "DOC-001"}}},
        "reports": {"title": "相关测试报告", "visible": hidden != "reports",
                    "groups": {"links": [{"id": "row", "values": {"name": "QA-link", "url": "https://example.org/report"}}]}},
    }}
    approved["page_content"] = project_for_page({"product_content": document}, [], approved["identity"], "zh-CN")
    approved["attachments"] = [
        {"role": role, "slot_key": role, "display_name": role, "media_type": "application/pdf", "description": ""}
        for role in ("declaration", "report")
    ]
    html = render_page(approved, {"declaration": "/doc.pdf", "report": "/qa.pdf"}).decode()
    assert html.count('id="documents"') == 1
    assert '<span>相关合规文件</span></h2>' in html
    assert 'id="declaration"' not in html
    assert ("DOC-001" in html) == (hidden != "declaration")
    assert ('href="/doc.pdf"' in html) == (hidden != "declaration")
    assert ('href="/qa.pdf"' in html) == (hidden != "reports")
    assert ("QA-link" in html) == (hidden != "reports")


def test_consumer_layout_escapes_approved_content_and_links_only_public_files():
    approved = approved_page()
    approved["attachments"] = [{
        "slot_key": "report", "media_type": "application/pdf", "version_label": "V1",
        "display_name": 'Test "A" / PDF', "description": "<strong>Published</strong>",
        "original_filename": "internal-path.pdf", "file_id": "private-file-id",
    }]
    html = render_page(approved, {"report": "/batch/files/file.pdf", "logo": "/batch/files/logo.png"}).decode()
    assert '<html lang="en">' in html
    assert 'href="https://charmast.com/"' in html
    assert '<img src="/batch/files/logo.png" alt="charmast"' in html
    assert '<span class="brand-wordmark">charmast</span>' in html
    assert '<h1>Battery pack &lt;12 Wh&gt;</h1>' in html
    assert '<dt>Colour</dt><dd>Yellow</dd>' in html
    assert '<dt>Batch number</dt><dd>0001</dd>' in html
    assert '<nav class="contents"' in html and '<a href="#documents">Documents</a>' in html
    assert '<div class="wrap mobile-nav"><details><summary>' in html
    assert 'id="preview-menu"' not in html
    assert 'class="field-row"><dt>Rated voltage</dt>' in html
    assert '<a class="file-view" href="/batch/files/file.pdf"' in html
    assert 'download="Test &quot;A&quot; _ PDF.pdf"' in html
    assert 'PDF · V1' in html
    assert '&lt;strong&gt;Published&lt;/strong&gt;' in html
    assert 'internal-path.pdf' not in html and 'private-file-id' not in html


@pytest.mark.parametrize("locale", sorted(PUBLICATION_LOCALES))
def test_factory_identity_is_private_even_in_old_snapshots(locale):
    approved = approved_page(locale)
    approved["identity"]["factory_model"] = "PRIVATE-1234"
    approved["layout"] = {"title": "PB100 {{factory_model}}", "h1": "PB100 {{factory_model}}"}
    approved["basic_info"].append({"key": "manufacture_location", "value": "Address 123"})
    approved["page_content"] = project_for_page(
        {"product_content": {}}, approved["basic_info"], approved["identity"], locale,
    )
    rows = next(section["rows"] for section in approved["page_content"]["sections"] if section["key"] == "basic")
    assert not any(row["key"] == "factory_model" for row in rows)
    rows.append({"key": "factory_model", "label": "Factory model", "value": "PRIVATE-1234"})
    next(row for row in rows if row["key"] == "manufacture_location")["label"] = "Place of manufacture"
    approved["basic_info"].append({"key": "factory_model", "value": "PRIVATE-1234"})
    for content in (approved["page_content"], None):
        html = render_page({**approved, "page_content": content}, {}).decode()
        assert not any(value in html for value in ("PRIVATE-1234", "Factory model", "Place of manufacture"))
        assert FACTORY_LOCATION_LABELS[locale] in html and "Address 123" in html
    assert FACTORY_LOCATION_LABELS["en"] == "Place of factory"
    assert FACTORY_LOCATION_LABELS["zh-CN"] == "制造地点"


def test_restore_old_release_keeps_factory_model_private(tmp_path):
    approved = approved_page()
    approved["basic_info"].append({"key": "manufacture_location", "value": "Factory 01"})
    route = ModelQrReleaseRoute("support.charmast.com", f"/battery-info/utopia/m-{uuid4().hex}", uuid4().hex)
    source_id = uuid4()
    source, _ = prepare_release(tmp_path, route, source_id, approved, {}, None)
    manifest = loads((source / "manifest.json").read_bytes())
    for filename in manifest["pages"]:
        page = source / filename
        page.write_bytes(page.read_bytes().replace(b"Place of factory", b"Place of manufacture") + b"PRIVATE-1234")
        manifest["pages"][filename] = sha256(page.read_bytes()).hexdigest()
    stored = encoded_json(manifest)
    (source / "manifest.json").write_bytes(stored)
    restored, _ = prepare_restored_release(tmp_path, route, uuid4(), source_id, sha256(stored).hexdigest(), approved, {})
    html = (restored / "index.html").read_bytes()
    assert b"PRIVATE-1234" not in html and b"Place of factory" in html and b"Factory 01" in html


def test_consumer_language_and_empty_attachment_section():
    approved = approved_page("zh-CN")
    approved["brand_theme"]["official_website_url"] = "http://unapproved.example/"
    html = render_page(approved, {}).decode()
    assert '<html lang="zh-CN">' in html
    assert 'aria-haspopup="dialog"' in html
    assert '当前语言' in html
    assert '简体中文' in html and '2026年12月' in html
    assert '额定电压' in html and '基本信息' in html
    assert 'href="#documents"' not in html and 'id="documents"' not in html
    assert 'unapproved.example' not in html


def test_consumer_language_control_is_explicitly_selectable():
    approved = approved_page("en")
    html = render_page(approved, {}).decode()
    assert 'aria-haspopup="dialog"' in html
    assert '<li data-locale="de" class="is-disabled" aria-disabled="true">' in html
    approved["required_languages"] = ["en", "zh-CN"]
    html = render_page(approved, {}).decode()
    assert 'aria-haspopup="dialog"' in html
    assert '<span class="language-chevron" aria-hidden="true"></span>' in html
    assert '<li data-locale="zh-CN"><a ' in html
    assert '<li data-locale="de" class="is-disabled" aria-disabled="true">' in html
    assert 'border-bottom: 1.5px solid currentColor' in html


def test_brand_logo_is_used_as_favicon_fallback():
    html = render_page(approved_page("en"), {"logo": "/brand-logo.png"}).decode()
    assert '<link rel="icon" href="/brand-logo.png">' in html


def test_brand_logo_takes_precedence_over_scan_page_favicon():
    html = render_page(approved_page("en"), {
        "logo": "/brand-logo.png", "favicon": "/scan-page-favicon.png",
    }).decode()
    assert '<link rel="icon" href="/brand-logo.png">' in html
    assert '<link rel="icon" href="/scan-page-favicon.png">' not in html


@pytest.mark.parametrize("draft, model_preview", [(True, False), (False, True), (True, True)])
def test_scan_preview_shows_language_chevron_without_public_navigation(draft, model_preview):
    approved = {**approved_page(), "draft_preview": draft, "required_languages": ["en", "zh-CN"]}
    html = render_page(approved, {}, model_preview=model_preview).decode()
    assert '<span>English</span><span class="language-chevron" aria-hidden="true"></span>' in html
    assert 'popovertarget="languages"' not in html and 'id="languages"' not in html
    assert "<script" not in html


def test_layout_title_fields_render_from_the_public_snapshot(tmp_path):
    approved = approved_page("zh-CN")
    approved["title_format"] = 1
    approved["identity"]["model"] = "<PB100> {{batch_code}}"
    approved["identity"]["factory_model"] = "Internal ID"
    approved["layout"] = {
        "h1": "资料 {{ battery_model }} · {{factory_model}}",
        "title": "{{product_name}} · {{batch_code}} · {{manufacture_month}}",
        "hidden_fields": {"basic": ["factory_model"]},
    }
    approved["page_content"] = project_for_page(
        {"product_content": {}}, approved["basic_info"], approved["identity"], "zh-CN", layout=approved["layout"],
    )
    route = ModelQrReleaseRoute("support.charmast.com", f"/battery-info/utopia/m-{uuid4().hex}", uuid4().hex)
    release, _ = prepare_release(tmp_path, route, uuid4(), approved, {}, None)
    for html in (render_page(approved, {}, model_preview=True).decode(), (release / "index.html").read_text(encoding="utf-8")):
        assert "<h1>资料 &lt;PB100&gt; {{batch_code}} · —</h1>" in html
        assert "<title>Battery Information · &lt;PB100&gt; {{batch_code}}</title>" in html
        assert "Internal ID" not in html


def test_layout_title_fields_preserve_absent_values_and_legacy_literals(tmp_path):
    approved = approved_page()
    del approved["identity"]["batch_code"]
    approved["layout"] = {"h1": "Information {{batch_code}}", "title": "Old {{unknown}}"}

    current = render_page(approved, {}).decode()
    assert "<h1>Information —</h1>" in current
    assert "<title>Battery Information · PB100</title>" in current

    legacy = render_page(approved, {}, dynamic_titles=False).decode()
    assert "<h1>Information {{batch_code}}</h1>" in legacy
    route = ModelQrReleaseRoute("support.charmast.com", f"/battery-info/utopia/m-{uuid4().hex}", uuid4().hex)
    release, _ = prepare_release(tmp_path, route, uuid4(), approved, {}, None)
    assert (release / "index.html").read_text(encoding="utf-8") == legacy

    assert ScanTitleLayout(h1="{{ battery_model }}").h1 == "{{ battery_model }}"
    with pytest.raises(ValidationError, match="未支持"):
        ScanTitleLayout(title="{{unknown}}")


@pytest.mark.parametrize("model_preview", [False, True])
def test_summary_identity_respects_basic_visibility(model_preview):
    approved = approved_page()
    hidden = ["model", "color", "manufacture_month"]
    document = {"product_content": {"basic_hidden": hidden}}
    approved["page_content"] = project_for_page(document, approved["basic_info"], approved["identity"], "en")

    html = render_page(approved, {}, model_preview=model_preview).decode()
    assert '<dl class="identity"><div><dt>Batch number</dt><dd>0001</dd></div></dl>' in html
    assert all(value not in html for value in ("PB100", "Yellow", "2026-12"))
    assert "<title>Battery Information</title>" in html

    hidden.append("batch_code")
    approved["page_content"] = project_for_page(document, approved["basic_info"], approved["identity"], "en")
    html = render_page(approved, {}, model_preview=model_preview).decode()
    assert '<dl class="identity">' not in html
    assert "<h1>Battery information</h1>" in html


def test_brand_pages_preview_uses_full_layout_and_visible_values():
    approved = approved_page()
    approved["identity"]["brand_name"] = "Renamed brand"
    approved["draft_preview"] = True
    approved["basic_info"].extend([
        {"key": "battery_category", "value": "Portable battery"},
        {"key": "chemistry", "value": "Li-ion"},
        {"key": "rated_capacity", "value": "10,000 mAh"},
    ])
    custom_section_id = str(uuid4())
    document = {"product_content": {
        "custom_sections": [{
            "id": custom_section_id, "title": "Storage conditions", "visible": True,
            "fields": [{"id": str(uuid4()), "label": "Humidity", "value": "45% - 75%", "kind": "text", "visible": True}],
        }],
        "sections": {
            "summary": {"fields": {"regulation": {"value": "EU 2023/1542"}, "subtitle": {"value": "Public batch dossier"}}},
            "basic": {"title": "& New title"},
            "composition": {"groups": {"components": [
                {"id": str(uuid4()), "values": {"name": "LFP", "proportion": "< 10%"}},
            ]}},
            "extinguishing": {"groups": {"agents": [
                {"id": str(uuid4()), "values": {"name": "CO2"}},
            ]}},
            "safety": {"groups": {
                "warnings": [{"id": str(uuid4()), "values": {"text": "Do not puncture"}}],
                "precautions": [{"id": str(uuid4()), "values": {"text": "Store dry"}}],
            }},
        },
    }}
    approved["page_content"] = project_for_page(document, approved["basic_info"], approved["identity"], "en", draft_preview=True)
    for host, code in BRAND_HOSTS.items():
        html = render_page(approved, {}, host=host).decode()
        assert f'data-brand="{code}"' in html
        header = html.split('<header class="page-header">', 1)[1].split("</header>", 1)[0]
        assert 'class="wrap mobile-nav"' in header and 'href="#preview-menu"' in header
        assert 'href="#documents"' not in header
        reading = html.split('<div class="wrap reading-layout">', 1)[1]
        assert '<nav class="contents"' in reading and 'class="wrap mobile-nav"' not in reading
        assert reading.count('class="toc-number"') == header.count('class="toc-number"') == 11
        assert html.count('<section class="panel"') == 11
        assert 'href="#documents"' not in html and 'id="documents"' not in html
        assert '&amp; New title' in html and 'LFP' in html and '&lt; 10%' in html
        assert 'Electrical specifications' in html and '<dl class="metrics">' in html
        assert '<dt>Country of origin</dt><dd class="field-value">—</dd>' in html
        assert 'class="field-group group-agents"' in html and 'CO2' in html
        assert 'class="field-group group-warnings"' in html and 'Do not puncture' in html
        assert 'class="field-group group-precautions"' in html and 'Store dry' in html
        assert 'Storage conditions' in html and 'Humidity' in html and '45% - 75%' in html
        assert 'class="category-chip">Portable battery · Li-ion</span>' in html
        if code == "orfeika":
            assert 'class="hero-kpis"' not in html and 'class="hero-image' not in html
        else:
            assert 'class="hero-kpis"' in html and '10,000 mAh' in html and 'class="hero-image hero-image-empty"' in html

    document["product_content"]["removed_sections"] = ["manufacturer"]
    approved["page_content"] = project_for_page(document, approved["basic_info"], approved["identity"], "en", draft_preview=True)
    assert 'id="manufacturer"' not in render_page(approved, {}).decode()


@pytest.mark.parametrize("draft_preview", [False, True])
def test_visible_empty_fields_render_as_dashes(draft_preview):
    approved = approved_page()
    approved["identity"].pop("manufacture_month")
    approved["draft_preview"] = draft_preview
    document = {"product_content": {
        "basic_hidden": ["chemistry", "batch_code"],
        "sections": {
            "summary": {"fields": {
                "heading": {"value": "", "visible": True},
                "page_title": {"value": "", "visible": True},
                "regulation": {"value": "Internal regulation", "visible": False},
                "subtitle": {"value": "  ", "visible": True},
            }},
            "manufacturer": {"fields": {
                "email": {"value": "  ", "visible": True},
                "website": {"value": "https://unpublished.example/", "visible": False},
            }},
            "representative": {"visible": False, "fields": {"website": {"value": "", "visible": True}}},
            "composition": {"groups": {"components": [
                {"id": str(uuid4()), "values": {}, "visible": True},
                {"id": str(uuid4()), "values": {"name": "Internal component"}, "visible": False},
            ]}, "custom": [
                {"id": str(uuid4()), "label": "Container code", "value": " ", "kind": "text", "visible": True},
                {"id": str(uuid4()), "label": "Internal container", "value": "", "kind": "text", "visible": False},
            ]},
            "reports": {"groups": {"links": [
                {"id": str(uuid4()), "values": {"name": "Report in preparation"}, "visible": True},
            ]}},
        },
        "removed_sections": ["declaration"],
    }}
    approved["page_content"] = project_for_page(document, approved["basic_info"], approved["identity"], "en",
                                                draft_preview=draft_preview)
    html = render_page(approved, {}, model_preview=draft_preview).decode()
    assert "<h1>—</h1>" in html and "<title>Battery Information · PB100</title>" in html
    assert '<p class="hero-description">—</p>' in html
    assert '<dt>Manufactured</dt><dd>—</dd>' in html
    for label in ("Country of origin", "Email", "Container code", "HTTPS address"):
        assert f'<dt>{label}</dt><dd class="field-value">—</dd>' in html
    assert 'data-kpi="rated_capacity"><dt>Rated capacity</dt><dd>—</dd>' in html
    assert '<tr><td>—</td><td>—</td><td>—</td></tr>' in html
    assert all(item not in html for item in (
        "Internal regulation", "Battery chemistry", "Batch number", "Internal component", "Internal container",
        "unpublished.example", 'id="representative"', 'id="declaration"',
    ))


def test_empty_visible_compliance_section_is_not_rendered():
    approved = approved_page()
    document = {"product_content": {"sections": {
        "declaration": {"title": "Declaration", "visible": True, "fields": {
            "reference": {"value": ""}, "statement": {"value": ""},
        }},
        "reports": {"title": "Reports", "visible": True, "groups": {"links": []}},
    }}}
    approved["page_content"] = project_for_page(
        document, approved["basic_info"], approved["identity"], "en", draft_preview=True,
    )
    html = render_page(approved, {}, model_preview=True).decode()
    assert 'id="documents"' not in html
    assert "HTTPS address" not in html


def test_attachment_name_tracks_visible_reference_and_exact_file_version():
    slot, version, grant = [uuid4() for _ in range(3)]
    item = {"slot_key": str(slot), "file_version_id": str(version), "grant_id": str(grant), "media_type": "application/pdf"}
    content = Path(sha256(b"same PDF bytes").hexdigest())
    name = attachment_name(item, content, RELEASE_LAYOUT)
    assert name.endswith(f"-{content.name}.pdf")
    assert name != attachment_name({**item, "file_version_id": str(uuid4())}, content, RELEASE_LAYOUT)
    assert name != attachment_name({**item, "grant_id": str(uuid4())}, content, RELEASE_LAYOUT)
    assert name != attachment_name({**item, "slot_key": str(uuid4())}, content, RELEASE_LAYOUT)
    assert attachment_name(item, content, 2) == f"{slot.hex}-{content.name}.pdf"


def test_qr_layout_uses_same_presentation_in_preview_and_static_release(tmp_path):
    approved = approved_page()
    token = uuid4().hex
    route = ModelQrReleaseRoute("support.charmast.com", f"/battery-info/utopia/m-{uuid4().hex}", token)
    approved["qr_token"] = token
    approved["page_content"] = project_for_page({"product_content": {
        "order": ["manufacturer", "basic", "specifications"],
        "removed_sections": ["representative"],
    }}, approved["basic_info"], approved["identity"], "en")
    baseline = render_page(approved, {})
    approved["layout"] = {"variant": "brand_default"}
    assert render_page(approved, {}) == baseline

    approved["layout"] = {
        "variant": "single_column", "h1": "New <H1>", "title": "Other <title>",
        "home_url": "https://example.test/support",
        "colors": {"heading": "#123ABC", "table_background": "#FFEEDD", "section_heading": "invalid color"},
        "field_order": {"basic": ["battery_category", "product_name"]},
    }
    release, _ = prepare_release(tmp_path, route, uuid4(), approved, {}, None)
    preview = render_page(approved, {}, model_preview=True).decode()
    html = (release / "index.html").read_text(encoding="utf-8")
    for page in (preview, html):
        assert 'data-page-layout="single_column"' in page
        assert "--page-heading:#123ABC" in page and "--page-table-background:#FFEEDD" in page
        assert "invalid color" not in page
        assert "<h1>New &lt;H1&gt;</h1>" in page and "<title>Battery Information · PB100</title>" in page
        assert 'href="https://example.test/support"' in page
        assert page.index('id="manufacturer"') < page.index('id="basic"')
        assert 'id="representative"' not in page
        basic = page.split('id="basic"', 1)[1].split("</section>", 1)[0]
        assert basic.index("<dt>Battery category</dt>") < basic.index("<dt>Battery name</dt>")
    assert 'id="languages"' in html
    assert (release / "en.html").read_bytes() == (release / "index.html").read_bytes()
    approved["layout"]["home_visible"] = False
    hidden_home = render_page(approved, {"logo": "/logo.png"}).decode()
    assert 'href="https://example.test/support"' not in hidden_home
    assert '<a href="https://charmast.com/"><img src="/logo.png"' in hidden_home


@pytest.mark.parametrize("preview", [False, True])
def test_qr_renders_ordered_structured_fields_symbol_rows_and_collapsed_reports(preview):
    approved = approved_page()
    list_field, table_field, image_field = map(str, (uuid4(), uuid4(), uuid4()))
    first_row, second_row, hidden_row = map(str, (uuid4(), uuid4(), uuid4()))
    visible_symbol, hidden_symbol, custom_image = map(str, (uuid4(), uuid4(), uuid4()))
    column = str(uuid4())
    document = {"product_content": {"sections": {
        "summary": {"fields": {
            "heading": {"value": "External heading"}, "subtitle": {"value": "Visible subtitle"},
        }},
        "specifications": {"custom": [
            {"id": list_field, "label": "Charging modes", "kind": "list", "value": {"items": [
                {"id": first_row, "value": "Mode <first>"},
                {"id": second_row, "value": "Mode second"},
                {"id": hidden_row, "value": "Private mode"},
            ]}},
            {"id": table_field, "label": "Storage conditions", "kind": "table", "value": {
                "columns": [{"id": column, "label": "Temperature"}],
                "rows": [{"id": str(uuid4()), "values": {column: "20 °C"}}],
            }},
            {"id": image_field, "label": "Custom battery photo", "kind": "image", "value": {"slot_key": custom_image}},
        ]},
        "waste": {"groups": {"symbols": [
            {"id": str(uuid4()), "values": {"symbol": "CE", "name": "CE label"}, "image_slot_key": visible_symbol},
            {"id": str(uuid4()), "values": {"symbol": "Secret label"}, "image_slot_key": hidden_symbol, "visible": False},
        ]}},
        "reports": {"groups": {"links": [
            {"id": str(uuid4()), "values": {
                "category": "UL 2054", "name": "External report", "url": "https://example.test/report",
                "version": "V3",
            }},
        ]}},
    }}}
    approved["layout"] = {
        "field_order": {"summary": ["subtitle", "heading", "batch_code", "model"],
                        "specifications": ["rated_voltage", list_field, "rated_capacity", table_field, image_field]},
        "row_order": {f"specifications.{list_field}": [second_row, first_row]},
        "hidden_rows": {f"specifications.{list_field}": [hidden_row]},
    }
    attachments = [
        {"slot_key": slot, "display_name": name, "description": "", "media_type": "image/png", "role": "symbol"}
        for slot, name in [(visible_symbol, "CE image"), (hidden_symbol, "Private image"), (custom_image, "Battery image")]
    ]
    attachments.append({
        "slot_key": "report", "display_name": "Library report", "description": "Report details",
        "media_type": "application/pdf", "role": "report", "category_name": "UL 2054", "category_id": str(uuid4()),
        "version_label": "V2",
    })
    approved["attachments"] = visible_files(document, attachments, approved["layout"])
    approved["page_content"] = project_for_page(
        document, approved["basic_info"], approved["identity"], "en", draft_preview=preview, layout=approved["layout"],
    )
    assets = {
        visible_symbol: "/ce.png", hidden_symbol: "/private.png", custom_image: "/battery.png", "report": "/report.pdf",
    }
    html = render_page(approved, assets, model_preview=preview).decode()
    summary = html.split('<div class="hero-main">', 1)[1].split('</div></div></div>', 1)[0]
    assert summary.index("Visible subtitle") < summary.index("<h1>External heading")
    assert summary.index("Batch number") < summary.index("Brand model")
    specs = html.split('id="specifications"', 1)[1].split("</section>", 1)[0]
    assert specs.index("Rated voltage") < specs.index("Charging modes") < specs.index("Rated capacity")
    assert specs.index("Mode second") < specs.index("Mode &lt;first&gt;")
    assert '<th scope="col">Temperature</th>' in specs and "<td>20 °C</td>" in specs
    assert specs.count('src="/battery.png"') == 1
    assert '<td><img class="symbol-image" src="/ce.png" alt="CE label"' in html
    assert html.count('src="/ce.png"') == 1
    assert all(value not in html for value in ("Private mode", "Secret label", "/private.png"))
    reports = html.split('id="documents"', 1)[1].split("</section>", 1)[0]
    assert reports.count('<details class="report-group"><summary>UL 2054</summary>') == 1
    assert "Library report" in reports and "External report" in reports and "Report details" in reports
    assert 'download="Library report.pdf"' in reports
    assert "PDF · V2" in reports and "HTTPS · V3" in reports


@pytest.mark.parametrize("segments", [
    ("k9x2m4q7d5tw", "a8c3f6h2w9kp"),
    ("m-" + "a" * 32, "b-" + "b" * 32),
])
def test_build_generates_explicit_language_html_and_preserves_prepared_legacy_release(tmp_path, segments):
    route = ReleaseRoute("support.charmast.com", "/battery-info/" + "/".join(segments))
    assert route.parts() == segments
    assert route.active(tmp_path) == tmp_path.joinpath("hosts", route.host, "battery-info", *segments)
    confirmation = uuid4()
    release, digest = prepare_release(tmp_path, route, confirmation, approved_page("zh-CN"), {}, None)
    assert release.parent == tmp_path.joinpath("releases", route.host, *segments)
    assert (release / "index.html").read_bytes() == (release / "zh-CN.html").read_bytes()
    assert not (release / "en.html").exists()
    assert sha256((release / "manifest.json").read_bytes()).hexdigest() == digest
    old_layout = loads((release / "manifest.json").read_bytes())
    old_layout["layout_version"] = 2
    version_two = encoded_json(old_layout)
    (release / "manifest.json").write_bytes(version_two)
    assert prepare_release(tmp_path, route, confirmation, approved_page("zh-CN"), {}, None) == (
        release, sha256(version_two).hexdigest(),
    )

    for legacy_version in (3, 4, 5, 6, 7):
        old_layout["layout_version"] = legacy_version
        previous_html = f"<!doctype html><html lang='zh-CN'>Prepared layout {legacy_version}</html>".encode()
        for name in old_layout["pages"]:
            (release / name).write_bytes(previous_html)
            old_layout["pages"][name] = sha256(previous_html).hexdigest()
        legacy_manifest = encoded_json(old_layout)
        (release / "manifest.json").write_bytes(legacy_manifest)
        assert prepare_release(tmp_path, route, confirmation, approved_page("zh-CN"), {}, None) == (
            release, sha256(legacy_manifest).hexdigest(),
        )
        assert (release / "zh-CN.html").read_bytes() == previous_html
    (release / "zh-CN.html").write_bytes(b"corrupt")
    with pytest.raises(PublicationError, match="PUBLICATION_RELEASE_MISMATCH"):
        prepare_release(tmp_path, route, confirmation, approved_page("zh-CN"), {}, None)

    previous_id = uuid4()
    previous_release = route.releases(tmp_path) / previous_id.hex
    previous_release.mkdir()
    old_html = b"<!doctype html><html lang='en'>Previously prepared page</html>"
    (previous_release / "index.html").write_bytes(old_html)
    stored = encoded_json({
        "confirmation_id": str(previous_id), "host": route.host, "path": route.path,
        "pages": {"index.html": sha256(old_html).hexdigest()}, "files": {}, "logo_sha256": None,
    })
    (previous_release / "manifest.json").write_bytes(stored)
    assert prepare_release(tmp_path, route, previous_id, approved_page(), {}, None) == (
        previous_release, sha256(stored).hexdigest(),
    )
    assert (previous_release / "index.html").read_bytes() == old_html
    (previous_release / "index.html").write_bytes(b"corrupt")
    with pytest.raises(PublicationError, match="PUBLICATION_RELEASE_MISMATCH"):
        prepare_release(tmp_path, route, previous_id, approved_page(), {}, None)


def test_model_qr_publishes_verifies_and_restores_all_language_files(tmp_path, monkeypatch):
    route = ModelQrReleaseRoute("support.charmast.com", f"/battery-info/utopia/m-{uuid4().hex}", uuid4().hex)
    languages = sorted(PUBLICATION_LOCALES)
    approved = {
        **approved_page("zh-CN"), "qr_token": route.token, "required_languages": languages,
        "translations": {locale: {"layout": {"h1": f"{locale} sample"}} for locale in languages},
    }
    approved["translations"]["fr"]["ui_labels"] = {
        "brand_website": '<Accueil "test">', "field_labels": {"rated_voltage": "Tension nominale"},
    }
    old_id = uuid4()
    with monkeypatch.context() as previous:
        previous.setattr(publication_store, "RELEASE_LAYOUT", 9)
        old_release = prepare_release(tmp_path, route, old_id, approved, {}, None)
    assert " · charmast</title>" in (old_release[0] / "index.html").read_text(encoding="utf-8")
    assert prepare_release(tmp_path, route, old_id, approved, {}, None) == old_release

    release_id = uuid4()
    release, manifest_hash = prepare_release(tmp_path, route, release_id, approved, {}, None)
    assert (release / "index.html").read_bytes() == (release / "en.html").read_bytes()
    assert (release / "index.html").read_text(encoding="utf-8").startswith('<!doctype html>\n<html lang="en" data-available-languages=')
    for locale in languages:
        page = (release / f"{locale}.html").read_text(encoding="utf-8")
        assert f'<html lang="{locale}"' in page
        assert f"<h1>{locale} sample</h1>" in page
        assert "<title>Battery Information · PB100</title>" in page
        assert f'?qr={route.token}&amp;lang=es' in page
    french = (release / "fr.html").read_text(encoding="utf-8")
    assert "&lt;Accueil &quot;test&quot;&gt;" in french and "Tension nominale" in french
    assert "<Accueil" not in french

    requests = []
    monkeypatch.setattr(publication_verification, "verify_response", lambda route, path, *args, **kwargs: requests.append(path))
    verified = publication_verification.verify_release(route, release, approved, manifest_hash)
    assert verified["languages"] == languages
    assert requests == [route.page_path(), *(route.page_path(locale) for locale in languages)]
    restored, restored_hash = prepare_restored_release(tmp_path, route, uuid4(), release_id, manifest_hash, approved, {})
    assert restored_hash != manifest_hash
    for name in ["index.html", *(f"{locale}.html" for locale in languages)]:
        assert (restored / name).read_bytes() == (release / name).read_bytes()

    broken = loads((release / "manifest.json").read_bytes())
    del broken["pages"]["fr.html"]
    data = encoded_json(broken)
    (release / "manifest.json").write_bytes(data)
    with pytest.raises(PublicationError, match="PUBLICATION_RELEASE_MISMATCH"):
        publication_verification.verify_release(route, release, approved, sha256(data).hexdigest())
