import json
from datetime import datetime
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.modules.catalog.model_import_parser import parse_model_workbook
from app.modules.catalog.product_templates import ContentEdit


def workbook_bytes(workbook: Workbook) -> bytes:
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_excel_model_import_maps_only_the_first_three_columns():
    workbook = Workbook()
    main = workbook.active
    main.title = "产品页"
    main.append(["品牌：VEGER"])
    main.append(["分组", "字段（中/英）", "填写值", "说明", "示例", "品牌型号", "工厂型号"])
    main.append(["产品信息", "内部型号 (Model)", "A101/销售称呼", None, None, "禁止读取", "禁止读取"])
    main.append([None, "商品名称 (Product Name)", "便携电池\nPortable battery"])
    main.append([None, "额定能量 (Rated Energy, Wh)", 38.5])
    main.append([None, "批次/序列号 (Batch/Serial No.)", "0007-Ab"])
    main.append(["制造商", "制造商名称 (Manufacturer Name)", "便携电池厂"])
    main.append(["欧盟授权代表", "名称  Name)", "服务公司"])
    main.append([None, "自定义字段 (Custom field)", "保留的原值"])
    main.append([None, "颜色", "不创建的颜色"])
    main.append([None, "二维码链接", "https://example.com/do-not-import"])
    main["G2500"] = "超出前三列的内容"

    sheet = workbook.create_sheet("另一产品")
    sheet.append(["分组", "字段", "填写值"])
    sheet.append(["产品信息", "工厂型号", 7])
    sheet["C2"].number_format = "0000"
    sheet.append([None, "品牌型号／Brand Model", "SALE-07"])
    sheet.append([None, "电芯型号及供应商 (Cell Model & Supplier)", "INR1000 / 供应方"])
    sheet.append([None, "商品名称 (Product Name)", "=CONCAT(A3,B3)"])
    workbook.create_sheet("填写说明").append(["请输入对应资料"])

    first, second = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")

    assert first["filename"] == "产品.xlsx"
    assert first["row"] == 3
    assert first["brand_hint"] == "VEGER"
    assert first["brand_model"] == "A101/销售称呼"
    assert first["factory_model"] == ""
    assert all("C3" not in warning for warning in first["warnings"])
    assert first["basic_info"] == {"product_name": "便携电池 / Portable battery", "nominal_energy": "38.5 Wh"}
    assert first["content"]["sections"]["manufacturer"]["fields"]["name"]["value"] == "便携电池厂"
    assert first["content"]["sections"]["representative"]["fields"]["name"]["value"] == "服务公司"
    pending, = first["content"]["custom_sections"]
    assert pending["visible"] is False
    assert pending["fields"][0]["value"] == "保留的原值"
    assert pending["fields"][0]["visible"] is False
    encoded = json.dumps(first, ensure_ascii=False)
    assert first["batch_number"] == "0007-Ab"
    assert first["color_names"] == []
    assert "0007-Ab" not in json.dumps(first["content"])
    assert "不创建的颜色" not in encoded
    assert "https://example.com/do-not-import" not in encoded
    assert "禁止读取" not in encoded
    assert "超出前三列的内容" not in encoded
    assert second["sheet"] == "另一产品"
    assert second["factory_model"] == "0007"
    assert second["brand_model"] == "SALE-07"
    assert second["basic_info"] == {}
    assert second["content"]["sections"]["composition"]["custom"][0]["value"] == "INR1000 / 供应方"
    assert any("C5" in error and "公式" in error for error in second["errors"])
    assert any("C9" in warning and "系统字段" in warning for warning in first["warnings"])
    assert not any("C9" in error for error in first["errors"])
    for entry in (first, second):
        ContentEdit.model_validate({
            "locale": entry["locale"], "basic_info": entry["basic_info"], "content": entry["content"], "attachments": [],
        })


def test_recognized_fields_keep_values_for_review_without_guessing_content():
    workbook = product_sheet()
    sheet = workbook.active
    for label, value in (
        ("电芯型号及供应商", "Hg（汞） < 0.0005%\nCd（镉） < 0.002%"),
        ("受限/有害物质名称及浓度", "钴酸锂 15-40%\n石墨 10-30%"),
        ("临界原材料", "Use water spray or dry powder"),
        ("灭火介质/火灾类别", "先空置"),
        ("回收料含量 (Recycled Content, %)", "BCTC2511320454B"),
        ("UN38.3 报告编号", "UN38.3-2026-001"),
        ("符合性声明编号", "DOC-2026-001"),
        ("分类回收标识", "待定"),
        ("额定容量", 5000),
    ):
        sheet.append(["产品资料", label, value])

    result, = parse_model_workbook(workbook_bytes(workbook), "错位资料.xlsx")

    assert result["errors"] == [] and result["warnings"] == []
    sections = result["content"]["sections"]
    assert [field["value"] for field in sections["composition"]["custom"]] == [sheet["C12"].value, sheet["C16"].value]
    assert sections["substances"]["fields"]["statement"]["value"] == sheet["C13"].value
    assert sections["composition"]["fields"]["description"]["value"] == sheet["C14"].value
    assert sections["extinguishing"]["fields"]["instructions"]["value"] == sheet["C15"].value
    assert sections["reports"]["custom"][0]["value"] == sheet["C17"].value
    assert sections["declaration"]["fields"]["reference"]["value"] == sheet["C18"].value
    assert sections["waste"]["custom"][0]["value"] == sheet["C19"].value
    assert result["basic_info"]["rated_capacity"] == "5000"
    assert result["review_fields"] == [
        {"cell": f"C{i}", "label": sheet[f"B{i}"].value, "value": sheet[f"C{i}"].value}
        for i in range(12, 18)
    ]


