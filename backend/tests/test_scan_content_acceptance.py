from copy import deepcopy
from functools import partial
from hashlib import sha256
from html import escape
from os import environ, name
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
import pytest

from app.config import PUBLICATION_LOCALES
from app.modules.catalog import model_qr_publication, publication_verification
from app.modules.catalog.model_import_parser import parse_model_workbook
from app.modules.catalog.product_content import LAYOUT, NUMBERED_SECTIONS
from app.modules.catalog.publication_store import ModelQrReleaseRoute, current_release
from app.worker import run_one
from scan_translation_fixtures import fill_qr_test_translations
from test_batch_attachments import attachment, upload_file
from test_batch_links import brand_row, verify_existing_domain
from test_brand_configuration import BRANDS
from test_catalog_entries import create
from test_catalog_operation_permissions import catalog_users, grant
from test_file_library import config, pdf_bytes, png_bytes
from test_product_content import response_data
from test_staff_authentication import database_dsn, run


def row(**values):
    return {"id": str(uuid4()), "values": values}


def field(label, kind, value):
    return {"id": str(uuid4()), "label": label, "kind": kind, "value": value}


def content_fixture(files):
    sections = {}
    for section in LAYOUT:
        fields = {
            item["key"]: {"value": f'Sample {section["key"]} {item["key"]}'}
            for item in section["fields"]
        }
        groups = {
            group["key"]: [row(**{item["key"]: f'Sample {group["key"]} {item["key"]}' for item in group["fields"]})]
            for group in section["groups"]
        }
        sections[section["key"]] = {"fields": fields, "groups": groups}

    for key in ("manufacturer", "representative"):
        sections[key]["fields"].update(
            website={"value": f"https://{key}.example.test/"},
            email={"value": f"{key}@example.test"},
            phone={"value": "+12 3456"},
            postal_code={"value": ""},
        )
    sections["basic"]["fields"]["manufacture_date"] = {"value": "2026-08"}
    sections["declaration"]["fields"]["date"] = {"value": "2026-08-15"}
    sections["reports"]["groups"]["links"][0]["values"]["url"] = "https://reports.example.test/report.pdf"
    sections["waste"]["groups"]["symbols"][0]["image_slot_key"] = files["symbol"]["slot_key"]
    sections["composition"]["groups"]["components"].append(row(name="Second component", proportion="0.20%"))
    list_rows = [{"id": str(uuid4()), "value": text} for text in ("First entry", "Second entry")]
    column = str(uuid4())
    table_rows = [{"id": str(uuid4()), "values": {column: text}} for text in ("First record", "Second record")]
    extras = [
        field("Nominal reading", "measurement", {"number": "0.00", "unit": "kg"}),
        field("Maintenance month", "month", "2026-11"),
        field("Inspection date", "date", "2026-09-10"),
        field("Long instructions", "textarea", "Long narrative " * 105 + "end of instructions."),
        field("Test list", "list", {"items": list_rows}),
        field("Test table", "table", {"columns": [{"id": column, "label": "Reading"}], "rows": table_rows}),
        field("Guide link", "https", "https://manual.example.test/read"),
        field("Illustration", "image", {"slot_key": files["inline"]["slot_key"]}),
    ]
    extra_section = {"id": str(uuid4()), "title": "Supplementary information", "fields": extras}
    custom = field("Product remark", "text", "Visible custom remark")
    sections["basic"]["custom"] = [custom]
    basic = {
        "product_name": "Sample portable battery", "battery_category": "Portable",
        "chemistry": "LiFePO₄", "manufacture_location": "Sample location",
        "country_of_origin": "Sample country",
    }
    measurements = {
        "rated_voltage": {"number": "3.70", "unit": "V"},
        "rated_capacity": {"number": "8.00", "unit": "Ah"},
        "nominal_energy": {"number": "29.60", "unit": "Wh"},
        "approximate_weight": {"number": "120.00", "unit": "g"},
    }
    layout = {
        "field_order": {"basic": [custom["id"], "product_name"]},
        "row_order": {
            "composition.components": [entry["id"] for entry in reversed(sections["composition"]["groups"]["components"])],
            f'{extra_section["id"]}.{extras[4]["id"]}': [list_rows[1]["id"]],
            f'{extra_section["id"]}.{extras[5]["id"]}': [table_rows[1]["id"]],
        },
        "required_fields": {"manufacturer": ["postal_code"]},
    }
    return {
        "locale": "en", "basic_info": basic, "layout": layout, "attachments": list(files.values()),
        "content": {"sections": sections, "basic_measurements": measurements, "custom_sections": [extra_section]},
    }


