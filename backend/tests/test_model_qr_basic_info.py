from datetime import datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.catalog.model_qr_copy import NamedQr, RenameQr
from test_batch_links import brand_row
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_staff_authentication import database_dsn, run


@pytest.mark.parametrize("invalid", [
    {"requested_quantity": value} for value in (0, -1, 2147483648, True, 1.5, "1")
] + [
    {field: value} for field in ("po_number", "sn_code") for value in (123, "a" * 129, "a\nb")
])
def test_basic_info_rejects_invalid_create_and_edit_values(invalid):
    with pytest.raises(ValidationError):
        NamedQr.model_validate({"qr_name": "首批", **invalid})
    with pytest.raises(ValidationError):
        RenameQr.model_validate({"qr_name": "首批", "previous_name": "首批", "basic_version": 1, **invalid})


def test_qr_basic_info_tracks_the_code_but_not_the_scan_page(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            model = await create(client, models, brand_model="A001")
            collection = f"{models}/{model['id']}/qr-codes"
            headers = {"Idempotency-Key": uuid4().hex}
            body = {"qr_name": "首批", "requested_quantity": 1, "po_number": " 00042 ", "sn_code": " 0001-AA "}
            created = await client.post(collection, headers=headers, json=body)
            assert created.status_code == 201, created.text
            first = created.json()["data"]
            assert datetime.fromisoformat(first["created_at"]).tzinfo is not None
            assert first["basic_version"] == 1
            assert (first["requested_quantity"], first["po_number"], first["sn_code"]) == (1, "00042", "0001-AA")
            item = f"{collection}/{first['id']}"
            repeated = await client.post(collection, headers=headers, json=body)
            assert repeated.status_code == 200 and repeated.json()["data"]["id"] == first["id"]
            for change in ({"requested_quantity": 2}, {"po_number": "009"}, {"sn_code": "002"}):
                conflict = await client.post(collection, headers=headers, json={**body, **change})
                assert (conflict.status_code, conflict.json()["code"]) == (409, "IDEMPOTENCY_CONFLICT")

            async def assert_lists(name, quantity, po, sn, version):
                for path in (collection, "/api/v1/model-qr-codes"):
                    rows = (await client.get(path)).json()["data"]["items"]
                    assert len(rows) == 1
                    row = rows[0]
                    assert (row["qr_name"], row["basic_version"]) == (name, version)
                    assert (row["requested_quantity"], row["po_number"], row["sn_code"]) == (quantity, po, sn)
                    assert datetime.fromisoformat(row["created_at"]) == datetime.fromisoformat(first["created_at"])
                    for field in ("id", "url", "token", "model_id", "version", "generation_verification"):
                        assert row[field] == first[field]

            async def image_and_draft():
                images = []
                for kind in ("png", "svg"):
                    response = await client.get(f"{item}/download/{kind}")
                    assert response.status_code == 200 and response.content
                    images.append(response.content)
                page = await client.get(item + "/content")
                assert page.status_code == 200
                return images, page.headers["etag"], page.json()["data"]["content"]

            await assert_lists("首批", 1, "00042", "0001-AA", 1)
            original = await image_and_draft()
            edit = {"previous_name": "首批", "qr_name": "首批", "requested_quantity": 2147483647}
            assert (await client.patch(item + "/name", json=edit)).status_code == 422
            saved = await client.patch(item + "/name", json={**edit, "basic_version": 1})
            assert saved.status_code == 200, saved.text
            assert saved.json()["data"]["basic_version"] == 2
            stale = await client.patch(item + "/name", json={**edit, "basic_version": 1, "sn_code": "不可覆盖"})
            assert (stale.status_code, stale.json()["code"]) == (409, "QR_BASIC_INFO_CHANGED")
            await assert_lists("首批", 2147483647, "00042", "0001-AA", 2)
            legacy = await client.patch(item + "/name", json={"previous_name": "首批", "qr_name": "第二批"})
            assert legacy.status_code == 200, legacy.text
            await assert_lists("第二批", 2147483647, "00042", "0001-AA", 3)
            values = {"previous_name": "第二批", "qr_name": "新标识", "basic_version": 3,
                      "requested_quantity": 120, "po_number": " 00123 ", "sn_code": " 0009 "}
            saved = await client.patch(item + "/name", json=values)
            assert saved.status_code == 200, saved.text
            await assert_lists("新标识", 120, "00123", "0009", 4)
            cleared = await client.patch(item + "/name", json={
                **values, "previous_name": "新标识", "basic_version": 4,
                "requested_quantity": None, "po_number": "   ", "sn_code": None,
            })
            assert cleared.status_code == 200, cleared.text
            await assert_lists("新标识", None, None, None, 5)
            assert await image_and_draft() == original
            second = await client.post(collection, headers={"Idempotency-Key": uuid4().hex}, json={"qr_name": "不填选填信息"})
            assert second.status_code == 201, second.text
            assert all(second.json()["data"][field] is None for field in ("requested_quantity", "po_number", "sn_code"))

    run(check())
