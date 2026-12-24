from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from itertools import groupby
from math import ceil
from unicodedata import east_asian_width

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from app.modules.catalog.product_content import FIELD_NAMES_ZH, LAYOUT
from app.modules.catalog.scan_content_defaults import initial_content_defaults


TITLE = "型号与扫码页资料导入表  ·  V2"
IDENTITY = "型号建档"
EXAMPLES = {
    "heading": "扫码页主标题，例如 Portable Power Bank",
    "page_title": "浏览器标签页标题，例如 A001 | Battery Information",
    "regulation": "例如 Regulation (EU) 2023/1542",
    "subtitle": "例如 Applicable to the EU market",
    "product_name": "电池或产品的公开名称，例如 Portable Power Bank",
    "battery_category": "例如 Portable battery",
    "chemistry": "例如 Lithium-ion",
    "rated_voltage": "含单位，例如 3.7 V",
    "rated_capacity": "含单位，例如 10000 mAh",
    "nominal_energy": "含单位，例如 37 Wh",
    "approximate_weight": "含单位，例如 205 g",
    "manufacture_location": "生产工厂的完整地址，例如 10 Example Road, Shenzhen, China",
    "country_of_origin": "例如 China",
    "manufacture_date": "按 YYYY-MM 或 YYYY-MM-DD 填写，例如 2026-12 或 2026-12-11",
    "address": "完整注册地址，包含城市和国家或地区",
    "postal_code": "保留前导零，例如 00100",
    "website": "完整 HTTPS 地址，例如 https://example.org",
    "email": "例如 contact@example.org",
    "phone": "包含国家或地区区号，例如 +49 30 123456",
    "contact": "例如 Alex Smith",
    "image_caption": "填写图片说明，图片请在扫码页编辑器中关联。",
    "description": "按实际资料填写，例如 Lithium-ion cell",
    "instructions": "填写适用的操作和注意事项。",
    "proportion": "例如 12.5%",
    "statement": "填写完整声明内容，可在单元格内换行。",
    "reference": "例如 DOC-A001-01",
    "date": "签发日期，例如 2026-12-01",
    "version": "例如 V1.0",
    "signatory": "例如 Alex Smith",
    "url": "填写完整 HTTPS 链接，例如 https://example.org/report.pdf",
}


@dataclass(frozen=True)
class ImportField:
    module: str
    label: str
    section: str
    kind: str
    key: str
    hint: str
    default: str = ""
    group: str = ""

    @property
    def required(self):
        return self.kind == "identity" and self.key in {"brand_hint", "brand_model"}


def workbook_fields():
    yield ImportField(IDENTITY, "品牌", "", "identity", "brand_hint", "系统中已存在的品牌名称或代码，例如 charmast")
    yield ImportField(IDENTITY, "品牌型号", "", "identity", "brand_model", "填写对外型号，例如 A001；稳定标识由系统分配。")
    yield ImportField(IDENTITY, "工厂型号", "", "identity", "factory_model", "仅供内部识别，不在扫码页展示。例如 F-001")
    chinese = initial_content_defaults()
    english = initial_content_defaults("en")
    for section in LAYOUT:
        key = section["key"]
        presets = chinese.get(key, {})
        name = presets.get("title", section["zh"])
        module = {"summary": "摘要信息", "basic": "01 基础信息", "declaration": "11 相关合规文件",
                  "reports": "11 相关合规文件"}.get(key, f'{section["number"]} {name}')
        if key not in {"summary", "reports"}:
            title = english.get(key, {}).get("title", section["en"])
            yield ImportField(module, "标题", key, "title", "", "栏目标题，默认随资料语言和品牌模板调整。", title)
        if key == "basic":
            for field, label in FIELD_NAMES_ZH.items():
                yield ImportField(module, label, key, "basic", field, EXAMPLES[field])
        for field in section["fields"]:
            field_key = field["key"]
            if key == "basic" and field_key == "manufacture_date":
                continue
            default = presets.get("field_values", {}).get(field_key, "")
            hint = EXAMPLES.get(field_key, f'按产品资料填写{field["zh"]}。')
            yield ImportField(module, field["zh"], key, "field", field_key, hint, default)
        for item, value in zip(presets.get("items", []), english.get(key, {}).get("items", []), strict=True):
            hint = "可按实际产品修改。" if item["visible"] else "默认不展示，可在扫码页编辑器中启用。"
            yield ImportField(module, item["label"], key, "preset", item["id"], hint, value["value"])
        for group in section["groups"]:
            for field in group["fields"]:
                label = f'{group["zh"]} · {field["zh"]}'
                hint = EXAMPLES.get(field["key"], f'填写{group["zh"]}的{field["zh"]}。')
                yield ImportField(module, label, key, "group", field["key"], hint + " 多条时各列按行对应。", group=group["key"])


