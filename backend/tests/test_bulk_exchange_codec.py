from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import Workbook, load_workbook

from app.errors import ApiError
from app.modules.catalog.bulk_exchange_codec import (
    BATCH_COLUMNS, MAX_EXCHANGE_ROWS, exchange_template, read_exchange, write_exchange,
)


@pytest.mark.parametrize("file_format", ["csv", "xlsx"])
def test_bulk_exchange_accepts_five_thousand_rows_and_keeps_batch_numbers(file_format):
    batches = [
        {
            "brand": "charmast", "model_key": "demo", "color_key": "blue",
            "manufacture_month": "2026-01", "batch_code": f"{index:06}", "usage_class": "test",
        }
        for index in range(MAX_EXCHANGE_ROWS)
    ]
    content = write_exchange({"batches": batches}, "batches", file_format)
    imported = read_exchange(content, "batches", file_format)["batches"]
    assert len(imported) == MAX_EXCHANGE_ROWS
    assert imported[0]["batch_code"] == "000000"
    assert imported[-1]["source_row"] == MAX_EXCHANGE_ROWS + 1
    assert imported[-1]["batch_code"] == "004999"


@pytest.mark.parametrize("file_format", ["csv", "xlsx"])
def test_single_table_export_keeps_record_version_and_batch_color_relationships(file_format):
    key = "12345678-1234-1123-1234-123456789012"
    model = {"brand_model": "0005", "id": key, "version": "4", "status": "active"}
    batch = {"model_key": "demo", "batch_code": "0081", "id": key, "version": "7",
             "status": "draft", "color_keys": ["blue", "black"]}

    model_export = write_exchange({"models": [model]}, "products", file_format)
    model_rows = read_exchange(model_export, "products", file_format)["models"]
    assert all(model_rows[0][field] == value for field, value in model.items())

    batch_export = write_exchange({"batches": [batch]}, "batches", file_format)
    batch_rows = read_exchange(batch_export, "batches", file_format)["batches"]
    assert all(batch_rows[0][field] == value for field, value in batch.items())

    example = read_exchange(exchange_template("products", file_format, example=True), "products", file_format)
    assert "id" not in example["models"][0]


@pytest.mark.parametrize("file_format", ["csv", "xlsx"])
def test_full_exchange_retains_native_values_long_content_and_literal_prefixes(file_format):
    model = {
        "brand": "charmast", "brand_model": "-0005", "model_key": "'@demo",
        "content": {"name": '带有逗号、引号"和\n换行的资料' * 2000,
                    "settings": [None, False, 0, "", {"order": ["b", "a"]}]},
    }
    code = {"brand": "charmast", "model_key": "'@demo", "content": None}
    content = write_exchange({"models": [model], "qr_pages": [code]}, "full", file_format)
    tables = read_exchange(content, "full", file_format)
    assert all(tables["models"][0][field] == value for field, value in model.items())
    assert tables["qr_pages"][0]["content"] is None
    if file_format == "csv":
        with ZipFile(BytesIO(content)) as archive:
            assert "manifest.json" in archive.namelist()
            assert "'-0005" in archive.read("models.csv").decode("utf-8-sig")
            assert "PAYLOAD:" in archive.read("models.csv").decode("utf-8-sig")
    else:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=False)
        try:
            cell = workbook["models"]["B2"]
            assert cell.data_type == "s"
            assert cell.value == "-0005"
        finally:
            workbook.close()


def test_csv_source_rows_count_multiline_records_and_report_extra_columns():
    content = b'brand,brand_model,model_key\r\ncharmast,"Line 1\nLine 2",a\r\ncharmast,Demo,b,extra'
    imported = read_exchange(content, "products", "csv")["models"]
    assert [row["source_row"] for row in imported] == [2, 4]
    assert imported[0]["brand_model"] == "Line 1\nLine 2"
    assert imported[1]["source_issues"][0]["code"] == "UNEXPECTED_COLUMNS"


def test_workbook_formula_records_the_source_field_without_losing_other_rows():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(BATCH_COLUMNS)
    sheet.append(("charmast", "demo", "blue", "2026-01", "=1+2", "test"))
    sheet.append(("charmast", "demo", "blue", "2026-02", "0002", "test"))
    content = BytesIO()
    workbook.save(content)
    workbook.close()
    rows = read_exchange(content.getvalue(), "batches", "xlsx")["batches"]
    assert rows[0]["source_issues"][0]["field"] == "batch_code"
    assert rows[1]["batch_code"] == "0002"


def test_exported_empty_template_is_readable_but_a_duplicate_column_is_rejected():
    assert read_exchange(exchange_template("products", "xlsx"), "products", "xlsx") == {"models": []}
    with pytest.raises(ApiError) as caught:
        read_exchange(b"brand,brand_model,brand_model\r\n", "products", "csv")
    assert caught.value.code == "BULK_EXCHANGE_INVALID"