@pytest.fixture
def publication_files(tmp_path, monkeypatch):
    root = tmp_path / "published"
    root.mkdir()
    verified = []
    original = publication_verification.verify_response
    tls_port = environ.get("PBDMPS_TEST_PUBLIC_HTTPS_PORT")
    if tls_port:
        root = Path(environ["PBDMPS_TEST_PUBLIC_ROOT"])

    def verify(route, path, resource, media_type, size, digest, *, probe_token=None, **options):
        if tls_port:
            original(route, path, resource, media_type, size, digest, probe_token=probe_token, **options)
        else:
            published = route.active(root / "verification" / probe_token).resolve(strict=True) if probe_token else current_release(root, route)
            assert published is not None
            address = urlsplit(path)
            if resource["kind"] in {"attachment", "logo"}:
                file = published / "files" / address.path.rsplit("/", 1)[1]
            else:
                filename = f'{resource["language"]}.html' if resource["kind"] == "language" else "index.html"
                file = published / filename
            data = file.read_bytes()
            assert len(data) == size and sha256(data).hexdigest() == digest
        verified.append((route.token, bool(probe_token), resource["kind"]))

    monkeypatch.setattr(publication_verification, "verify_response", verify)
    return root, verified, int(tls_port or 443), Path(environ["PBDMPS_TEST_PUBLIC_CA"]) if tls_port else None


async def save(client, path, payload, etag=None):
    if etag is None:
        etag = (await client.get(f"{path}/content")).headers["ETag"]
    response = await client.put(f"{path}/content", json=payload, headers={"If-Match": etag})
    await response_data(response)
    return response.headers["ETag"]


async def submit_and_publish(admin, editor, path, etag, database_dsn, tmp_path, published):
    root, verified, port, ca = published
    expected = {"If-Match": etag}
    await fill_qr_test_translations(editor, database_dsn, path)
    await response_data(await editor.post(f"{path}/reviews", headers=expected), 201)
    comparison = await response_data(await admin.get(f"{path}/reviews/comparison"))
    await response_data(await admin.post(f"{path}/reviews/decision", headers=expected, json={"decision": "approve"}))
    with psycopg.connect(database_dsn, autocommit=True) as connection:
        assert run_one(connection, {model_qr_publication.MODEL_QR_PUBLISH: partial(
            model_qr_publication.publish_model_qr, file_root=tmp_path, publication_root=root,
            verify_port=port, verify_ca_file=ca,
        )})
        state, error = connection.execute("""
            SELECT b.state, b.last_error
            FROM public.model_qr_codes q JOIN public.background_jobs b ON q.job_id = b.id
            WHERE q.id = %s
        """, (path.rsplit("/", 1)[1],)).fetchone()
        assert state == "succeeded", error
    return comparison["proposed_html"]


async def create_qr(client, models, model):
    collection = f'{models}/{model["id"]}/qr-codes'
    record = await response_data(await client.post(collection, headers={"Idempotency-Key": uuid4().hex}, json={}), 201)
    address = urlsplit(record["url"])
    return f'{collection}/{record["id"]}', ModelQrReleaseRoute(address.netloc, address.path, record["token"])


