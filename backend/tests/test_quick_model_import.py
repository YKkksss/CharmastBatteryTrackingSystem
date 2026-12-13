import asyncio
from pathlib import Path
from uuid import uuid4

import pytest
from openpyxl import Workbook, load_workbook

from app.modules.catalog import qr_images
from app.modules.catalog.model_import_parser import WorkbookImportError, parse_model_workbook
from test_batch_links import brand_row
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_model_import_parser import workbook_bytes
from test_product_content import response_data
from test_staff_authentication import database_dsn, run


IMPORT = "/api/v1/models/quick-import"
TEMPLATE = Path(__file__).resolve().parents[2] / "frontend/apps/web-antd/public/templates/型号快速建档模板.xlsx"


def titled_workbook(records):
    workbook = load_workbook(TEMPLATE)
    for row, record in enumerate(records, start=2):
        for column, value in enumerate(record, start=1):
            workbook.active.cell(row, column, value)
    return workbook


async def preview(client, workbook):
    return await response_data(await client.post(
        f"{IMPORT}-preview", files={"files": ("型号.xlsx", workbook_bytes(workbook))},
    ))


def selection(*rows):
    keys = ("filename", "sheet", "brand_hint", "brand_model", "brand_id", "generate_qr", "row", "column")
    return {"items": [{key: row[key] for key in keys if key in row} for row in rows]}


def test_quick_template_reads_nonempty_rows_and_reports_invalid_coordinates():
    workbook = titled_workbook([
        ("charmast", "00012", "是"), ("veger", "002", "错误"),
        (None, "003", "否"), ("veger", None, "否"),
    ])
    for column, value in enumerate(("charmast", "004", "否"), start=1):
        workbook.active.cell(201, column, value)
    workbook.active["D6"] = "=1+2"
    workbook.active["H6"] = "说明"
    workbook.active["D5000"] = "远处说明"
    rows = parse_model_workbook(workbook_bytes(workbook), "快速建档.xlsx", quick_import=True)
    assert [(row["row"], row["brand_model"], row["generate_qr"]) for row in rows] == [
        (2, "00012", True), (3, "002", False), (4, "003", False), (5, "", False), (201, "004", False),
    ]
    assert [row["errors"] for row in rows] == [
        [], ["C3 请选择「是」或「否」。"], ["A4 请填写品牌。"], ["B5 请填写品牌型号。"], [],
    ]

    workbook.active["A2001"] = "charmast"
    with pytest.raises(WorkbookImportError, match="Excel 前三列的资料行数不能超过 2000 行"):
        parse_model_workbook(workbook_bytes(workbook), "快速建档.xlsx", quick_import=True)


def test_quick_template_accepts_legacy_column_format():
    workbook = Workbook()
    for row in (
        ("品牌", "charmast", "veger"),
        ("品牌型号", "00012", "002"),
        ("是否生成二维码", "是", "错误"),
        ("说明", "=1+2", "忽略"),
    ):
        workbook.active.append(row)
    rows = parse_model_workbook(workbook_bytes(workbook), "旧快速建档.xlsx", quick_import=True)
    assert [(row["column"], row["brand_model"], row["generate_qr"]) for row in rows] == [
        ("B", "00012", True), ("C", "002", False),
    ]
    assert [row["errors"] for row in rows] == [[], ["C3 请选择「是」或「否」。"]]


