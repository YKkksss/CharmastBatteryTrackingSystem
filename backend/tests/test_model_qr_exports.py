import csv
from functools import partial
from io import BytesIO, StringIO
from uuid import uuid4
from zipfile import ZipFile

import psycopg
from openpyxl import load_workbook

from app.modules.catalog.model_qr_export import build_model_qr_export
from app.modules.catalog.qr_images import verify_qr
from app.modules.catalog.qr_links import MODEL_QR_EXPORT_JOB
from app.worker import run_one
from test_batch_links import brand_row
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_file_library import config
from test_qr_exports import EXPORTS, RUNS
from test_staff_authentication import database_dsn, run


def test_shared_model_qr_list_and_export(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, _):
            brand = await brand_row(client, "charmast")
            model_path = f"{BRANDS}/{brand['id']}/models"
            model = await create(client, model_path, brand_model="新二维码")
            base = f"{model_path}/{model['id']}/qr-codes"

            async def create_qr():
                response = await client.post(base, headers={"Idempotency-Key": uuid4().hex}, json={})
                assert response.status_code == 201, response.text
                return response.json()["data"]

            codes = [await create_qr(), await create_qr()]
            ids = sorted(row["id"] for row in codes)
            all_url = "/api/v1/model-qr-codes"
            options = {"brand_id": brand["id"], "model_id": model["id"], "q": "新二维码", "page_size": 10}

            async def get_shared():
                overall = (await client.get(all_url, params=options)).json()["data"]
                scoped = (await client.get(base, params={"page_size": 10})).json()["data"]
                assert overall == scoped and overall["total"] == 2
                assert {row["id"] for row in overall["items"]} == set(ids)
                return overall["items"]

            assert all(row["export_status"] is None and row["last_verified_at"] is None for row in await get_shared())
            thumbnail = await client.get(f"{base}/{codes[0]['id']}/thumbnail")
            assert thumbnail.status_code == 200 and thumbnail.headers["content-type"] == "image/png"
            assert verify_qr("png", thumbnail.content, codes[0]["url"]) >= 8

            headers = {"Idempotency-Key": uuid4().hex}
            body = {"selection": {"qr_ids": ids}}
            response = await client.post(EXPORTS, headers=headers, json=body)
            assert response.status_code == 202, response.text
            job_id = response.json()["data"]["resource_id"]
            retry = await client.post(EXPORTS, headers=headers, json={"selection": {"qr_ids": list(reversed(ids))}})
            assert retry.json()["data"]["resource_id"] == job_id
            clash = await client.post(EXPORTS, headers=headers, json={"selection": {"qr_ids": ids[:1]}})
            assert (clash.status_code, clash.json()["code"]) == (409, "IDEMPOTENCY_CONFLICT")
            assert all(row["export_status"] == "queued" for row in await get_shared())

            with psycopg.connect(database_dsn, autocommit=True) as connection:
                assert run_one(connection, {MODEL_QR_EXPORT_JOB: partial(build_model_qr_export, root=tmp_path, test_only=False)})

            result = (await client.get(f"{EXPORTS}/{job_id}")).json()["data"]
            assert result["state"] == "succeeded", result
            assert result["qr_ids"] == ids and result["processed"] == result["total"] == 2
            assert all(row["export_status"] == "succeeded" and row["last_verified_at"] for row in await get_shared())
            artifact_path = f"{RUNS}/{job_id}/qr-artifacts"
            download = await client.get(f"{artifact_path}/qr-export.zip")
            assert download.status_code == 200, download.text
            headings = ["品牌", "品牌型号", "二维码", "完整 URL", "PNG 文件", "SVG 文件"]
            with ZipFile(BytesIO(download.content)) as archive:
                manifest_csv = archive.read("manifest.csv")
                manifest_xlsx = archive.read("manifest.xlsx")
                assert (await client.get(f"{artifact_path}/manifest.csv")).content == manifest_csv
                assert (await client.get(f"{artifact_path}/manifest.xlsx")).content == manifest_xlsx
                csv_rows = list(csv.reader(StringIO(manifest_csv.decode("utf-8-sig"))))
                assert csv_rows[0] == headings and len(csv_rows) == 3
                workbook = load_workbook(BytesIO(manifest_xlsx))
                sheet = workbook.active
                assert [cell.value for cell in sheet[1]] == headings
                assert sheet.max_row == len(csv_rows) and sheet.max_column == 6
                images = {(image.anchor._from.row, image.anchor._from.col): image for image in sheet._images}
                assert set(images) == {(1, 2), (2, 2)}
                for row_no, line in enumerate(csv_rows[1:], 2):
                    brand_name, model_name, reference, url, png, svg = line
                    assert (brand_name, model_name, reference) == ("charmast", "新二维码", png)
                    assert url in {code["url"] for code in codes}
                    assert [cell.value for cell in sheet[row_no]] == [brand_name, model_name, None, url, png, svg]
                    assert images[row_no - 1, 2]._data() == archive.read(png)
                    assert verify_qr("png", archive.read(png), url) == verify_qr("svg", archive.read(svg), url)
                workbook.close()

            deleted = await client.delete(f"{base}/{ids[0]}", headers={"If-Match": '"1"'})
            assert deleted.status_code == 200, deleted.text
            obsolete = await client.get(f"{artifact_path}/qr-export.zip")
            assert (obsolete.status_code, obsolete.json()["code"]) == (409, "QR_SELECTION_CHANGED")

    run(check())