def test_import_reports_location_for_each_bad_cell_and_reads_batch_data():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["分组", "字段", "填写值"])
    sheet.append(["基本标识", "内部型号", "PB123"])
    sheet.append(["制造商", "联系邮箱", "bad-email"])
    sheet.append([None, "官网网址", "https://invalid domain.example"])
    sheet.append([None, "制造商名称", "=A5"])
    sheet.append([None, None, "孤立的值"])
    sheet.append(["基本标识", "生产日期", "2026-12"])
    sheet.append([None, "批次/序列号", "A001"])
    sheet.append([None, "QR 码数据载体链接", "https://example.org"])
    sheet.append(["品牌", "内部名称", "veger"])
    sheet.append(["基本标识", "产地", "深圳"])
    sheet.append([None, "商品名称", "电池"])
    sheet.append([None, "电池类别", "Portable"])
    row, = parse_model_workbook(workbook_bytes(workbook), "示例.xlsx")
    assert [message.split("「")[0].split()[0] for message in row["errors"]] == ["C5", "B6"]
    assert any(all(text in warning for text in ("C9", "不导入", "历史链接请单独登记")) for warning in row["warnings"])
    assert row["content"]["sections"]["manufacturer"]["fields"] == {"email": {"value": "bad-email", "visible": True}}
    pending, = row["content"]["custom_sections"]
    assert not pending["visible"] and pending["fields"][0]["value"] == "https://invalid domain.example"
    assert row["batch_number"] == "A001"
    assert row["manufacture_month"] == "2026-12"


def product_sheet():
    workbook = Workbook()
    sheet = workbook.active
    for row in (
        ["分组", "字段", "填写值"],
        ["品牌 (Brand)", "内部名称(Name)", "VEGER"],
        ["基本标识", "内部型号 (Model)", "PB123"],
        [None, "工厂型号（工厂标识 / Factory Model）", None],
        [None, "电池类别 (Battery Category)", "Portable"],
        [None, "商品名称 (Product Name)", "便携电池"],
        [None, "批次/序列号 (Batch/Serial No.)", 17],
        [None, "产地 (Place of Manufacture)", "深圳"],
        [None, "生产日期 (Date of Manufacture)", "2026-12"],
        [None, "本批次生产颜色 (Production Colors)", None],
        ["制造商", "制造商名称", None],
    ):
        sheet.append(row)
    sheet["C7"].number_format = "00000"
    return workbook


def test_optional_colors_are_split_in_sheet_order_without_affecting_batch_number():
    workbook = product_sheet()
    row, = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")
    assert not row["errors"] and not row["warnings"]
    assert row["factory_model"] == "" and row["color_names"] == []
    assert row["batch_number"] == "00017"
    workbook.active["C10"] = " 黑色 / 白色/蓝色 "
    workbook.active["C7"] = "00Ab/03"
    row, = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")
    assert not row["errors"] and not row["warnings"]
    assert row["color_names"] == ["黑色", "白色", "蓝色"]
    assert row["batch_number"] == "00Ab/03"
    assert row["content"] == {"sections": {}}


@pytest.mark.parametrize("label", ["本批次生产颜色 (Batch Colors)", "Batch Colors", "Production Colors", "Batch Colours"])
def test_colors_are_cleaned_and_deduplicated_by_normalized_name(label):
    workbook = product_sheet()
    workbook.active["B10"] = label
    workbook.active["C10"] = " 黑色／白色、、蓝色 / 黑色 / NAVY / ｎａｖｙ /"
    row, = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")
    assert row["errors"] == []
    assert row["color_names"] == ["黑色", "白色", "蓝色", "NAVY"]
    warning, = row["warnings"]
    assert "C10" in warning and "4 个颜色" in warning


