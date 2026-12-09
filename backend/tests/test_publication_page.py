from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import uuid4

import pytest

from app.modules.catalog.publication_page import BRAND_HOSTS, project_for_page, render_page
from app.modules.catalog.publication_store import (
    RELEASE_LAYOUT, PublicationError, ReleaseRoute, attachment_name, encoded_json, prepare_release,
)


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
    assert '<h1>Battery pack &lt;12 Wh&gt;</h1>' in html
    assert '<dt>Colour</dt><dd>Yellow</dd>' in html
    assert '<dt>Batch number</dt><dd>0001</dd>' in html
    assert '<nav class="contents"' in html and '<a href="#documents">Documents</a>' in html
    assert 'class="field-row"><dt>Rated voltage</dt>' in html
    assert '<a class="file-view" href="/batch/files/file.pdf"' in html
    assert 'download="Test &quot;A&quot; _ PDF.pdf"' in html
    assert 'PDF · V1' in html
    assert '&lt;strong&gt;Published&lt;/strong&gt;' in html
    assert 'internal-path.pdf' not in html and 'private-file-id' not in html


def test_consumer_language_and_empty_attachment_section():
    approved = approved_page("zh-CN")
    approved["brand_theme"]["official_website_url"] = "http://unapproved.example/"
    html = render_page(approved, {}).decode()
    assert '<html lang="zh-CN">' in html
    assert '当前语言' in html and '简体中文' in html and '2026年12月' in html
    assert '额定电压' in html and '基本信息' in html
    assert 'href="#documents"' not in html and 'id="documents"' not in html
    assert 'unapproved.example' not in html


@pytest.mark.parametrize("model_preview", [False, True])
def test_summary_identity_respects_basic_visibility(model_preview):
    approved = approved_page()
    hidden = ["model", "color", "manufacture_month"]
    document = {"product_content": {"basic_hidden": hidden}}
    approved["page_content"] = project_for_page(document, approved["basic_info"], approved["identity"], "en")

    html = render_page(approved, {}, model_preview=model_preview).decode()
    assert '<dl class="identity"><div><dt>Batch number</dt><dd>0001</dd></div></dl>' in html
    assert all(value not in html for value in ("PB100", "Yellow", "2026-12"))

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
        assert html.count('<section class="panel"') == 13
        assert 'href="#documents"' in html and 'id="documents"' in html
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
    assert "<h1>—</h1>" in html and "<title>— · charmast</title>" in html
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


@pytest.mark.parametrize("segments", [
    ("k9x2m4q7d5tw", "a8c3f6h2w9kp"),
    ("m-" + "a" * 32, "b-" + "b" * 32),
])
def test_build_generates_explicit_language_html_and_preserves_prepared_legacy_release(tmp_path, segments):
    route = ReleaseRoute("service.charmast.com", "/battery-info/" + "/".join(segments))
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

    for legacy_version in (3, 4, 5):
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
