import csv
import json
import re
import ssl
import zlib
from base64 import b64encode
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from time import monotonic
from uuid import uuid4
from zipfile import ZipFile

import pytest
import resvg_py
from openpyxl import load_workbook
from PIL import Image, ImageChops

from app.modules.catalog import model_qr_sampling
from app.modules.catalog.model_qr_export import (
    model_export_pin, model_export_selection_current, model_qr_export_zip_filename, write_model_export_files,
)
from app.modules.catalog.publication_page import LANGUAGE_CSP, LANGUAGE_SCRIPT, render_page
from app.modules.catalog.publication_verification import OnlineVerificationError
from app.modules.catalog.qr_images import encode_qr, qr_export_stem, verify_qr
from app.modules.catalog.qr_tasks import QrExportFailure
from test_publication_page import approved_page


def export_row(*, brand_id=None, model_id=None, published=True):
    model_id = model_id or uuid4()
    token = uuid4().hex
    host = "service.example.co"
    path = f"/battery-info/utopia/m-{model_id.hex}"
    url = f"https://{host}{path}?qr={token}"
    return {
        "id": uuid4(), "qr_name": "同名码", "brand_id": brand_id or uuid4(), "model_id": model_id, "brand": "品牌台账",
        "brand_code": "brand", "model": "型号台账", "host": host, "path": path, "url": url, "token": token,
        "requested_quantity": None, "po_number": None, "sn_code": None,
        "created_at": datetime(2026, 12, 1, 18, 23, 45, tzinfo=timezone.utc),
        "published_at": datetime.now(timezone.utc) if published else None, "publication_id": uuid4() if published else None,
        "published_version": 3 if published else None, "release_version": "3" if published else None,
        "release_url": url, "release_brand_code": "brand", "release_token": token, "route_allowed": True,
        "published_identity": {"brand_name": "公开品牌", "model": "已发布型号"}, "manifest_sha256": None,
    }


