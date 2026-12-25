from io import BytesIO

import pytest
from openpyxl import Workbook

from app.errors import ApiError
from app.modules.catalog.model_qr_batch import parse_rows, template_bytes


def workbook(rows, headers=None):
    book = Workbook()
    sheet = book.active
    sheet.append(headers or ["二维码标识", "申请数量", "PO号", "S/N码", "扫码页数据来源", "备注说明"])
    for row in rows:
        sheet.append(row)
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def test_template_contains_horizontal_headers_and_note():
    assert template_bytes()
    with pytest.raises(ApiError) as error:
        parse_rows(template_bytes())
    assert error.value.code == "INVALID_MODEL_QR_BATCH_EMPTY"


def test_parse_batch_rows_ignores_notes_and_validates_optional_fields():
    rows = parse_rows(workbook([
        ["二维码 1", 12, "PO-01", "SN-01", "", "这列不参与校验"],
        ["二维码 2", None, None, None, "二维码 1", ""],
    ]))
    assert [row["body"].qr_name for row in rows] == ["二维码 1", "二维码 2"]
    assert rows[0]["body"].requested_quantity == 12
    assert rows[1]["source_name"] == "二维码 1"


def test_parse_batch_rows_rejects_invalid_header():
    with pytest.raises(ApiError) as error:
        parse_rows(workbook([["二维码 1", 1, None, None, None, None]], ["错误标题", "申请数量", "PO号", "S/N码", "扫码页数据来源", "备注说明"]))
    assert error.value.code == "INVALID_MODEL_QR_BATCH_HEADER"