def assert_fixture_page(html, *, hidden):
    anchors = {"documents" if section in {"reports", "declaration"} else section for section in NUMBERED_SECTIONS}
    assert html.count('id="documents"') == 1
    assert all(f'id="{anchor}"' in html for anchor in anchors)
    assert "<h1>Sample summary heading</h1>" in html
    for section in ("basic", "specifications"):
        body = html.split(f'id="{section}"', 1)[1].split("</section>", 1)[0]
        assert all(value in body for value in ("3.70 V", "8.00 Ah", "29.60 Wh", "120.00 g"))
    assert html.index("Visible custom remark", html.index('id="basic"')) < html.index(
        "Sample portable battery", html.index('id="basic"'),
    )
    assert html.index("Second component") < html.index("Sample components name")
    for earlier, later in (("Second entry", "First entry"), ("Second record", "First record")):
        assert html.index(earlier) < html.index(later)
    assert all(marker in html for marker in (
        "Supplementary information", "LiFePO₄", "2026-08", "2026-08-15", "2026-09-10", "2026-11", "0.00 kg",
        "end of instructions.", "https://manual.example.test/read", 'class="inline-field-image"', 'class="symbol-image"',
        '<details class="report-group">', "Test declaration PDF", "Test product PNG",
        "https://reports.example.test/report.pdf", 'mailto:manufacturer@example.test', 'tel:+123456',
        "<dt>Postal code</dt><dd class=\"field-value\">—</dd>",
    ))
    for marker in ("Sample manufacturer address", "Sample warnings text", "Test report PDF"):
        assert (marker in html) != hidden


@pytest.mark.skipif(name != "posix", reason="发布工作进程使用 Linux 发布卷")
def test_complete_scan_form_preserves_visibility_and_reviewed_content(database_dsn, tmp_path, publication_files):
    async def check():
        async with catalog_users(database_dsn, config(tmp_path, publication_review_required=True)) as (admin, editor, user):
            await grant(admin, user, "model.qr.create", "model.qr.edit", "model.qr.submit", "file.upload")
            brand = (await brand_row(admin, "charmast"))["id"]
            verify_existing_domain(database_dsn, brand)
            models = f"{BRANDS}/{brand}/models"
            model = await create(admin, models, brand_model="Acceptance 06")
            path, route = await create_qr(editor, models, model)
            second, second_route = await create_qr(editor, models, model)
            files = {}
            originals = {}
            for key, role, label, data in (
                ("product", "product_image", "Test product PNG", png_bytes("navy")),
                ("symbol", "symbol", "Test symbol PNG", png_bytes("gold")),
                ("inline", "product_image", "Test inline PNG", png_bytes("red")),
                ("declaration", "declaration", "Test declaration PDF", pdf_bytes()),
                ("report", "report", "Test report PDF", pdf_bytes().replace(b"%PDF-1.4", b"%PDF-1.5", 1)),
            ):
                extension, mime = ("png", "image/png") if label.endswith("PNG") else ("pdf", "application/pdf")
                record = await upload_file(editor, database_dsn, tmp_path, brand, f"{key}.{extension}", mime, data)
                files[key] = {**attachment(record, label), "role": role}
                originals[key] = data

            original = content_fixture(files)
            etag = await save(editor, path, original)
            rejected = await editor.post(f"{path}/reviews", headers={"If-Match": etag})
            assert rejected.status_code == 422 and rejected.json()["code"] == "SCAN_REQUIRED_FIELDS"
            assert rejected.json()["details"]["fields"] == [
                {"section": "manufacturer", "key": "postal_code", "label": "Postal code", "section_label": "Manufacturer"},
            ]
            original["layout"].pop("required_fields")
            hidden = deepcopy(original)
            warning = hidden["content"]["sections"]["safety"]["groups"]["warnings"][0]["id"]
            hidden["layout"].update(
                hidden_fields={"manufacturer": ["address"]}, hidden_rows={"safety.warnings": [warning]},
                hidden_attachments=[files["report"]["slot_key"]],
            )
            etag = await save(editor, path, hidden, etag)
            content = await response_data(await editor.get(f"{path}/content"))
            assert content["content"]["sections"]["manufacturer"]["fields"]["address"]["value"] == "Sample manufacturer address"
            assert content["content"]["sections"]["safety"]["groups"]["warnings"][0]["values"]["text"] == "Sample warnings text"
            assert any(item["slot_key"] == files["report"]["slot_key"] for item in content["attachments"])
            live = await response_data(await editor.post(f"{path}/content/preview", json=hidden))
            assert_fixture_page(live["html"], hidden=True)
            assert_fixture_page(await submit_and_publish(admin, editor, path, etag, database_dsn, tmp_path, publication_files), hidden=True)
            root, verification, _, _ = publication_files
            release = current_release(root, route)
            public = (release / "en.html").read_text(encoding="utf-8")
            assert_fixture_page(public, hidden=True)
            assert 'id="languages"' in public
            assert {page.stem for page in release.glob("*.html")} == PUBLICATION_LOCALES | {"index"}
            assert {file.read_bytes() for file in (release / "files").iterdir()} == {
                data for key, data in originals.items() if key != "report"
            }
            for stage in (True, False):
                assert verification.count((route.token, stage, "attachment")) == 4
            assert current_release(root, second_route) is None
            unrelated = await response_data(await editor.get(f"{second}/content"))
            assert not unrelated["basic_info"].get("product_name") and unrelated["attachments"] == []

            etag = await save(editor, path, original)
            assert_fixture_page(await submit_and_publish(admin, editor, path, etag, database_dsn, tmp_path, publication_files), hidden=False)
            latest = current_release(root, route)
            assert latest != release
            assert_fixture_page((latest / "en.html").read_text(encoding="utf-8"), hidden=False)
            assert {file.read_bytes() for file in (latest / "files").iterdir()} == set(originals.values())
            assert current_release(root, second_route) is None

    run(check())


