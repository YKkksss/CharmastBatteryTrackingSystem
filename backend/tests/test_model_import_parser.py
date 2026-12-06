import json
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
    main.append([None, "批次/序列号 (Batch/Serial No.)", "不导入的批号"])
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
    assert first["brand_model"] == ""
    assert first["factory_model"] == ""
    assert any("C3" in warning and "A101/销售称呼" in warning for warning in first["warnings"])
    assert first["basic_info"] == {"product_name": "便携电池 / Portable battery", "nominal_energy": "38.5 Wh"}
    assert first["content"]["sections"]["manufacturer"]["fields"]["name"]["value"] == "便携电池厂"
    assert first["content"]["sections"]["representative"]["fields"]["name"]["value"] == "服务公司"
    pending, = first["content"]["custom_sections"]
    assert pending["visible"] is False
    assert pending["fields"][0]["value"] == "保留的原值"
    assert pending["fields"][0]["visible"] is False
    encoded = json.dumps(first, ensure_ascii=False)
    assert "不导入的批号" not in encoded
    assert "不创建的颜色" not in encoded
    assert "https://example.com/do-not-import" not in encoded
    assert "禁止读取" not in encoded
    assert "超出前三列的内容" not in encoded
    assert second["sheet"] == "另一产品"
    assert second["factory_model"] == "0007"
    assert second["brand_model"] == "SALE-07"
    assert second["basic_info"] == {}
    assert second["content"]["sections"]["composition"]["custom"][0]["value"] == "INR1000 / 供应方"
    assert any("C5" in warning and "公式" in warning for warning in second["warnings"])
    for entry in (first, second):
        ContentEdit.model_validate({
            "locale": entry["locale"], "basic_info": entry["basic_info"], "content": entry["content"], "attachments": [],
        })


def test_mismatched_fields_are_kept_out_of_public_sections():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["分组", "字段", "填写值"])
    sheet.append(["安全", "电芯型号及供应商", "Hg（汞） < 0.0005%\nCd（镉） < 0.002%"])
    sheet.append([None, "受限/有害物质名称及浓度", "钴酸锂 15-40%\n石墨 10-30%"])
    sheet.append([None, "临界原材料", "Use water spray or dry powder"])

    result, = parse_model_workbook(workbook_bytes(workbook), "错位资料.xlsx")

    assert result["content"]["sections"] == {}
    pending, = result["content"]["custom_sections"]
    assert pending["visible"] is False
    assert len(pending["fields"]) == 3
    assert all("疑似填入" in warning for warning in result["warnings"])


def test_model_parser_rejects_an_invalid_or_empty_workbook():
    with pytest.raises(ValueError, match="请选择 .xlsx"):
        parse_model_workbook(b"", "旧版.xls")
    with pytest.raises(ValueError, match="无法读取"):
        parse_model_workbook("文字".encode(), "不是工作簿.xlsx")
    with pytest.raises(ValueError, match="没有找到"):
        parse_model_workbook(workbook_bytes(Workbook()), "空模板.xlsx")