@pytest.mark.parametrize("missing", [("C7",), ("C9",), ("C7", "C9")])
def test_batch_identity_is_required_only_when_colors_are_filled(missing):
    workbook = product_sheet()
    for cell in missing:
        workbook.active[cell] = None
    row, = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")
    assert row["errors"] == []
    workbook.active["C10"] = "蓝色"
    row, = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")
    assert [error.split()[0] for error in row["errors"]] == list(missing)


def test_review_fields_keep_the_six_recognized_values_in_sheet_order():
    workbook = product_sheet()
    sheet = workbook.active
    fields = [
        ("电芯型号及供应商", "TY 1066280"),
        ("受限/有害物质名称及浓度", "Hg ≤0.0005%\nPb ≤0.01%"),
        ("临界原材料", "石墨 10-30%"),
        ("灭火介质/火灾类别", "Use water spray"),
        ("回收料含量", "10%"),
        ("UN38.3 报告编号 (UN38.3 Report No.)", "BCTC2511320454B"),
    ]
    for label, value in fields:
        sheet.append([None, label, value])
    row, = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")
    assert row["errors"] == []
    assert row["review_fields"] == [
        {"cell": f"C{i}", "label": label, "value": value} for i, (label, value) in enumerate(fields, 12)
    ]


def test_required_excel_values_follow_field_names_and_cells():
    workbook = product_sheet()
    sheet = workbook.active
    for number in [2, 3, 5, 6, 7, 8, 9]:
        sheet[f"C{number}"] = None
    row, = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")
    assert [message.split()[0] for message in row["errors"]] == ["C2", "C3", "C5", "C6", "C8"]
    sheet["C10"] = "黑色"
    row, = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")
    assert len(row["errors"]) == 7
    assert {message.split()[0] for message in row["errors"]} == {"C2", "C3", "C5", "C6", "C7", "C8", "C9"}
    sheet.delete_rows(9)
    row, = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")
    assert "请填写生产日期。" in row["errors"]


@pytest.mark.parametrize("value", ["2026/2", "2026.02.28", "2026年2月", "2026年2月5日", 202602, datetime(2026, 2, 28, 10, 15)])
def test_manufacture_month_handles_common_excel_dates(value):
    workbook = product_sheet()
    workbook.active["C9"] = value
    row, = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")
    assert row["manufacture_month"] == "2026-02"
    assert row["errors"] == []


@pytest.mark.parametrize(("cell", "value", "reason"), [
    ("C9", "2026-02-29", "有效的生产日期"),
    ("C9", "2026-13", "有效的生产日期"),
    ("C9", "批号内已包含", "有效的生产日期"),
    ("C7", "X" * 121, "单行批号"),
    ("C10", " / ／ 、/", "不能只填分隔符"),
    ("C10", "黑色,白色", "分隔"),
    ("C10", "黑色；白色", "分隔"),
    ("C10", "黑色\n白色", "分隔"),
    ("C10", "红" * 121, "单行文字"),
    ("C10", "/".join(map(str, range(101))), "最多填写"),
])
def test_invalid_batch_fields_block_import_at_the_offending_cell(cell, value, reason):
    workbook = product_sheet()
    workbook.active["C10"] = "黑色"
    workbook.active[cell] = value
    row, = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")
    error, = row["errors"]
    assert error.startswith(cell) and reason in error


def test_optional_unusable_batch_fields_stay_in_the_draft_without_blocking_model_import():
    workbook = product_sheet()
    workbook.active["C7"] = "A\n001"
    workbook.active["C9"] = "C8单元格已包含"
    row, = parse_model_workbook(workbook_bytes(workbook), "产品.xlsx")
    assert not row["errors"] and not row["batch_number"] and not row["manufacture_month"]
    pending, = row["content"]["custom_sections"]
    assert not pending["visible"]
    assert {field["value"] for field in pending["fields"]} == {"A\n001", "C8单元格已包含"}
    assert all(any(cell in warning for warning in row["warnings"]) for cell in ("C7", "C9"))


def test_model_parser_rejects_an_invalid_or_empty_workbook():
    with pytest.raises(ValueError, match="请选择 .xlsx"):
        parse_model_workbook(b"", "旧版.xls")
    with pytest.raises(ValueError, match="无法读取"):
        parse_model_workbook("文字".encode(), "不是工作簿.xlsx")
    with pytest.raises(ValueError, match="没有找到"):
        parse_model_workbook(workbook_bytes(Workbook()), "空模板.xlsx")


def test_product_sheet_with_damaged_header_cannot_be_silently_skipped():
    workbook = Workbook()
    workbook.active.append(["分组", "字段", "填写值"])
    workbook.active.append(["基本标识", "内部型号", "A123"])
    sheet = workbook.create_sheet("第二款")
    sheet.append(["分组", "字段", None])
    sheet.append(["基本标识", "内部型号", "A124"])
    with pytest.raises(ValueError, match="第二款.*A1:C1.*表头"):
        parse_model_workbook(workbook_bytes(workbook), "多款.xlsx")
