import asyncio
import re
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import SpooledTemporaryFile
from uuid import uuid4

import psycopg
from openpyxl import Workbook, load_workbook
from starlette import formparsers

from app.errors import ApiError
from app.modules.catalog import model_import_routes
from legacy_product_template import legacy_template
from test_batch_attachments import attachment, upload_file
from test_batch_links import brand_row, verify_existing_domain
from test_batch_publication import publication_batch
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_file_library import config, png_bytes
from test_model_import_parser import workbook_bytes
from test_product_content import content_form, response_data
from test_staff_authentication import database_dsn, run


def item(filename, row, factory_model, brand_model):
    return {
        "filename": filename, "sheet": "识别与制造", "row": row,
        "factory_model": factory_model, "brand_model": brand_model, "locale": "en",
        "brand_hint": "charmast", "batch_number": "00AbC-7", "manufacture_month": "2026-12", "color_names": [],
        "basic_info": {"rated_capacity": "5000 mAh", "product_name": "Reference battery",
                       "battery_category": "Portable", "manufacture_location": "Dongguan"},
        "content": {"sections": {"manufacturer": {"fields": {"name": {"value": "Example factory"}}}}},
    }


def confirmed(row, *, all_brands=False):
    preview_fields = {
        "warnings", "errors", "attachments", "review_fields", "planned_batch_count", "planned_qr_count",
        "brand_name", "brand_source",
    }
    if not all_brands:
        preview_fields.add("brand_id")
    return {key: value for key, value in row.items() if key not in preview_fields}


def product_workbook(colors, *, batch="007-A", month="2026-12", name="Power bank", factory="F-1"):
    workbook = Workbook()
    for cells in (
        ("分组", "字段", "填写值"), ("品牌", "内部名称", "charmast"), ("基本标识", "品牌型号", "M-01"),
        (None, "工厂型号", factory), (None, "电池类别", "Portable"), (None, "商品名称", name),
        (None, "产地", "Dongguan"), (None, "批次/序列号", batch), (None, "生产日期", month),
        (None, "本批次生产颜色", colors), ("制造商", "制造商名称", f"{name} factory"),
    ):
        workbook.active.append(cells)
    return workbook


async def preview_product(client, models, colors, **kwargs):
    workbook = product_workbook(colors, **kwargs)
    preview = await response_data(await client.post(
        f"{models}/import-preview", files={"files": ("产品.xlsx", workbook_bytes(workbook))},
    ))
    assert not preview["files"]
    row, = preview["items"]
    return row


