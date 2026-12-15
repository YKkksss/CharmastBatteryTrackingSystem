import csv
from contextlib import AsyncExitStack
from functools import partial
from io import BytesIO, StringIO
from uuid import uuid4
from zipfile import ZipFile

import psycopg
from openpyxl import load_workbook

from app.modules.catalog.model_qr_export import build_model_qr_export
from app.modules.catalog.model_qr_publication import MODEL_QR_WITHDRAW, withdraw_model_qr
from app.modules.catalog.qr_images import verify_qr
from app.modules.catalog.qr_links import MODEL_QR_EXPORT_JOB
from app.worker import run_one
from test_batch_links import audit_count, brand_row
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_catalog_operation_permissions import catalog_users
from test_page_permissions_routes import grant_pages
from test_file_library import config
from test_qr_exports import EXPORTS, RUNS
from test_staff_authentication import database_dsn, run


def test_shared_model_qr_list_and_export(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, _), AsyncExitStack() as stack:
            reviewer = await other_admin(client, client._transport, stack, "export-withdraw-reviewer")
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
            target = f"{base}/{ids[0]}"
            version = {"If-Match": '"1"'}
            queued_delete = await client.delete(target, headers=version)
            assert (queued_delete.status_code, queued_delete.json()["code"]) == (409, "MODEL_QR_JOB_IN_PROGRESS")
            assert audit_count(database_dsn, brand["id"], "model_qr_export_request") == 1
            assert audit_count(database_dsn, brand["id"], "model_qr_export") == 0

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

            deleted = await client.delete(target, headers=version)
            assert (deleted.status_code, deleted.json()["code"]) == (409, "MODEL_QR_WITHDRAWAL_REVIEW_REQUIRED")
            withdraw = f"{target}/withdrawal-reviews"
            submitted = await client.post(withdraw, headers=version, json={"reason": "撤下已经导出的测试二维码"})
            assert submitted.status_code == 201, submitted.text
            pending_export = await client.post(EXPORTS, headers={"Idempotency-Key": uuid4().hex}, json=body)
            assert pending_export.status_code == 404, pending_export.text
            decision = await reviewer.post(f"{withdraw}/decision", headers=version, json={
                "decision": "approve", "expected_review_id": submitted.json()["data"]["withdrawal_review_id"],
            })
            assert decision.status_code == 200, decision.text
            with psycopg.connect(database_dsn, autocommit=True) as connection:
                assert run_one(connection, {MODEL_QR_WITHDRAW: partial(withdraw_model_qr, publication_root=tmp_path)})
            obsolete = await client.get(f"{artifact_path}/qr-export.zip")
            assert (obsolete.status_code, obsolete.json()["code"]) == (409, "QR_SELECTION_CHANGED")

    run(check())




def test_operation_grants_control_model_qr_creation_and_download(database_dsn, tmp_path):
    async def check():
        async with catalog_users(database_dsn, config(tmp_path)) as (admin, editor, user_id):
            brand = await brand_row(admin, "charmast")
            model = await create(admin, f"{BRANDS}/{brand['id']}/models", brand_model="独立链接页权限")
            model_url = f"{BRANDS}/{brand['id']}/models/{model['id']}"
            qr_url = f"{model_url}/qr-codes"
            headers = {"Idempotency-Key": uuid4().hex}
            await grant_pages(admin, user_id, ("page.links",))
            assert (await editor.get("/api/v1/model-qr-codes")).status_code == 200
            assert (await editor.get("/api/v1/catalog/content-layout")).status_code == 200
            assert (await editor.get(model_url)).status_code == 200
            assert (await editor.post(qr_url, headers=headers, json={})).status_code == 403

            await grant_pages(admin, user_id, ("page.links",), ("model.qr.create", "model.qr.edit", "qr.export.bulk"))
            response = await editor.post(qr_url, headers=headers, json={})
            assert response.status_code == 201, response.text
            qr = response.json()["data"]
            assert (await editor.get(f"{qr_url}/{qr['id']}/thumbnail")).status_code == 200
            assert (await editor.get(f"{qr_url}/{qr['id']}/content")).status_code == 200
            download_path = f"{qr_url}/{qr['id']}/download/png"
            assert (await editor.get(download_path)).status_code == 403
            export = await editor.post(EXPORTS, headers=headers, json={"selection": {"qr_ids": [qr["id"]]}})
            assert export.status_code == 202, export.text
            job_id = export.json()["data"]["resource_id"]
            with psycopg.connect(database_dsn, autocommit=True) as connection:
                assert run_one(connection, {MODEL_QR_EXPORT_JOB: partial(build_model_qr_export, root=tmp_path, test_only=False)})
            assert (await editor.get(f"{EXPORTS}/{job_id}")).json()["data"]["state"] == "succeeded"
            assert (await editor.get(f"{RUNS}/{job_id}/qr-artifacts/qr-export.zip")).status_code == 200

            await grant_pages(admin, user_id, ("page.links",), ("qr.export.bulk", "qr.export.single"))
            assert (await editor.get("/api/v1/model-qr-codes")).status_code == 200
            assert (await editor.get(download_path)).status_code == 200
            new_export = await editor.post(
                EXPORTS,
                headers={"Idempotency-Key": uuid4().hex},
                json={"selection": {"qr_ids": [qr["id"]]}},
            )
            assert new_export.status_code == 202, new_export.text

    run(check())
