import asyncio
from pathlib import Path
from uuid import uuid4

from openpyxl import load_workbook

from app.modules.catalog.model_import_parser import parse_model_workbook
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
    for column, record in enumerate(records, start=2):
        for row, value in enumerate(record, start=1):
            workbook.active.cell(row, column, value)
    return workbook


async def preview(client, workbook):
    return await response_data(await client.post(
        f"{IMPORT}-preview", files={"files": ("型号.xlsx", workbook_bytes(workbook))},
    ))


def selection(*rows):
    keys = ("filename", "sheet", "column", "brand_hint", "brand_model", "brand_id", "generate_qr")
    return {"items": [{key: row[key] for key in keys} for row in rows]}


def test_quick_template_reads_formatted_columns_and_reports_invalid_values():
    workbook = titled_workbook([("charmast", "00012", "是"), ("veger", "002", "错误")])
    for row, value in enumerate(("charmast", "003", "否"), start=1):
        workbook.active[f"GS{row}"] = value
    workbook.active["B4"] = "=1+2"
    rows = parse_model_workbook(workbook_bytes(workbook), "快速建档.xlsx", quick_import=True)
    assert [(row["column"], row["brand_model"], row["generate_qr"]) for row in rows] == [
        ("B", "00012", True), ("C", "002", False), ("GS", "003", False),
    ]
    assert rows[0]["errors"] == rows[2]["errors"] == []
    assert rows[1]["errors"] == ["C3 请选择「是」或「否」。"]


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
            payload = selection(first, duplicate, alternate, fresh)
            key = {"Idempotency-Key": uuid4().hex}
            confirmed = await response_data(await client.post(IMPORT, json=payload, headers=key), 201)
            assert confirmed["total"] == 3 and confirmed["created_qrs"] == confirmed["skipped_duplicates"] == 1
            assert await response_data(await client.post(IMPORT, json=payload, headers=key), 201) == confirmed
            existing_row, alternate_row, fresh_row = confirmed["items"]
            assert existing_row["reused_model"] and existing_row["model_id"] == existing["id"]
            assert existing_row["qr_url"] != old["url"]
            assert {"qr_id", "qr_url", "qr_token"}.isdisjoint(alternate_row)
            assert {"qr_id", "qr_url", "qr_token"}.isdisjoint(fresh_row)
            all_qrs = await response_data(await client.get(base))
            assert all_qrs["total"] == 2
            assert all(qr["status"] == "draft" for qr in all_qrs["items"])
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