def test_quick_import_resolves_brands_skips_duplicates_and_preserves_qr_drafts(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            charmast = await brand_row(client, "charmast")
            veger = await brand_row(client, "veger")
            charmast_models = f"{BRANDS}/{charmast['id']}/models"
            existing = await create(client, charmast_models, brand_model="001")
            model_path = f"{charmast_models}/{existing['id']}"
            await response_data(await client.patch(
                f"{model_path}/default-basics", json={"basic_info": {"product_name": "Existing battery"}},
                headers={"If-Match": f'"{existing["version"]}"'},
            ))
            base = f"{model_path}/qr-codes"
            old = await response_data(await client.post(base, json={}, headers={"Idempotency-Key": uuid4().hex}), 201)
            results = await preview(client, titled_workbook([
                ("charmast", "001", "是"), ("Charmast", "001", "否"),
                ("veger", "001", "否"), ("charmast", "002", "否"),
            ]))
            assert not results["files"] and results["planned_qr_count"] == results["skipped_duplicates"] == 1
            first, duplicate, alternate, fresh = results["items"]
            assert all(not row["errors"] for row in results["items"])
            assert duplicate["skipped_duplicate"] and first["existing_model_id"] == existing["id"]
            assert first["brand_id"] == charmast["id"] and alternate["brand_id"] == veger["id"]
            assert (await response_data(await client.get(base)))["total"] == 1
            assert [row["row"] for row in results["items"]] == [2, 3, 4, 5]
            payload = selection(first, duplicate, alternate, fresh)
            key = {"Idempotency-Key": uuid4().hex}
            confirmed = await response_data(await client.post(IMPORT, json=payload, headers=key), 201)
            assert confirmed["total"] == 3 and confirmed["created_qrs"] == confirmed["skipped_duplicates"] == 1
            assert await response_data(await client.post(IMPORT, json=payload, headers=key), 201) == confirmed
            existing_row, alternate_row, fresh_row = confirmed["items"]
            assert [row["row"] for row in confirmed["items"]] == [2, 4, 5]
            assert existing_row["reused_model"] and existing_row["model_id"] == existing["id"]
            assert existing_row["qr_url"] != old["url"]
            assert {"qr_id", "qr_url", "qr_token"}.isdisjoint(alternate_row)
            assert {"qr_id", "qr_url", "qr_token"}.isdisjoint(fresh_row)
            all_qrs = await response_data(await client.get(base))
            assert all_qrs["total"] == 2
            assert all(qr["status"] == "draft" for qr in all_qrs["items"])
            assert all(qr["generation_verification"]["qr_version"] >= 8 for qr in all_qrs["items"])
            assert {qr["id"] for qr in all_qrs["items"]} == {old["id"], existing_row["qr_id"]}
            page = await response_data(await client.get(f"{base}/{existing_row['qr_id']}/content"))
            assert not page["basic_info"].get("product_name")
            old_page = await response_data(await client.get(f"{base}/{old['id']}/content"))
            assert old_page["basic_info"]["product_name"] == "Existing battery"

            across_files = await response_data(await client.post(f"{IMPORT}-preview", files=[
                ("files", ("first.xlsx", workbook_bytes(titled_workbook([("charmast", "00012", "否")])))),
                ("files", ("later.xlsx", workbook_bytes(titled_workbook([("Charmast", "00012", "是")])))),
            ]))
            assert across_files["skipped_duplicates"] == 1 and across_files["planned_qr_count"] == 0
            assert [row["skipped_duplicate"] for row in across_files["items"]] == [False, True]
            written = await response_data(await client.post(
                IMPORT, json=selection(*across_files["items"]), headers={"Idempotency-Key": uuid4().hex},
            ), 201)
            assert written["total"] == 1 and written["skipped_duplicates"] == 1 and written["created_qrs"] == 0
            assert written["items"][0]["brand_model"] == "00012"

            unknown = await preview(client, titled_workbook([("未知品牌", "006", "是")]))
            unknown_errors = unknown["items"][0]["errors"]
            assert len(unknown_errors) == 1 and unknown_errors[0].startswith("A2「")
            legacy_workbook = Workbook()
            for row in (("品牌", "charmast"), ("品牌型号", "007"), ("是否生成二维码", "否")):
                legacy_workbook.active.append(row)
            legacy = await preview(client, legacy_workbook)
            legacy_item, = legacy["items"]
            assert legacy_item["column"] == "B" and "row" not in legacy_item
            legacy_selection = selection(legacy_item)
            invalid_location = {"items": [{**legacy_selection["items"][0], "row": 2}]}
            blocked = await client.post(IMPORT, json=invalid_location, headers={"Idempotency-Key": uuid4().hex})
            assert blocked.status_code == 422
            legacy_result = await response_data(await client.post(
                IMPORT, json=legacy_selection, headers={"Idempotency-Key": uuid4().hex},
            ), 201)
            assert legacy_result["items"][0]["column"] == "B"

            concurrent = await preview(client, titled_workbook([("charmast", "003", "是")]))
            payload = selection(*concurrent["items"])
            responses = await asyncio.gather(*(
                client.post(IMPORT, json=payload, headers={"Idempotency-Key": uuid4().hex}) for _ in range(2)
            ))
            left, right = [(await response_data(response, 201))["items"][0] for response in responses]
            assert left["model_id"] == right["model_id"]
            assert left["qr_url"] != right["qr_url"]
            assert {left["reused_model"], right["reused_model"]} == {True, False}

    run(check())


def test_quick_import_rolls_back_models_when_generated_qr_fails(database_dsn, monkeypatch):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            listing = await preview(client, titled_workbook([
                ("charmast", "入库前测试甲", "否"),
                ("charmast", "入库前测试乙", "是"),
            ]))
            payload = selection(*listing["items"])
            headers = {"Idempotency-Key": uuid4().hex}

            def fail_decode(file_format, data, url):
                raise qr_images.QrDecodeError(file_format)

            with monkeypatch.context() as patch:
                patch.setattr(qr_images, "verify_qr", fail_decode)
                failed = await client.post(IMPORT, json=payload, headers=headers)
            assert failed.status_code == 503
            assert failed.json()["code"] == "QR_DECODE_FAILED"
            assert (await response_data(await client.get(models)))["total"] == 0

            saved = await response_data(await client.post(IMPORT, json=payload, headers=headers), 201)
            assert saved["total"] == 2 and saved["created_qrs"] == 1

    run(check())