@pytest.mark.skipif(name != "posix", reason="发布工作进程使用 Linux 发布卷")
def test_actual_scan_sample_values_match_approved_html(database_dsn, tmp_path, publication_files):
    path = environ.get("PBDMPS_TEST_SCAN_ACCEPTANCE_XLSX")
    if not path:
        pytest.skip("通过 PBDMPS_TEST_SCAN_ACCEPTANCE_XLSX 指定本机实填表格")
    workbook = Path(path)
    samples = [row for row in parse_model_workbook(workbook.read_bytes(), workbook.name) if not row["errors"]]
    assert samples, "样表需包含已填写品牌的有效型号"
    sample = max(samples, key=lambda item: len(item["content"].get("sections", {})))
    profile = sample["brand_hint"].lower().strip()

    async def check():
        async with catalog_users(database_dsn, config(tmp_path, publication_review_required=True)) as (admin, editor, user):
            await grant(admin, user, "model.qr.create", "model.qr.edit", "model.qr.submit")
            brand = (await brand_row(admin, profile))["id"]
            verify_existing_domain(database_dsn, brand)
            models = f"{BRANDS}/{brand}/models"
            model = await create(admin, models, brand_model=sample["brand_model"], factory_model=sample["factory_model"])
            target, route = await create_qr(editor, models, model)
            payload = {key: sample[key] for key in ("locale", "basic_info", "content")}
            payload["attachments"] = []
            etag = await save(editor, target, payload)
            saved = await response_data(await editor.get(f"{target}/content"))
            assert all(saved["basic_info"].get(key, "") == value for key, value in sample["basic_info"].items())
            live = (await response_data(await editor.get(f"{target}/preview")))["html"]
            review = await submit_and_publish(admin, editor, target, etag, database_dsn, tmp_path, publication_files)
            release = current_release(publication_files[0], route)
            published = (release / f'{sample["locale"]}.html').read_text(encoding="utf-8")
            expected = [sample["brand_model"], *[v for v in sample["basic_info"].values() if v.strip()]]
            populated = {"basic", *sample["content"]["sections"]}
            for section in sample["content"]["sections"].values():
                expected.extend(field["value"] for field in section.get("fields", {}).values()
                                if field.get("visible", True) and field["value"].strip())
            for html in (live, review, published):
                assert all(escape(value.strip()) in html for value in expected), "源表公开字段在页面中不完整"
                assert all(f'id="{key if key not in ("reports", "declaration") else "documents"}"' in html for key in populated)

    run(check())