def test_confirm_revalidates_required_fields_and_batch_identity(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            path = f"{BRANDS}/{brand['id']}/models"
            minimal = item("battery.xlsx", 5, "", "M1")
            minimal.pop("factory_model")
            minimal.pop("color_names")
            minimal["basic_info"] = {}
            minimal["content"] = {}
            valid = [minimal]
            for index, missing in enumerate([("batch_number",), ("manufacture_month",), ("batch_number", "manufacture_month")]):
                record = {key: value for key, value in minimal.items() if key not in missing}
                record.update(sheet=f"仅型号{index}", brand_model=f"SKU-{index}")
                valid.append(record)
                valid.append({**record, "sheet": f"带颜色{index}", "brand_model": f"Color-{index}", "color_names": ["红色"]})
            invalid = []
            for index, (field, value) in enumerate([
                ("brand_hint", ""), ("brand_model", ""),
                ("manufacture_month", "2026-13"), ("batch_number", "A\nB"), ("color_names", ["红", "红"]),
                ("color_names", ["黑/白"]), ("color_names", ["白", ""]), ("color_names", ["黑、白"]),
            ], start=1):
                record = deepcopy(minimal)
                record.update(sheet=f"产品{index}", brand_model=f"M-{index}")
                if field in {"batch_number", "manufacture_month"}:
                    record["color_names"] = ["红色"]
                record[field] = value
                invalid.append(record)
            selection = {"items": [*valid, *invalid]}
            validation = await response_data(await client.post(f"{path}/import-validate", json=selection))
            assert all(not row["errors"] for row in validation["items"][:len(valid)])
            failed = validation["items"][len(valid):]
            assert len(failed) == len(invalid) and all(row["errors"] for row in failed)
            blocked = await client.post(f"{path}/import", json=selection, headers={"Idempotency-Key": uuid4().hex})
            assert blocked.status_code == 409 and blocked.json()["details"]["items"] == failed
            assert (await response_data(await client.get(path)))["total"] == 0
            result = await response_data(await client.post(
                f"{path}/import", json={"items": valid}, headers={"Idempotency-Key": uuid4().hex},
            ), 201)
            for record, created in zip(valid, result["items"], strict=True):
                assert not created["batch_ids"] and not created["reused_model"]
                saved = await response_data(await client.get(f"{path}/{created['model_id']}"))
                assert saved["import_batch_code"] == record.get("batch_number")
                assert saved["import_manufacture_month"] == record.get("manufacture_month")
                assert saved["color_names"] == record.get("color_names", [])
            assert (await response_data(await client.get(f"{BRANDS}/{brand['id']}/batches")))["total"] == 0

    run(check())


def test_scan_workbook_roundtrip(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            path = "/api/v1/models/import"
            response = await client.get(path + "-template.xlsx")
            assert response.status_code == 200
            book = load_workbook(BytesIO(response.content))
            sheet = book.active
            assert sheet.max_column == 5 and sheet.freeze_panes == "C4"
            assert [c.value for c in sheet[3]] == ["分组", "字段", "填写值", "填写口径与示例", "是否必填"]
            assert [sheet.cell(c.row, 2).value for c in sheet["E"] if c.value == "必填"] == ["品牌", "品牌型号"]
            fields = {}
            for a, b, c, d, e in sheet.iter_rows(min_row=4):
                if a.value:
                    module = a.value.split(" ")[0]
                assert (module, b.value) not in fields and d.value
                fields[module, b.value] = c
            assert list(dict.fromkeys(k[0] for k in fields)) == ["型号建档", "摘要信息", *[f"{i:02d}" for i in range(1, 12)]]
            assert sum(k[0] == "01" for k in fields) == 10
            assert "Article 11" in fields["10", "声明名称"].value
            assert "children" in fields["08", "远离儿童"].value
            assert len(sheet.merged_cells.ranges) == 15

            async def preview(generate):
                data = await response_data(await client.post(
                    path + "-preview", data={"generate_qr": str(generate).lower()},
                    files={"files": ("model.xlsx", workbook_bytes(book))},
                ))
                assert not data["files"], data["files"]
                return data["items"][0]

            async def submit(generate):
                row = await preview(generate)
                assert not row["errors"], row["errors"]
                return await response_data(await client.post(
                    path, headers={"Idempotency-Key": uuid4().hex},
                    json={"generate_qr": generate, "items": [confirmed(row, all_brands=True)]},
                ), 201)

            assert (await preview(True))["errors"]
            fields["型号建档", "品牌"].value = "charmast"
            fields["型号建档", "品牌型号"].value = "00102"
            assert (await submit(False))["created_qrs"] == 0
            fields["型号建档", "品牌型号"].value = "00103"
            fields["型号建档", "工厂型号"].value = "F-002"
            internal = (await submit(False))["items"][0]
            assert internal["factory_model"] == "F-002"
            assert (await preview(True))["content"]["sections"] == {}
            fields["摘要信息", "页面标题"].value = "Battery manual"
            fields["01", "标题"].value = "Custom basics"
            fields["01", "电池名称"].value = "Battery pack"
            fields["02", "名称"].value = "Factory"
            fields["03", "名称"].value = "EU representative"
            fields["05", "成分 · 成分化学名称"].value = "Lithium\nCopper"
            fields["05", "成分 · 质量占比"].value = "2%\n8%"
            fields["08", "远离儿童"].value = "Keep away from children."
            fields["11", "声明编号"].value = "DOC-01"
            fields["11", "外部报告 · HTTPS 地址"].value = "https://example.org/report.pdf"
            saved = await submit(True)
            record = saved["items"][0]
            page = await response_data(await client.get(
                f"{BRANDS}/{brand['id']}/models/{record['model_id']}/qr-codes/{record['qr_id']}/content"
            ))
            assert page["basic_info"]["product_name"] == "Battery pack"
            sections = page["content"]["sections"]
            assert sections["summary"]["fields"]["heading"]["value"] == "Battery manual"
            assert sections["basic"]["title"] == "Custom basics"
            assert sections["manufacturer"]["fields"]["name"]["value"] == "Factory"
            assert sections["representative"]["fields"]["name"]["value"] == "EU representative"
            assert sections["composition"]["groups"]["components"][1]["values"]["proportion"] == "8%"
            assert [x["value"] for x in sections["safety"]["custom"]].count("Keep away from children.") == 1
            assert sections["category"]["fields"]["name"]["value"] == fields["10", "声明名称"].value
            assert sections["declaration"]["fields"]["reference"]["value"] == "DOC-01"
            assert sections["reports"]["groups"]["links"][0]["values"]["url"] == "https://example.org/report.pdf"

    run(check())


def test_legacy_template_matches_brand_and_saves_representatives(database_dsn):
    templates = Path(__file__).resolve().parents[2] / "frontend/apps/web-antd/public/templates"
    workbook = load_workbook(templates / "欧盟电池法信息导入模板-空白版.xlsx")
    sheet = workbook.active
    assert len(workbook.worksheets) == 1 and all(cell.value is None for cell in sheet["C"][3:])
    assert [cell.row for cell in sheet["E"] if cell.value == "必填"] == [4, 5]
    assert all(
        sheet[f"E{row}"].value == "选填" for row in range(6, sheet.max_row + 1)
        if sheet[f"B{row}"].value and row not in {9, 11, 12, 37}
    )
    assert all(sheet[f"E{row}"].value == "留空" and "批次管理" in sheet[f"D{row}"].value for row in (9, 11, 12))
    assert sheet["E37"].value == "系统生成" and "固定扫码地址" in sheet["D37"].value
    for row, value in {
        4: "VEGER", 5: "V100", 7: "Portable", 8: "Power bank", 9: "001aB", 10: "Dongguan", 11: "2026-12",
        12: "黑/白/蓝", 13: "Manufacturer", 15: "contact@example.org", 16: "https://example.org",
        17: "EU business", 18: "Paris", 19: "eu@example.org",
        20: "UK business", 21: "London", 22: "uk@example.org", 23: "3.7V",
        24: "5000 mAh", 25: "18.5 Wh", 31: "Hg 0%", 37: "https://example.org", 40: "内部备注",
    }.items():
        sheet[f"C{row}"] = value

    async def check():
        async with brand_client(database_dsn) as (client, user_id):
            brand = await brand_row(client, "veger")
            other = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            other_models = f"{BRANDS}/{other['id']}/models"
            path = "/api/v1/models/import-preview"

            async def preview(url=path):
                return await response_data(await client.post(url, files={"files": ("模板.xlsx", workbook_bytes(workbook))}))

            data = await preview()
            assert data["brand_id"] == brand["id"] and not data["files"]
            row, = data["items"]
            assert not row["errors"] and len(row["warnings"]) == 1
            assert [(field["cell"], field["value"]) for field in row["review_fields"]] == [("C31", "Hg 0%")]
            assert row["color_names"] == ["黑", "白", "蓝"]
            assert row["planned_batch_count"] == 3
            assert row["batch_number"] == "001aB" and row["manufacture_month"] == "2026-12"
            assert row["factory_model"] == "" and row["brand_model"] == "V100"
            mismatch = await preview(f"{other_models}/import-preview")
            assert "C4" in mismatch["items"][0]["errors"][0]
            bad = await client.post(f"{other_models}/import", json={"items": [confirmed(row)]},
                                    headers={"Idempotency-Key": uuid4().hex})
            assert bad.status_code == 409 and (await client.get(other_models)).json()["data"]["total"] == 0
            sheet["C4"] = None
            missing = await preview()
            assert not missing.get("brand_id") and "C4" in missing["items"][0]["errors"][0]
            assert "C4" in (await preview(f"{models}/import-preview"))["items"][0]["errors"][0]
            sheet["C4"] = "unknown-brand"
            unknown = await preview()
            assert not unknown.get("brand_id") and "未匹配" in unknown["items"][0]["errors"][0]
            sheet["C4"] = "veger"
            second = workbook.copy_worksheet(sheet)
            second["C4"] = "charmast"
            second["C5"] = "V101"
            mixed = await preview()
            assert not mixed.get("brand_id") and all(not row["errors"] for row in mixed["items"])
            assert [row["brand_id"] for row in mixed["items"]] == [brand["id"], other["id"]]
            second["C4"] = "veger"
            second["C5"] = None
            second["C6"] = "0077"
            second["C16"] = "not a website"
            invalid = await preview()
            assert not invalid["items"][0]["errors"]
            problems = " ".join(invalid["items"][1]["errors"])
            assert "C5" in problems and "C16" not in problems
            assert (await client.get(models)).json()["data"]["total"] == 0

            second["C5"] = "V101"
            second["C12"] = None
            valid = await preview()
            assert all(not entry["errors"] for entry in valid["items"])
            assert [entry["planned_batch_count"] for entry in valid["items"]] == [3, 0]
            assert any("C16" in note for note in valid["items"][1]["warnings"])
            items = [confirmed(entry) for entry in valid["items"]]
            key = {"Idempotency-Key": uuid4().hex}
            imported = await response_data(await client.post(f"{models}/import", json={"items": items}, headers=key), 201)
            replay = await response_data(await client.post(f"{models}/import", json={"items": items}, headers=key), 201)
            assert replay == imported
            assert imported["total"] == 2 and imported["items"][1]["factory_model"] == "0077"
            model_id = imported["items"][0]["model_id"]
            saved = await response_data(await client.get(f"{models}/{model_id}/draft/content"))
            imported_batches = imported["items"][0]["batch_ids"]
            assert len(set(imported_batches)) == 3
            assert not imported["items"][1]["batch_ids"]
            pending_id = imported["items"][1]["model_id"]
            pending = await response_data(await client.get(f"{models}/{pending_id}"))
            assert pending["import_batch_code"] == "001aB" and pending["import_manufacture_month"] == "2026-12"
            assert not pending["color_names"]
            pending_draft = await response_data(await client.get(f"{models}/{pending_id}/draft/content"))
            assert "website" not in pending_draft["content"]["sections"]["manufacturer"]["fields"]
            hidden, = [section for section in pending_draft["content"]["custom_sections"] if not section["visible"]]
            website, = hidden["fields"]
            assert "C16" in website["label"] and website["value"] == "not a website" and not website["visible"]
            variants = await response_data(await client.get(f"{models}/{model_id}/variants"))
            assert variants["total"] == 3 and all(v["batch_count"] == 1 for v in variants["items"])
            by_color = {variant["color_name"]: variant["id"] for variant in variants["items"]}
            assert set(by_color) == {"黑", "白", "蓝"}
            batches = f"{BRANDS}/{brand['id']}/batches"
            assert (await response_data(await client.get(batches)))["total"] == 3
            for color, batch_id in zip(row["color_names"], imported_batches, strict=True):
                content = await response_data(await client.get(f"{batches}/{batch_id}/draft/content"))
                batch = content["batch"]
                assert batch["model_id"] == model_id and batch["variant_id"] == by_color[color]
                assert batch["batch_code"] == "001aB" and batch["manufacture_month"] == "2026-12"
                assert batch["usage_class"] == "production" and batch["owner_id"] == str(user_id)
                assert batch["published_state"] == "unpublished"
                assert batch["source"]["revision_id"] == saved["revision_id"]
                assert content["basic_info"] == saved["basic_info"] and content["content"] == saved["content"]
            assert saved["basic_info"]["rated_voltage"] == "3.7V"
            sections = saved["content"]["sections"]
            assert sections["representative"]["fields"]["email"]["value"] == "eu@example.org"
            assert sections["basic"]["custom"][0]["value"] == "内部备注" and not sections["basic"]["custom"][0]["visible"]
            uk, = saved["content"]["custom_sections"]
            assert uk["title"] == "英国授权代表" and [item["value"] for item in uk["fields"]] == [
                "UK business", "London", "uk@example.org",
            ]
            workbook.remove(second)
            sheet["C9"], sheet["C12"] = "001aC", "黑"
            sheet["C20"], sheet["C21"], sheet["C23"] = "UK updated", None, None
            next_row, = (await preview())["items"]
            assert not next_row["errors"]
            new = await response_data(await client.post(
                f"{models}/import", json={"items": [confirmed(next_row)]}, headers={"Idempotency-Key": uuid4().hex},
            ), 201)
            new_id, = new["items"][0]["batch_ids"]
            new_content = await response_data(await client.get(f"{batches}/{new_id}/draft/content"))
            assert new_content["basic_info"]["rated_voltage"] == "3.7V"
            new_uk, = new_content["content"]["custom_sections"]
            assert [item["value"] for item in new_uk["fields"]] == ["UK updated", "London", "uk@example.org"]
            assert (await response_data(await client.get(f"{models}/{model_id}/draft/content"))) == saved

    run(check())


def test_import_applies_fallback_per_worksheet_and_commits_multiple_brands(database_dsn):
    workbook = product_workbook("红色")
    blank_brand = workbook.copy_worksheet(workbook.active)
    blank_brand["C2"], blank_brand["C3"] = None, "M-02"
    missing_brand = product_workbook("蓝色/黑色")
    missing_brand.active.delete_rows(2)
    files = [
        ("files", ("mixed.xlsx", workbook_bytes(workbook))),
        ("files", ("no-brand.xlsx", workbook_bytes(missing_brand))),
    ]
    path = "/api/v1/models/import"

    async def check():
        async with brand_client(database_dsn) as (client, _):
            explicit = await brand_row(client, "charmast")
            fallback = await brand_row(client, "veger")
            missing = await response_data(await client.post(f"{path}-preview", files=files))
            assert not missing["items"][0]["errors"]
            assert all(row["errors"] for row in missing["items"][1:])

            selection = {"fallback_brand_id": fallback["id"]}
            preview = await response_data(await client.post(f"{path}-preview", files=files, data=selection))
            assert not preview.get("brand_id") and not preview["files"]
            assert [(row["filename"], row["sheet"]) for row in preview["items"]] == [
                ("mixed.xlsx", workbook.active.title), ("mixed.xlsx", blank_brand.title),
                ("no-brand.xlsx", missing_brand.active.title),
            ]
            assert [(row["brand_id"], row["brand_name"], row["brand_source"]) for row in preview["items"]] == [
                (explicit["id"], explicit["internal_name"], "workbook"),
                (fallback["id"], fallback["internal_name"], "fallback"),
                (fallback["id"], fallback["internal_name"], "fallback"),
            ]
            assert all(not row["errors"] for row in preview["items"])
            assert preview["items"][0]["brand_hint"].casefold() == "charmast"
            assert all(not row.get("brand_hint") for row in preview["items"][1:])
            selection["items"] = [confirmed(row, all_brands=True) for row in preview["items"]]

            headers = {"Idempotency-Key": uuid4().hex}
            imported = await response_data(await client.post(path, json=selection, headers=headers), 201)
            assert imported["total"] == 3
            assert await response_data(await client.post(path, json=selection, headers=headers), 201) == imported
            assert [(row["brand_id"], row["brand_model"], len(row["batch_ids"])) for row in imported["items"]] == [
                (explicit["id"], "M-01", 1), (fallback["id"], "M-02", 1), (fallback["id"], "M-01", 2),
            ]
            assert len({row["model_id"] for row in imported["items"]}) == 3
            for brand, expected_models, expected_batches in [(explicit, 1, 1), (fallback, 2, 3)]:
                assert (await response_data(await client.get(f"{BRANDS}/{brand['id']}/models")))["total"] == expected_models
                assert (await response_data(await client.get(f"{BRANDS}/{brand['id']}/batches")))["total"] == expected_batches

    run(check())


def test_import_respects_explicit_brand_errors_and_uses_only_active_fallback(database_dsn):
    path = "/api/v1/models/import"

    async def check():
        async with brand_client(database_dsn) as (client, _):
            explicit = await brand_row(client, "charmast")
            fallback = await brand_row(client, "veger")
            with psycopg.connect(database_dsn) as connection:
                connection.execute(
                    "UPDATE public.brand_workspaces SET internal_name = 'Duplicate Alias' WHERE code IN ('coowisty', 'orfeika')",
                )
            workbook = product_workbook(None)
            for name, brand in (("空白", None), ("错误", "UNKNOWN_BRAND"), ("歧义", "Duplicate Alias")):
                sheet = workbook.copy_worksheet(workbook.active)
                sheet.title, sheet["C2"], sheet["C3"] = name, brand, name + "-SKU"
            files = {"files": ("brands.xlsx", workbook_bytes(workbook))}
            invalid = await client.post(f"{path}-preview", files=files, data={"fallback_brand_id": "invalid"})
            assert invalid.status_code == 422

            preview = await response_data(await client.post(
                f"{path}-preview", files=files, data={"fallback_brand_id": fallback["id"]},
            ))
            named, blank, unknown, ambiguous = preview["items"]
            assert named["brand_id"] == explicit["id"] and not named["errors"]
            assert blank["brand_id"] == fallback["id"] and not blank["errors"]
            assert not unknown.get("brand_id") and any("UNKNOWN_BRAND" in error for error in unknown["errors"])
            assert not ambiguous.get("brand_id") and any("多个品牌" in error for error in ambiguous["errors"])

            with psycopg.connect(database_dsn) as connection:
                connection.execute("UPDATE public.brand_workspaces SET status = 'archived' WHERE id = %s", (fallback["id"],))
            rejected = await client.post(
                path, json={"fallback_brand_id": fallback["id"], "items": [confirmed(blank, all_brands=True)]},
                headers={"Idempotency-Key": uuid4().hex},
            )
            assert rejected.status_code == 409 and rejected.json()["code"] == "MODEL_IMPORT_INVALID"
            for invalid_id in (fallback["id"], str(uuid4())):
                preview = await response_data(await client.post(
                    f"{path}-preview", files=files, data={"fallback_brand_id": invalid_id},
                ))
                named, blank, *_ = preview["items"]
                assert named["brand_id"] == explicit["id"] and not named["errors"]
                assert not blank.get("brand_id") and blank["errors"]
            result = await response_data(await client.post(
                path, json={"fallback_brand_id": fallback["id"], "items": [confirmed(named, all_brands=True)]},
                headers={"Idempotency-Key": uuid4().hex},
            ), 201)
            assert result["items"][0]["brand_id"] == explicit["id"]

    run(check())


def test_multibrand_import_rechecks_assignment_and_rolls_back_all_writes(database_dsn, monkeypatch):
    path = "/api/v1/models/import"

    async def check():
        async with brand_client(database_dsn) as (client, _):
            brands = [await brand_row(client, code) for code in ("charmast", "veger")]
            workbook = product_workbook("白色")
            second = workbook.copy_worksheet(workbook.active)
            second["C2"] = None
            selection = {"fallback_brand_id": brands[1]["id"]}
            preview = await response_data(await client.post(
                f"{path}-preview", files={"files": ("both.xlsx", workbook_bytes(workbook))}, data=selection,
            ))
            selection["items"] = [confirmed(row, all_brands=True) for row in preview["items"]]
            headers = {"Idempotency-Key": uuid4().hex}
            stale = {**selection, "fallback_brand_id": brands[0]["id"]}
            rejected = await client.post(path, json=stale, headers=headers)
            assert rejected.status_code == 409 and rejected.json()["code"] == "MODEL_IMPORT_INVALID"
            issue, = rejected.json()["details"]["items"]
            assert issue["sheet"] == second.title

            inserted = []
            insert_entry = model_import_routes.insert_entry

            async def insert_with_failure(connection, entry, brand_id, *args, **kwargs):
                if entry == model_import_routes.MODEL:
                    if inserted:
                        raise ApiError(409, "MODEL_IMPORT_INVALID", "第二个品牌保存失败")
                    inserted.append(brand_id)
                return await insert_entry(connection, entry, brand_id, *args, **kwargs)

            with monkeypatch.context() as patch:
                patch.setattr(model_import_routes, "insert_entry", insert_with_failure)
                failed = await client.post(path, json=selection, headers=headers)
            assert failed.status_code == 409 and len(inserted) == 1
            for brand in brands:
                for endpoint in ("models", "batches"):
                    assert (await response_data(await client.get(f"{BRANDS}/{brand['id']}/{endpoint}")))["total"] == 0

            imported = await response_data(await client.post(path, json=selection, headers=headers), 201)
            assert imported["total"] == 2

    run(check())


def test_import_keeps_optional_values_under_sheet_labels_and_hides_unusable_batch_hints(database_dsn):
    workbook = product_workbook("蓝色")
    sheet = workbook.active
    pending = workbook.copy_worksheet(sheet)
    pending["C3"], pending["C8"], pending["C9"], pending["C10"] = "M-02", "A\nB", "2026-13", None
    values = [
        ("电芯型号及供应商", "Hg（汞） ≤0.0005%\nCd（镉） ≤0.002%\nPb（铅） ≤0.01%"),
        ("受限/有害物质名称及浓度", "钴酸锂 15-40%\n石墨 10-30%"),
        ("临界原材料", "Use water spray or dry powder"),
        ("灭火介质/火灾类别", "按再生含量报告填写"),
        ("回收料含量", "BCTC2511320454B"),
    ]
    for index, (label, value) in enumerate(values, start=28):
        sheet[f"B{index}"], sheet[f"C{index}"] = label, value

    def check_fields(content):
        sections = content["sections"]
        assert [(field["label"], field["value"]) for field in sections["composition"]["custom"]] == [values[0], values[4]]
        assert sections["substances"]["fields"]["statement"]["value"] == values[1][1]
        assert sections["composition"]["fields"]["description"]["value"] == values[2][1]
        assert sections["extinguishing"]["fields"]["instructions"]["value"] == values[3][1]
        assert "reports" not in sections and not content.get("custom_sections")

    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            prefix = f"{BRANDS}/{brand['id']}"
            models = f"{prefix}/models"
            preview = await response_data(await client.post(
                f"{models}/import-preview", files={"files": ("产品.xlsx", workbook_bytes(workbook))},
            ))
            assert not preview["files"]
            product, model_only = preview["items"]
            assert not product["errors"] and not model_only["errors"]
            assert product["review_fields"] == [
                {"cell": f"C{index}", "label": label, "value": value}
                for index, (label, value) in enumerate(values, start=28)
            ]
            check_fields(product["content"])
            assert not model_only.get("batch_number") and not model_only.get("manufacture_month")
            assert all(any(cell in warning for warning in model_only["warnings"]) for cell in ("C8", "C9"))
            selection = {"items": [confirmed(product), confirmed(model_only)]}
            validated = await response_data(await client.post(f"{models}/import-validate", json=selection))
            assert all(not row["errors"] for row in validated["items"])
            result = await response_data(await client.post(
                f"{models}/import", json=selection, headers={"Idempotency-Key": uuid4().hex},
            ), 201)
            created, deferred = result["items"]
            batch_id, = created["batch_ids"]
            batch = await response_data(await client.get(f"{prefix}/batches/{batch_id}/draft/content"))
            assert batch["batch"]["published_state"] == "unpublished"
            check_fields(batch["content"])
            assert not deferred["batch_ids"]
            path = f"{models}/{deferred['model_id']}"
            model = await response_data(await client.get(path))
            assert model["import_batch_code"] is None and model["import_manufacture_month"] is None
            draft = await response_data(await client.get(f"{path}/draft/content"))
            hidden, = draft["content"]["custom_sections"]
            assert not hidden["visible"] and all(not field["visible"] for field in hidden["fields"])
            assert {field["label"].split()[0]: field["value"] for field in hidden["fields"]} == {"C8": "A\nB", "C9": "2026-13"}

    run(check())


def test_create_and_import_pin_template_content_and_attachments(database_dsn, tmp_path):
    custom = {"id": str(uuid4()), "label": "电芯型号及供应商", "value": "Template note", "kind": "text", "visible": False}
    workbook = Workbook()
    sheet = workbook.active
    for cells in (
        ("分组", "字段", "填写值"), ("产品信息", "工厂型号", "XLSX-F"), (None, "品牌型号", "XLSX-M"),
        (None, "商品名称", "导入电池"), (None, "额定容量", ""), ("制造商", "制造商名称", "Excel factory"),
        (None, "制造商注册地址", " "), ("欧盟授权代表", "名称", "Excel representative"),
        ("化学成分", "电芯型号及供应商 (Cell Model & Supplier)", "Excel note"),
        (None, "临界原材料", None),
        ("品牌", "内部名称", "charmast"), ("基本标识", "电池类别", "Portable"), (None, "产地", "Dongguan"),
        (None, "批次/序列号", "001-B"), (None, "生产日期", "2026-12"), (None, "本批次生产颜色", "银"),
    ):
        sheet.append(cells)
    book = workbook_bytes(workbook)

    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, actor_id):
            brand = await brand_row(client, "charmast")
            other = await brand_row(client, "veger")
            prefix = f"{BRANDS}/{brand['id']}"
            models = f"{prefix}/models"
            other_models = f"{BRANDS}/{other['id']}/models"
            photo = await upload_file(client, database_dsn, tmp_path, brand["id"], "battery.png", "image/png", png_bytes("navy"))
            source = {**content_form(), "name": "Shared battery"}
            source["attachments"] = [{**attachment(photo, "Product photo"), "role": "product_image"}]
            source["content"]["basic_hidden"] = ["product_name"]
            source["content"]["removed_sections"] = ["basic", "representative", "substances"]
            source["content"]["sections"]["manufacturer"] = {
                "fields": {"name": {"value": "Template factory", "visible": False}, "address": {"value": "模板地址"}},
            }
            composition = source["content"]["sections"]["composition"]
            composition["custom"] = [custom]
            composition["fields"] = {"description": {"value": "Template materials"}}
            template = await legacy_template(database_dsn, brand["id"], actor_id, source)
            create_input = {"factory_model": "F-100", "brand_model": "M-100", "product_template_id": template["id"]}
            assert (await client.post(other_models, json=create_input, headers={"Idempotency-Key": uuid4().hex})).status_code == 404
            manual = await create(client, models, **create_input)
            assert manual["product_template_id"] == template["id"]
            manual_draft = f"{models}/{manual['id']}/draft/content"
            manual_content = await response_data(await client.get(manual_draft))
            assert manual_content["has_saved_content"] is True and manual_content["revision_id"] != template["revision_id"]
            assert manual_content["attachments"] == template["attachments"]
            variant = await create(client, f"{models}/{manual['id']}/variants", color_name="蓝色")
            _, old_path = await publication_batch(client, brand, variant, "BEFORE-TEMPLATE-EDIT")
            old_batch = await response_data(await client.get(f"{old_path}/draft/content"))
            assert old_batch["batch"]["source"]["kind"] == "model_default"
            assert old_batch["batch"]["source"]["revision_id"] == manual_content["revision_id"]
            manual_content = await response_data(await client.get(manual_draft))

            preview_input = {"data": {"template_id": template["id"]}, "files": {"files": ("data.xlsx", book)}}
            assert (await client.post(f"{other_models}/import-preview", **preview_input)).status_code == 404
            preview = await response_data(await client.post(f"{models}/import-preview", **preview_input))
            assert preview["template"] == {"id": template["id"], "name": source["name"], "version": 1}
            row = preview["items"][0]
            assert row["errors"] == []
            assert row["locale"] == "zh-CN"
            assert row["basic_info"] == {"rated_capacity": "5000 mAh", "product_name": "导入电池",
                                         "battery_category": "Portable", "manufacture_location": "Dongguan"}
            assert row["content"]["basic_hidden"] == ["product_name"]
            assert row["content"]["order"] == template["content"]["order"]
            assert row["attachments"] == template["attachments"]
            manufacturer = row["content"]["sections"]["manufacturer"]
            assert manufacturer["fields"]["name"] == {"value": "Excel factory", "visible": False}
            assert manufacturer["fields"]["address"]["value"] == "模板地址"
            composition = row["content"]["sections"]["composition"]
            assert composition["custom"] == [{**custom, "value": "Excel note"}]
            assert composition["fields"]["description"]["value"] == "Template materials"
            assert row["content"]["removed_sections"] == ["substances"]
            assert row["content"]["sections"]["basic"]["visible"] is False
            assert row["content"]["sections"]["representative"]["visible"] is False
            assert not row["content"]["custom_sections"]
            assert row["warnings"] and row["template_revision_id"] == template["revision_id"]
            sheet["C4"] = None
            optional = await response_data(await client.post(
                f"{models}/import-preview", data=preview_input["data"], files={"files": ("missing.xlsx", workbook_bytes(workbook))},
            ))
            optional_row, = optional["items"]
            assert not optional_row["errors"]
            assert optional_row["basic_info"].get("product_name") == source["basic_info"].get("product_name")

            edited = deepcopy(source)
            edited["basic_info"]["rated_capacity"] = "9500 mAh"
            edited["attachments"] = []
            await legacy_template(database_dsn, brand["id"], actor_id, edited, template_id=template["id"])
            assert await response_data(await client.get(manual_draft)) == manual_content
            assert await response_data(await client.get(f"{old_path}/draft/content")) == old_batch

            selection = {"items": [confirmed(row)]}
            validation = await response_data(await client.post(f"{models}/import-validate", json=selection))
            assert validation["items"][0]["errors"] == []
            assert (await client.post(f"{other_models}/import-validate", json=selection)).status_code == 404
            imported = await response_data(await client.post(
                f"{models}/import", json=selection, headers={"Idempotency-Key": uuid4().hex},
            ), 201)
            imported_path = f"{models}/{imported['items'][0]['model_id']}"
            saved = await response_data(await client.get(f"{imported_path}/draft/content"))
            batch_id, = imported["items"][0]["batch_ids"]
            batch = await response_data(await client.get(f"{prefix}/batches/{batch_id}/draft/content"))
            assert batch["attachments"] == saved["attachments"] and batch["basic_info"] == saved["basic_info"]
            assert batch["batch"]["source"]["revision_id"] == saved["revision_id"]
            assert saved["model"]["product_template_id"] == template["id"]
            assert saved["basic_info"] == row["basic_info"] and saved["attachments"] == row["attachments"]
            assert saved["content"]["sections"]["manufacturer"] == manufacturer
            assert saved["content"]["sections"]["representative"]["fields"]["name"]["value"] == "Excel representative"
            assert not saved["content"]["custom_sections"]
            html = (await response_data(await client.get(f"{imported_path}/scan-page-preview")))["html"]
            assert "Template materials" in html
            assert all(value not in html for value in ("Excel factory", "Excel note", "Excel representative"))
            with psycopg.connect(database_dsn) as connection:
                reference = connection.execute(
                    "SELECT product_template_source_revision_id::text FROM public.content_revisions WHERE id = %s",
                    (saved["revision_id"],),
                ).fetchone()
                assert reference == (template["revision_id"],)

    run(check())


def test_import_preview_is_read_only_and_confirm_saves_models_with_scan_drafts(database_dsn, monkeypatch):
    def parse(data, filename):
        if data == b"bad":
            raise ValueError("工作簿格式不正确。")
        factory, name = ("", "PB-100") if data == b"first" else ("F-200", "PB-200")
        return [{**item(filename, 10, factory, name), "warnings": [], "brand_hint": "charmast"}]

    monkeypatch.setattr(model_import_routes, "parse_model_workbook", parse)

    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            preview = await client.post(f"{models}/import-preview", files=[
                ("files", ("first.xlsx", b"first")), ("files", ("second.xlsx", b"second")),
                ("files", ("broken.xlsx", b"bad")),
            ])
            assert preview.status_code == 200, preview.text
            preview = preview.json()["data"]
            assert preview["files"] == [{"filename": "broken.xlsx", "error": "工作簿格式不正确。"}]
            first, second = preview["items"]
            assert (first["factory_model"], first["brand_hint"], first["errors"]) == ("", "charmast", [])
            assert second["errors"] == []
            assert (await client.get(models)).json()["data"]["total"] == 0

            rows = [confirmed(first), confirmed(second)]
            rows[0]["brand_model"] = ""
            missing = await client.post(f"{models}/import", json={"items": rows}, headers={"Idempotency-Key": uuid4().hex})
            assert missing.status_code == 409
            issue, = missing.json()["details"]["items"]
            assert (issue["filename"], issue["sheet"], issue["row"]) == ("first.xlsx", "识别与制造", 10)
            assert "品牌型号" in issue["errors"][0]
            assert (await client.get(models)).json()["data"]["total"] == 0

            rows[0]["brand_model"] = "PB-100"
            validation = (await client.post(f"{models}/import-validate", json={"items": rows})).json()["data"]["items"]
            assert all(not issue["errors"] for issue in validation)
            key = {"Idempotency-Key": uuid4().hex}
            response = await client.post(f"{models}/import", json={"items": rows}, headers=key)
            assert response.status_code == 201, response.text
            imported = response.json()["data"]
            assert imported["total"] == 2
            assert imported["items"][0]["factory_model"] == ""
            repeated = await client.post(f"{models}/import", json={"items": rows}, headers=key)
            assert repeated.status_code == 201 and repeated.json()["data"] == imported
            assert (await client.get(models)).json()["data"]["total"] == 2
            for created in imported["items"]:
                path = f"{models}/{created['model_id']}"
                assert (await client.get(f"{path}/variants")).json()["data"]["total"] == 0
                draft = (await client.get(f"{path}/draft/content")).json()["data"]
                assert draft["has_saved_content"] is True and draft["source"] == "model"
                assert draft["basic_info"]["rated_capacity"] == "5000 mAh"
                assert draft["content"]["sections"]["manufacturer"]["fields"]["name"]["value"] == "Example factory"
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute("SELECT count(*) FROM public.production_batches").fetchone() == (0,)
                assert connection.execute("SELECT count(*) FROM public.audit_events WHERE action = 'model_create'").fetchone() == (2,)

            temporary_files = []

            def track_temporary_file(*args, **kwargs):
                stream = SpooledTemporaryFile(*args, **kwargs)
                temporary_files.append(stream)
                return stream

            monkeypatch.setattr(formparsers, "SpooledTemporaryFile", track_temporary_file)
            monkeypatch.setattr(model_import_routes, "MAX_UPLOAD_BYTES", 1024)
            large = await client.post(f"{models}/import-preview", files={"files": ("large.xlsx", b"x" * 70_000)})
            assert large.status_code == 413
            assert len(temporary_files) == 1 and temporary_files[0].closed
            assert (await client.get(models)).json()["data"]["total"] == 2

    run(check())


def test_import_detects_cross_file_duplicates_and_serializes_confirmations(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            candidates = [item("first.xlsx", 4, "A", "PB-100"), item("second.xlsx", 22, "B", "pb-100")]
            validation = await client.post(f"{models}/import-validate", json={"items": candidates})
            assert validation.status_code == 200
            assert [row["row"] for row in validation.json()["data"]["items"] if row["errors"]] == [4, 22]
            path = f"{models}/import"
            requests = [client.post(path, json={"items": [row]}, headers={"Idempotency-Key": uuid4().hex}) for row in candidates]
            first, second = await asyncio.gather(*requests)
            assert sorted([first.status_code, second.status_code]) == [201, 409]

            result = await client.post(path, json={"items": [
                item("third.xlsx", 4, "C", "PB-200"), candidates[0],
            ]}, headers={"Idempotency-Key": uuid4().hex})
            assert result.status_code == 409
            assert (await client.get(models)).json()["data"]["total"] == 1

    run(check())


def test_import_reuses_colors_and_applies_new_content_only_to_new_batch_drafts(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            verify_existing_domain(database_dsn, brand["id"])
            prefix = f"{BRANDS}/{brand['id']}"
            models, batches = f"{prefix}/models", f"{prefix}/batches"

            async def save(row):
                body = {"items": [confirmed(row)]}
                validation = await response_data(await client.post(f"{models}/import-validate", json=body))
                assert not validation["items"][0]["errors"]
                key = {"Idempotency-Key": uuid4().hex}
                result = await response_data(await client.post(f"{models}/import", json=body, headers=key), 201)
                assert await response_data(await client.post(f"{models}/import", json=body, headers=key), 201) == result
                return result["items"][0]

            first = await preview_product(client, models, " 黑色 ／ 白色、黑色 / / 白色 / ")
            assert not first["errors"] and first["color_names"] == ["黑色", "白色"]
            assert first.get("existing_model_id") is None
            assert first["color_matches"] == [{"name": name, "variant_id": None} for name in first["color_names"]]
            original = await save(first)
            assert not original["reused_model"] and len(original["batch_ids"]) == 2
            model_id = original["model_id"]
            model_path = f"{models}/{model_id}"
            original_draft = await response_data(await client.get(f"{model_path}/draft/content"))
            old_batch_path = f"{batches}/{original['batch_ids'][0]}/draft/content"
            old_batch = await response_data(await client.get(old_batch_path))

            async def variants():
                result = await response_data(await client.get(f"{model_path}/variants"))
                return {variant["color_name"]: variant for variant in result["items"]}

            before = await variants()
            assert set(before) == {"黑色", "白色"}
            assert (await preview_product(client, models, None, batch=None, month=None))["errors"]
            assert (await preview_product(client, models, "蓝色", factory="F-2"))["errors"]
            duplicate = await preview_product(client, models, "黑色/蓝色", month="2026-11")
            assert "黑色" in " ".join(duplicate["errors"])
            conflict = await client.post(f"{models}/import", json={"items": [confirmed(duplicate)]},
                                         headers={"Idempotency-Key": uuid4().hex})
            assert conflict.status_code == 409 and await variants() == before
            other_color = await preview_product(client, models, "蓝色")
            assert not other_color["errors"] and other_color["existing_model_id"] == model_id
            assert len((await save(other_color))["batch_ids"]) == 1

            row = await preview_product(client, models, "黑色/绿色", batch="008-B", name="New product")
            assert not row["errors"] and row["existing_model_id"] == model_id
            assert row["color_matches"] == [
                {"name": "黑色", "variant_id": before["黑色"]["id"]}, {"name": "绿色", "variant_id": None},
            ]
            same_model = {**confirmed(row), "sheet": "新工作表", "batch_number": "009-C"}
            duplicates = await response_data(await client.post(
                f"{models}/import-validate", json={"items": [confirmed(row), same_model]},
            ))
            assert all(issue["errors"] for issue in duplicates["items"])
            result = await save(row)
            assert result["reused_model"] and result["model_id"] == model_id
            assert (await response_data(await client.get(models)))["total"] == 1
            assert (await response_data(await client.get(batches)))["total"] == 5
            after = await variants()
            assert set(after) == {"黑色", "白色", "蓝色", "绿色"}
            assert after["黑色"]["batch_count"] == 2
            for key in ("id", "color_key", "route_slug"):
                assert after["黑色"][key] == before["黑色"][key]
            assert len({variant["route_slug"] for variant in after.values()}) == 4
            for variant in after.values():
                assert re.fullmatch(r"[a-z0-9]{12}", variant["route_slug"])
                assert variant["color_key"] == variant["route_slug"]
            unchanged = await response_data(await client.get(f"{model_path}/draft/content"))
            for key in ("revision_id", "basic_info", "content"):
                assert unchanged[key] == original_draft[key]
            assert await response_data(await client.get(old_batch_path)) == old_batch
            for color, batch_id in zip(row["color_names"], result["batch_ids"], strict=True):
                saved = await response_data(await client.get(f"{batches}/{batch_id}/draft/content"))
                assert saved["batch"]["variant_id"] == after[color]["id"]
                assert saved["batch"]["batch_code"] == "008-B" and saved["batch"]["published_state"] == "unpublished"
                assert saved["basic_info"]["product_name"] == "New product"
                assert saved["content"]["sections"]["manufacturer"]["fields"]["name"]["value"] == "New product factory"
            colors_only = await preview_product(client, models, "黑色/紫色", month=None)
            assert not colors_only["errors"] and colors_only["planned_batch_count"] == 0
            color_result = await save(colors_only)
            assert color_result["reused_model"] and color_result["model_id"] == model_id and not color_result["batch_ids"]
            after_color_import = await variants()
            assert after_color_import["黑色"] == after["黑色"] and after_color_import["紫色"]["batch_count"] == 0
            updated_draft = await response_data(await client.get(f"{model_path}/draft/content"))
            for key in ("revision_id", "basic_info", "content"):
                assert updated_draft[key] == unchanged[key]
            assert (await response_data(await client.get(batches)))["total"] == 5
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute(
                    "SELECT count(*) FROM public.batch_routes WHERE brand_id = %s", (brand["id"],),
                ).fetchone() == (0,)

    run(check())


def test_import_rechecks_model_and_color_matches_before_writing(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            batches = f"{BRANDS}/{brand['id']}/batches"

            async def submit(*rows):
                return await client.post(f"{models}/import", json={"items": [confirmed(row) for row in rows]},
                                         headers={"Idempotency-Key": uuid4().hex})

            first = await preview_product(client, models, "黑色/白色")
            assert not first["errors"] and first.get("existing_model_id") is None
            model = await create(client, models, brand_model="M-01", factory_model="F-1")
            assert (await submit(first)).status_code == 409
            second = await preview_product(client, models, "黑色/白色")
            assert not second["errors"] and second["existing_model_id"] == model["id"]
            variants = f"{models}/{model['id']}/variants"
            black = await create(client, variants, color_name="黑色", color_key="existing-black")
            other = item("other.xlsx", 4, "F-2", "M-02")
            assert (await submit(other, second)).status_code == 409
            assert (await response_data(await client.get(models)))["total"] == 1
            assert (await response_data(await client.get(variants)))["total"] == 1
            assert (await response_data(await client.get(batches)))["total"] == 0

            third = await preview_product(client, models, "黑色/白色")
            assert third["color_matches"][0] == {"name": "黑色", "variant_id": black["id"]}
            responses = await asyncio.gather(submit(third), submit(third))
            assert sorted(response.status_code for response in responses) == [201, 409]
            assert (await response_data(await client.get(batches)))["total"] == 2
            colors = await response_data(await client.get(variants))
            assert colors["total"] == 2
            reused, = [v for v in colors["items"] if v["id"] == black["id"]]
            assert reused["color_key"] == "existing-black" and reused["route_slug"] == black["route_slug"]

    run(check())


def test_import_rolls_back_after_partial_write_and_allows_retry(database_dsn, monkeypatch):
    append_content = model_import_routes.append_content
    attempts = 0

    async def append_then_fail(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 2:
            raise ApiError(409, "STATE_CONFLICT", "型号资料暂时无法保存。")
        return await append_content(*args, **kwargs)

    monkeypatch.setattr(model_import_routes, "append_content", append_then_fail)

    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            rows = [item("products.xlsx", 4, "A", "PB-100"), item("products.xlsx", 22, "B", "PB-200")]
            rows[0]["color_names"] = ["蓝", "白"]
            key = {"Idempotency-Key": uuid4().hex}
            failed = await client.post(f"{models}/import", json={"items": rows}, headers=key)
            assert failed.status_code == 409
            assert attempts == 2
            assert (await client.get(models)).json()["data"]["total"] == 0
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute("SELECT count(*) FROM public.audit_events WHERE action = 'model_create'").fetchone() == (0,)
                assert connection.execute("SELECT count(*) FROM public.production_batches").fetchone() == (0,)
                assert connection.execute("SELECT count(*) FROM public.model_variants").fetchone() == (0,)

            retry = await client.post(f"{models}/import", json={"items": rows}, headers=key)
            assert retry.status_code == 201, retry.text
            assert retry.json()["data"]["total"] == 2
            assert len(retry.json()["data"]["items"][0]["batch_ids"]) == 2

    run(check())



def test_import_only_creates_scan_drafts_when_selected(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            path = "/api/v1/models/import"

            async def inspect(workbook, generate_qr):
                result = await response_data(await client.post(
                    f"{path}-preview", data={"generate_qr": str(generate_qr).lower()},
                    files={"files": ("products.xlsx", workbook_bytes(workbook))},
                ))
                assert not result["files"]
                assert all(not row["errors"] for row in result["items"])
                assert all(row["planned_qr_count"] == int(generate_qr) for row in result["items"])
                return {"generate_qr": generate_qr, "items": [confirmed(row, all_brands=True) for row in result["items"]]}

            optional = product_workbook("黑色/白色", name="Optional data")
            optional.active["C6"] = "=1+2"
            model_only = await inspect(optional, False)
            assert model_only["items"][0]["basic_info"] == {}
            model_only["items"][0].update(factory_model=["忽略"], content="忽略", color_names={"ignored": True})
            saved = await response_data(await client.post(
                path, json=model_only, headers={"Idempotency-Key": uuid4().hex},
            ), 201)
            assert saved["created_qrs"] == 0
            model_id = saved["items"][0]["model_id"]
            model = await response_data(await client.get(f"{models}/{model_id}"))
            assert model["factory_model"] == "" and model["color_names"] == []
            assert model["import_batch_code"] is None and model["import_manufacture_month"] is None
            model_content = await response_data(await client.get(f"{models}/{model_id}/draft/content"))
            assert not model_content["basic_info"].get("product_name")
            base = f"{models}/{model_id}/qr-codes"
            assert (await response_data(await client.get(base)))["total"] == 0

            workbook = product_workbook("黑色/白色", name="Imported one", factory="")
            second = workbook.copy_worksheet(workbook.active)
            second["C6"] = "Imported two"
            selection = await inspect(workbook, True)
            headers = {"Idempotency-Key": uuid4().hex}
            created = await response_data(await client.post(path, json=selection, headers=headers), 201)
            assert created["created_qrs"] == 2
            assert await response_data(await client.post(path, json=selection, headers=headers), 201) == created
            first_qr, second_qr = created["items"]
            assert first_qr["model_id"] == second_qr["model_id"] == model_id
            assert first_qr["qr_id"] != second_qr["qr_id"]
            assert first_qr["qr_url"] != second_qr["qr_url"]
            for qr, name in zip((first_qr, second_qr), ("Imported one", "Imported two"), strict=True):
                assert qr["qr_url"].endswith(f"?qr={qr['qr_token']}")
                page = await response_data(await client.get(f"{base}/{qr['qr_id']}/content"))
                assert page["basic_info"]["product_name"] == name
                assert page["content"]["sections"]["manufacturer"]["fields"]["name"]["value"] == "Imported one factory"
            qr_list = await response_data(await client.get(base))
            assert qr_list["total"] == 2 and all(qr["status"] == "draft" for qr in qr_list["items"])
            assert (await response_data(await client.get(models)))["total"] == 1
            assert (await response_data(await client.get(f"{BRANDS}/{brand['id']}/batches")))["total"] == 0

            workbook = Workbook()
            for cells in (
                ("分组", "字段", "填写值"), ("品牌", "内部名称", "charmast"), ("基本标识", "品牌型号", "M-02"),
            ):
                workbook.active.append(cells)
            minimal = await inspect(workbook, True)
            concurrent = await asyncio.gather(*(
                client.post(path, json=minimal, headers={"Idempotency-Key": uuid4().hex}) for _ in range(2)
            ))
            left, right = [(await response_data(response, 201))["items"][0] for response in concurrent]
            assert left["model_id"] == right["model_id"] != model_id
            assert left["qr_id"] != right["qr_id"]
            assert {left["reused_model"], right["reused_model"]} == {True, False}
            assert (await response_data(await client.get(models)))["total"] == 2


    run(check())