@pytest.mark.parametrize(("size", "outer"), [("6.5", 8.5), ("7.5", 9.5), ("9", 11), ("10", 12)])
def test_print_size_excludes_balanced_white_border(tmp_path, size, outer):
    row = export_row(published=False)
    images = encode_qr(row["url"], size)
    items = write_model_export_files(
        tmp_path, [row], {"test_only": True, "formats": list(images), "size": size},
        publication_root=None, verify_port=443, verify_ca_file=None,
    )
    assert items[0]["output_size"] == size
    with ZipFile(tmp_path / "qr-export.zip") as package:
        for kind, data in images.items():
            assert package.read(items[0][f"{kind}_file"]) == data
            assert verify_qr(kind, data, row["url"]) == items[0]["qr_version"]

    svg = images["svg"].decode("ascii")
    assert f'width="{outer}mm" height="{outer}mm"' in svg
    rendered = resvg_py.svg_to_bytes(svg_string=svg, dpi=2540, skip_system_fonts=True)
    for data in (images["png"], rendered):
        with Image.open(BytesIO(data)) as bitmap:
            density = bitmap.info["dpi"][0] / 25.4 if data is images["png"] else 100
            assert bitmap.size == pytest.approx((outer * density,) * 2)
            assert {color for _, color in bitmap.convert("RGBA").getcolors()} == {(0, 0, 0, 255), (255, 255, 255, 255)}
            bounds = ImageChops.invert(bitmap.convert("L")).getbbox()
            assert tuple(edge / density for edge in bounds) == pytest.approx((1, 1, outer - 1, outer - 1))

    pdf = images["pdf"]
    page = re.search(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", pdf)
    assert tuple(float(x) * 25.4 / 72 for x in page.groups()) == pytest.approx((outer, outer))
    drawing = zlib.decompress(pdf.split(b"stream\n", 1)[1])
    blocks = [tuple(float(n) * 25.4 / 72 for n in line.split()[:4])
              for line in drawing.splitlines() if line.endswith(b" re")]
    assert min(x for x, _, _, _ in blocks) == pytest.approx(1)
    assert min(y for _, y, _, _ in blocks) == pytest.approx(1)
    assert max(x + w for x, _, w, _ in blocks) == pytest.approx(outer - 1)
    assert max(y + h for _, y, _, h in blocks) == pytest.approx(outer - 1)


def prepare_sample(monkeypatch, folder, row):
    release = folder / row["publication_id"].hex
    release.mkdir()
    html = "<html>公开品牌 已发布型号</html>".encode()
    digest = sha256(html).hexdigest()
    manifest = json.dumps({
        "confirmation_id": str(row["publication_id"]), "host": row["host"], "path": row["path"],
        "pages": {"index.html": digest},
    }).encode()
    row["manifest_sha256"] = sha256(manifest).hexdigest()
    (release / "manifest.json").write_bytes(manifest)
    (release / "index.html").write_bytes(html)
    monkeypatch.setattr(model_qr_sampling, "current_release", lambda root, route: release)
    return release, len(html), digest


@pytest.mark.parametrize("locales", [["en"], ["en", "fr"]])
def test_export_verifies_served_language_menu_and_keeps_release_evidence(monkeypatch, tmp_path, locales):
    row = export_row()
    release, _, _ = prepare_sample(monkeypatch, tmp_path, row)
    page = {**approved_page(), "qr_token": row["token"], "required_languages": ["en", "de", "fr"]}
    original = render_page(page, {})
    legacy_script = LANGUAGE_SCRIPT.replace("filter?.addEventListener", "filter.addEventListener").encode()
    original = original.replace(LANGUAGE_SCRIPT.encode(), legacy_script)
    original = original.replace(LANGUAGE_CSP.encode(), b64encode(sha256(legacy_script).digest()))
    original = original.replace(b'<div class="wrap footer-inner">', b'<div class="wrap footer-inner"><span>charmast</span>')
    (release / "index.html").write_bytes(original)
    manifest = json.loads((release / "manifest.json").read_bytes())
    manifest["pages"] = {name: sha256(original).hexdigest() for name in ["index.html", *(f"{s}.html" for s in locales)]}
    metadata = json.dumps(manifest).encode()
    row["manifest_sha256"] = sha256(metadata).hexdigest()
    (release / "manifest.json").write_bytes(metadata)
    menu = release / "language-menu" / "index.html"
    menu.parent.mkdir()
    served = render_page({**page, "required_languages": locales}, {}).replace(b"</style>", b".language{gap:6px}</style>")
    menu.write_bytes(served)

    def verify(route, path, resource, media_type, size, digest, **kwargs):
        if (size, digest) != (len(served), sha256(served).hexdigest()):
            raise OnlineVerificationError("PUBLICATION_ONLINE_CONTENT_MISMATCH", resource, 200)

    monkeypatch.setattr(model_qr_sampling, "verify_response", verify)

    def sample():
        return model_qr_sampling.model_qr_sample_result(
            row, publication_root=tmp_path, port=443, tls=ssl.create_default_context(), deadline=monotonic() + 5,
        )

    evidence = sample()
    assert evidence["sample_status"] == "passed", evidence
    assert evidence["page_sha256"] == sha256(served).hexdigest()
    assert (release / "manifest.json").read_bytes() == metadata
    (release / "index.html").write_bytes(original.replace(b"PB100", b"PB200"))
    assert sample()["online_error"] == "PUBLICATION_RELEASE_MISMATCH"
    (release / "index.html").write_bytes(original)
    for before, after in [(b"PB100", b"PB200"), (b"<script>", b"<script>unexpected();"),
                          (b"<style>", b'<style onload="unexpected()">')]:
        menu.write_bytes(served.replace(before, after))
        assert sample()["online_error"] == "PUBLICATION_RELEASE_MISMATCH"
    menu.write_bytes(served)
    served = served.replace(b"PB100", b"PB200")
    assert sample()["online_error"] == "PUBLICATION_ONLINE_CONTENT_MISMATCH"


def test_batch_sampling_covers_brands_and_prefers_different_models():
    first_brand, other_brand, model = uuid4(), uuid4(), uuid4()
    same = [export_row(brand_id=first_brand, model_id=model) for _ in range(10)]
    other_model = export_row(brand_id=first_brand)
    second_brand = [export_row(brand_id=other_brand, model_id=model) for _ in range(3)]
    pending = export_row(published=False)
    rows = [*same, other_model, *second_brand, pending]
    assert model_qr_sampling.model_qr_sample_ids(rows) == {
        same[0]["id"], other_model["id"], second_brand[0]["id"], second_brand[1]["id"],
    }
    assert model_qr_sampling.model_qr_sample_ids([same[0], pending]) == {same[0]["id"]}


def test_export_pins_keep_legacy_packages_and_bind_new_publication_version():
    row = export_row()
    pin = model_export_pin(row)
    old_pin = {key: pin[key] for key in ("qr_id", "brand_id", "url")}
    assert model_export_selection_current([row], [pin])
    assert model_export_selection_current([row], [old_pin])
    assert not model_export_selection_current([row], [{**old_pin, "token": row["token"]}])
    row["publication_id"] = uuid4()
    assert not model_export_selection_current([row], [pin])
    assert model_export_selection_current([row], [old_pin])
    assert not model_export_selection_current([], [old_pin])
    draft = export_row(published=False)
    draft_pin = model_export_pin(draft)
    draft["route_allowed"] = False
    assert model_export_selection_current([draft], [draft_pin])


def test_qr_export_stem_uses_business_fields_and_keeps_empty_po_suffix():
    assert qr_export_stem("charmast", "A0001", "qr1", "123456") == "charmast-A0001-qr1-123456"
    assert qr_export_stem("品牌/台账", "型号:一", "二维码 1", None) == "品牌_台账-型号_一-二维码 1-"
    assert model_qr_export_zip_filename("2026-12-25T06:30:15+00:00", 2) == "二维码批量导出-20261225-143015-数量2.zip"


@pytest.mark.parametrize("formats", [
    ["png"], ["svg"], ["pdf"], ["xlsx"], ["png", "svg"], ["png", "xlsx"], ["svg", "xlsx"], ["png", "svg", "pdf", "xlsx"],
])
def test_model_export_packages_only_selected_formats(tmp_path, formats):
    rows = [export_row(published=False), export_row(published=False)]
    rows[0].update(requested_quantity=1500, po_number="0001234567890123456789", sn_code="=1+2")
    items = write_model_export_files(
        tmp_path, rows, {"test_only": True, "purpose": "preprint", "formats": formats},
        publication_root=None, verify_port=443, verify_ca_file=None,
    )
    assert json.loads((tmp_path / "verification.json").read_text(encoding="utf-8")) == items
    with (tmp_path / "manifest.csv").open(encoding="utf-8-sig", newline="") as manifest:
        csv_rows = list(csv.DictReader(manifest))
    assert (tmp_path / "manifest.xlsx").exists() == ("xlsx" in formats)
    paths = [
            {kind: f"{kind}/{qr_export_stem(row['brand'], row['model'], row['qr_name'], row['po_number'])}.{kind}"
             for kind in ("png", "svg", "pdf") if kind in formats}
        for row in rows
    ]
    expected = [path for files in paths for path in files.values()]
    if "xlsx" in formats:
        expected.append("二维码总览表格.xlsx")
    with ZipFile(tmp_path / "qr-export.zip") as package:
        assert sorted(package.namelist()) == sorted(expected)
        for row, item, files, line in zip(rows, items, paths, csv_rows, strict=True):
            assert item["qr_id"] == str(row["id"]) and item["url"] == row["url"]
            assert all(item[f"{kind}_status"] == "passed" for kind in ("png", "svg", "pdf"))
            assert tuple(item[f"{kind}_file"] for kind in ("png", "svg", "pdf")) == tuple(files.get(kind) for kind in ("png", "svg", "pdf"))
            assert line["完整 URL"] == row["url"]
            assert (line["PNG 文件"], line["SVG 文件"], line["PDF 文件"]) == tuple(files.get(kind, "") for kind in ("png", "svg", "pdf"))
            for kind, path in files.items():
                data = package.read(path)
                assert sha256(data).hexdigest() == item[f"{kind}_sha256"]
                assert verify_qr(kind, data, row["url"]) == item["qr_version"]
        if "xlsx" not in formats:
            return
        workbook_data = package.read("二维码总览表格.xlsx")
    assert workbook_data == (tmp_path / "manifest.xlsx").read_bytes()
    workbook = load_workbook(BytesIO(workbook_data))
    sheet = workbook.active
    assert [cell.value for cell in sheet[1]] == [
        "品牌", "品牌型号", "二维码", "完整 URL", "申请数量", "PO 号", "S/N 码", "二维码创建时间", "PNG 文件", "SVG 文件", "PDF 文件",
    ]
    assert sheet.auto_filter.ref == "A1:K3"
    assert sheet["F2"].data_type == sheet["G2"].data_type == "s"
    assert sheet.max_row == 3 and len(sheet._images) == 2
    images = {(image.anchor._from.row, image.anchor._from.col): image for image in sheet._images}
    for number, (row, item, files) in enumerate(zip(rows, items, paths, strict=True), 2):
        assert [cell.value for cell in sheet[number]] == [
            row["brand"], row["model"], None, row["url"], row["requested_quantity"], row["po_number"],
            row["sn_code"], datetime(2026, 12, 2, 2, 23, 45), files.get("png"), files.get("svg"), files.get("pdf"),
        ]
        assert sheet.cell(number, 4).hyperlink.target == row["url"]
        assert sheet.cell(number, 8).number_format == "yyyy-mm-dd hh:mm"
        assert verify_qr("png", images[number - 1, 2]._data(), row["url"]) == item["qr_version"]
    workbook.close()


@pytest.mark.parametrize("outcome", ["passed", "failed"])
def test_model_export_evidence_tracks_identity_and_blocks_bad_https(
    monkeypatch, tmp_path, outcome,
):
    published, pending = export_row(), export_row(published=False)
    pending["qr_name"] = "待发布码"
    _, expected_size, expected_hash = prepare_sample(monkeypatch, tmp_path, published)
    calls = []

    def verify(route, path, resource, media_type, size, digest, *, port, tls, deadline):
        assert (route.host, path, port) == (published["host"], published["url"].removeprefix(f'https://{route.host}'), 9443)
        assert (media_type, size, digest) == ("text/html", expected_size, expected_hash)
        assert resource["qr_id"] == str(published["id"])
        assert resource["publication_id"] == str(published["publication_id"])
        assert isinstance(tls, ssl.SSLContext) and deadline > monotonic()
        calls.append(path)
        if outcome == "failed":
            raise OnlineVerificationError("PUBLICATION_ONLINE_HTTP_STATUS", resource, 302)

    monkeypatch.setattr(model_qr_sampling, "verify_response", verify)
    delivery = tmp_path / "delivery"
    delivery.mkdir()
    options = {"publication_root": tmp_path, "verify_port": 9443, "verify_ca_file": None}
    payload = {"test_only": True, "purpose": "preprint"}
    if outcome == "failed":
        with pytest.raises(QrExportFailure) as failure:
            write_model_export_files(delivery, [published, pending], payload, **options)
        assert failure.value.code == "PUBLICATION_ONLINE_HTTP_STATUS"
        items = failure.value.items
        assert items[0]["sample_http_status"] == 302
        assert not (delivery / "manifest.csv").exists()
    else:
        items = write_model_export_files(delivery, [published, pending], payload, **options)
        assert json.loads((delivery / "verification.json").read_text(encoding="utf-8")) == items
        with ZipFile(delivery / "qr-export.zip") as package:
            assert set(package.namelist()) == {
                "二维码总览表格.xlsx", *(item[f"{kind}_file"] for item in items for kind in ("png", "svg", "pdf")),
            }
        assert items[0]["sample_http_status"] == 200
        assert items[0]["page_sha256"] == expected_hash
    assert len(calls) == 1
    assert Counter(item["sample_status"] for item in items) == {outcome: 1, "pending_publication": 1}
    assert items[0]["published_identity"] == {"brand_name": "公开品牌", "model": "已发布型号"}
    assert (items[0]["brand"], items[0]["model"]) == ("公开品牌", "已发布型号")
    assert items[0]["manifest_sha256"] == published["manifest_sha256"]
    assert all(all(item[f"{kind}_status"] == "passed" for kind in ("png", "svg", "pdf")) for item in items)


def test_model_qr_snapshot_mismatch_stops_before_network(monkeypatch, tmp_path):
    row = export_row()
    release, _, _ = prepare_sample(monkeypatch, tmp_path, row)
    monkeypatch.setattr(model_qr_sampling, "verify_response", lambda *args, **kwargs: pytest.fail("不应访问 HTTPS"))
    (release / "manifest.json").write_text("{}", encoding="utf-8")
    result = model_qr_sampling.model_qr_sample_result(
        row, publication_root=tmp_path, port=443, tls=ssl.create_default_context(), deadline=monotonic() + 1,
    )
    assert result["sample_status"] == "failed"
    assert result["online_error"] == "PUBLICATION_RELEASE_MISMATCH"
    row["release_url"] = f'{row["url"]}&unexpected=yes'
    result = model_qr_sampling.model_qr_sample_result(
        row, publication_root=tmp_path, port=443, tls=ssl.create_default_context(), deadline=monotonic() + 1,
    )
    assert result["online_error"] == "QR_PUBLICATION_MISSING"