FIELDS = tuple(workbook_fields())


def line_count(text, width):
    return sum(max(1, ceil(sum(2 if east_asian_width(c) in "WF" else 1 for c in line) / width))
               for line in text.split("\n"))


@lru_cache(maxsize=1)
def import_workbook() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "型号资料"
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = "C4"
    sheet.sheet_view.zoomScale = 85
    for letter, width in zip("ABCDE", (24, 32, 55, 52, 14), strict=True):
        sheet.column_dimensions[letter].width = width
    edge = Side(style="thin", color="D6E2EB")

    def style(cell, bg, fg, *, bold=False, center=False, size=11):
        cell.font = Font(name="Microsoft YaHei", size=size, bold=bold, color=fg)
        cell.fill = PatternFill("solid", fgColor=bg)
        cell.alignment = Alignment(horizontal="center" if center else "left", vertical="center",
                                   wrap_text=True, indent=0 if center else 1)
        cell.border = Border(bottom=edge, right=edge)

    for number, text in enumerate((TITLE, "每张工作表填写一个型号，只修改 C 列。浅黄为必填，浅绿为共用预填值。"
                                  "预填值不改或清空时沿用品牌模板；勾选生成二维码后才会导入扫码页资料。"), 1):
        sheet.merge_cells(start_row=number, end_row=number, start_column=1, end_column=5)
        sheet.row_dimensions[number].height = 38
        style(sheet.cell(number, 1, text), "163957" if number == 1 else "E6F2FA",
              "FFFFFF" if number == 1 else "26485E", bold=number == 1, size=15 if number == 1 else 11)
    for col, text in enumerate(("分组", "字段", "填写值", "填写口径与示例", "是否必填"), 1):
        style(sheet.cell(3, col, text), "166866", "FFFFFF", bold=True, center=True)
    sheet.row_dimensions[3].height = 32
    row = 4
    for index, (module, fields) in enumerate(groupby(FIELDS, lambda field: field.module)):
        start = row
        for field in fields:
            hint = ("已预填，可跳过。" if field.default else "") + field.hint
            background = "F6F9FC" if row % 2 else "FFFFFF"
            style(sheet.cell(row, 2, field.label), background, "203D52")
            cell = sheet.cell(row, 3, field.default or None)
            cell.number_format = "@"
            style(cell, "FFF2C9" if field.required else "E5F6EF" if field.default else "EFF6FF",
                  "16664F" if field.default else "174D99")
            style(sheet.cell(row, 4, hint), background, "485F72", size=10)
            style(sheet.cell(row, 5, "必填" if field.required else "选填"), background,
                  "AB451C" if field.required else "546B7D", center=True, bold=field.required)
            lines = max(line_count(field.label, 25), line_count(field.default, 44), line_count(hint, 44))
            sheet.row_dimensions[row].height = max(34, 19 * lines + 12)
            row += 1
        sheet.merge_cells(start_row=start, end_row=row - 1, start_column=1, end_column=1)
        style(sheet.cell(start, 1, module), "DCEAF6" if index % 2 else "DDF2F0", "15465F", bold=True, center=True)
    sheet.print_title_rows = "1:3"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()
