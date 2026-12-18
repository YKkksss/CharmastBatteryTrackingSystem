import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from io import BytesIO
from itertools import zip_longest
from pathlib import PurePosixPath
from unicodedata import category, normalize
from urllib.parse import urlsplit
from uuid import uuid4
from xml.etree.ElementTree import ParseError
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException
from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import TypeAdapter, ValidationError

from app.modules.catalog.entry_schemas import EntryText
from app.modules.catalog.model_import_workbook import FIELDS, TITLE
from app.modules.catalog.product_content import ContentForm, secure_url
from app.modules.catalog.scan_content_defaults import initial_content_defaults


MAX_WORKBOOK_BYTES = 10 * 1024 * 1024
MAX_EXPANDED_BYTES = 50 * 1024 * 1024
MAX_ENTRIES = 1000
MAX_SHEETS = 200
MAX_SHEET_ROWS = 2_000
WORKSHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
IMPORT_CELL = re.compile(r"[ABC]([1-9][0-9]*)")
BULK_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")
CJK = re.compile(r"[\u3400-\u9fff]")
NUMERIC = re.compile(r"[+-]?\d+(?:\.\d+)?")
EMAIL = re.compile(r"[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+")
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}", re.I)

BASIC_FIELDS = {
    "product_name": ("商品名称", "产品名称", "电池名称", "product name", "battery name"),
    "battery_category": ("电池类别", "battery category"),
    "chemistry": ("电化学体系", "化学体系", "electrochemical composition", "chemistry"),
    "manufacture_location": ("产地", "制造地点", "place of factory", "place of manufacture", "manufacturing location"),
    "country_of_origin": ("原产国", "country of origin"),
    "rated_voltage": ("标称电压", "额定电压", "nominal voltage", "rated voltage"),
    "rated_capacity": ("额定容量", "标称容量", "nominal capacity", "rated capacity"),
    "nominal_energy": ("额定能量", "标称能量", "rated energy", "nominal energy"),
    "approximate_weight": ("电池质量", "近似重量", "mass", "approximate weight"),
}
CONTACT_FIELDS = {
    "name": ("制造商名称", "进口商名称", "名称", "名称 name)", "manufacturer name", "importer name", "name"),
    "address": ("制造商注册地址", "进口商注册地址", "注册地址", "邮政地址", "地址", "postal address",
                "manufacturer address", "importer address", "address"),
    "email": ("联系邮箱", "电子邮件", "邮箱", "email"),
    "website": ("官网网址", "网址", "网站", "website"),
    "phone": ("联系电话", "电话", "phone", "telephone"),
    "postal_code": ("邮政编码", "邮编", "postal code"),
    "contact": ("联系方式", "进口商联系方式", "contact", "importer contact"),
}
BRAND_MODEL = ("品牌型号", "品牌产品型号", "产品型号", "零售型号", "内部型号",
               "brand model", "product model", "retail model", "internal model")
FACTORY_MODEL = ("工厂型号", "工厂标识", "工厂产品型号", "制造商型号", "factory model", "manufacturer model")
AMBIGUOUS_MODEL = ("电池型号", "型号", "battery model", "model")
BRAND = ("品牌", "内部名称", "brand", "internal name")
BATCH_FIELDS = {
    "batch_number": ("批次/序列号", "批次号", "生产批次", "实际批号", "批号", "序列号", "batch/serial no",
                     "batch number", "serial no", "serial number"),
    "manufacture_month": ("生产日期", "制造日期", "制造年月", "生产年月", "date of manufacture", "manufacture month"),
    "color_names": ("本批次生产颜色", "batch colors", "batch colours", "production colors", "production colours"),
}
REQUIRED_FIELDS = {"brand_hint": "品牌", "brand_model": "品牌型号（内部型号）"}
QR_LINKS = ("qr 码数据载体链接", "二维码链接", "qr url")
REVIEW_FIELDS = {
    "cell": ("电芯型号及供应商", "cell model & supplier", "cell model and supplier"),
    "substances": ("受限/有害物质名称及浓度", "有害物质声明", "hazardous substances"),
    "materials": ("临界原材料", "关键原材料", "critical raw materials"),
    "extinguishing": ("灭火介质/火灾类别", "可用灭火剂", "extinguishing agent"),
    "recycling": ("回收料含量", "recycled content", "recycled content, %"),
    "reports": ("un38.3 报告编号", "un38.3报告编号", "un38.3 report no"),
}
IDENTITY_TEXT = TypeAdapter(EntryText)
COLOR_SEPARATORS = re.compile(r"[/／、]")
COLOR_DELIMITERS = re.compile(r"[，,、;；／\r\n]")


class WorkbookImportError(ValueError):
    pass


def key_text(value: str) -> str:
    return " ".join(normalize("NFKC", value).casefold().split())


def field_key(label: str) -> str:
    key = key_text(label).partition("(")[0].strip().rstrip(".:")
    return re.split(r"\s*/\s*(?=[a-z])", key, maxsplit=1)[0] if CJK.search(key) else key


def match_field(key: str, aliases: dict[str, tuple[str, ...]]) -> str | None:
    return next((field for field, options in aliases.items() if key in options), None)


def required_import_errors(
    item: dict, cells: dict[str, str] | None = None, *, require_brand: bool = True,
) -> list[str]:
    errors = []
    for key, label in REQUIRED_FIELDS.items():
        if key == "brand_hint" and not require_brand:
            continue
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            continue
        coordinate = (cells or {}).get(key)
        if coordinate and any(re.match(rf"{coordinate}(?!\d)", error) for error in item.get("errors", [])):
            continue
        errors.append(f"{coordinate} 请填写{label}。" if coordinate else f"请填写{label}。")
    return errors


def production_month(value: str) -> str:
    text = normalize("NFKC", value).strip()
    if re.fullmatch(r"[0-9]{6}(?:[0-9]{2})?", text):
        parts = [text[:4], text[4:6], text[6:] or "1"]
    else:
        match = re.fullmatch(r"([0-9]{4})[-/.]([0-9]{1,2})(?:[-/.]([0-9]{1,2}))?", text)
        if not match:
            match = re.fullmatch(r"([0-9]{4})年([0-9]{1,2})月(?:([0-9]{1,2})日)?", text)
        if not match:
            raise ValueError
        parts = match.groups(default="1")
    return date(*map(int, parts)).isoformat()[:7]


def cell_text(cell) -> str:
    value = cell.value
    if value is None or cell.data_type in {"e", "f"}:
        return ""
    if isinstance(value, datetime):
        value = value.date() if value.time() == time.min else value
    if isinstance(value, (date, time)):
        value = value.isoformat()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        fmt = cell.number_format or ""
        if isinstance(value, int) and value >= 0 and re.fullmatch(r"0{2,64}", fmt):
            value = str(value).zfill(len(fmt))
    return "".join(ch for ch in str(value) if ch in "\n\t\r" or category(ch) not in {"Cc", "Cf", "Cs"}).strip()


def validate_archive(
    data: bytes, *, max_workbook_bytes: int = MAX_WORKBOOK_BYTES, max_expanded_bytes: int = MAX_EXPANDED_BYTES,
    bulk_sheet_limits: tuple[int, int] | None = None,
) -> None:
    if not data or len(data) > max_workbook_bytes:
        raise WorkbookImportError(f"Excel 文件为空或超过 {max_workbook_bytes // (1024 * 1024)} MB。")
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES or sum(entry.file_size for entry in entries) > max_expanded_bytes:
            raise WorkbookImportError("Excel 文件展开后过大。")
        names = set()
        for entry in entries:
            name = entry.filename.casefold()
            path = PurePosixPath(name)
            if (name in names or path.is_absolute() or ".." in path.parts or "\\" in name
                    or entry.flag_bits & 1 or name.endswith(".bin") or entry.compress_type not in {ZIP_DEFLATED, ZIP_STORED}
                    or name.startswith(("xl/externallinks/", "xl/embeddings/", "xl/activex/", "xl/querytables/"))):
                raise WorkbookImportError("Excel 文件包含加密内容、外部数据连接或其他不支持的部件。")
            names.add(name)
            if name.endswith((".xml", ".rels")):
                root = fromstring(archive.read(entry), forbid_dtd=True)
                if root.tag == WORKSHEET + "worksheet":
                    if bulk_sheet_limits is not None:
                        validate_bulk_sheet(root, *bulk_sheet_limits)
                        continue
                    for cell in root.iter(WORKSHEET + "c"):
                        coordinate = IMPORT_CELL.fullmatch(cell.get("r", ""))
                        if coordinate and int(coordinate[1]) > MAX_SHEET_ROWS and len(cell):
                            raise WorkbookImportError(f"Excel 前三列的资料行数不能超过 {MAX_SHEET_ROWS} 行。")
        if "xl/workbook.xml" not in names or "[content_types].xml" not in names:
            raise WorkbookImportError("此文件不是有效的 Excel 工作簿。")


def validate_bulk_sheet(root, max_rows: int, max_columns: int) -> None:
    max_column = get_column_letter(max_columns)
    column_limit = (len(max_column), max_column)
    dimension = root.find(WORKSHEET + "dimension")
    if dimension is not None:
        declared = BULK_CELL.fullmatch(dimension.get("ref", "").split(":")[-1])
        if declared is None:
            raise WorkbookImportError("Excel 工作表的行列范围无效。")
        max_rows = min(max_rows, int(declared[2]))
        column_limit = min(column_limit, (len(declared[1]), declared[1]))
    last_row = 0
    for row in root.iter(WORKSHEET + "row"):
        row_index = row.get("r", str(last_row + 1))
        if not re.fullmatch(r"[1-9][0-9]{0,6}", row_index) or not last_row < int(row_index) <= max_rows:
            raise WorkbookImportError("Excel 工作表行数超过上限。")
        last_row = int(row_index)
        cells = row.findall(WORKSHEET + "c")
        if len(cells) > max_columns:
            raise WorkbookImportError("Excel 工作表列数超过上限。")
        for cell in cells:
            coordinate = cell.get("r")
            if coordinate is None:
                continue
            match = BULK_CELL.fullmatch(coordinate)
            if match is None or (len(match[1]), match[1]) > column_limit or int(match[2]) != last_row:
                raise WorkbookImportError("Excel 工作表行列超出范围。")


@dataclass
class ModelDraft:
    sheet: str
    row: int
    brand_hint: str = ""
    brand_cell: str = ""
    model_cell: str = ""
    cells: dict[str, str] = field(default_factory=dict)
    batch_number: str = ""
    manufacture_month: str = ""
    color_names: list[str] = field(default_factory=list)
    names: dict[str, str] = field(default_factory=dict)
    name_conflicts: set[str] = field(default_factory=set)
    basic_info: dict[str, str] = field(default_factory=dict)
    sections: dict[str, dict] = field(default_factory=dict)
    pending: list[dict] = field(default_factory=list)
    review_fields: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    importers: dict[str, dict[str, dict]] = field(default_factory=dict)

    def set_brand(self, value: str, coordinate: str) -> None:
        if len(value) > 120:
            self.errors.append(f"{coordinate} 品牌名称超过 120 个字符，请缩短。")
        elif self.brand_hint and key_text(self.brand_hint) != key_text(value):
            self.errors.append(f"{coordinate} 与 {self.brand_cell} 填写的品牌不一致，请统一品牌。")
        else:
            self.brand_hint = value
            self.brand_cell = coordinate

    def add_name(self, key: str, label: str, value: str, coordinate: str) -> None:
        self.row = min(self.row, int(coordinate.lstrip("C"))) if self.names else int(coordinate.lstrip("C"))
        if len(value) > 120 or len(value.splitlines()) != 1 or "\t" in value or key in self.name_conflicts:
            self.errors.append(f"{coordinate}「{label}」请填写一个不超过 120 个字符的单行型号。")
        elif key in self.names and self.names[key] != value:
            previous = self.names.pop(key)
            self.name_conflicts.add(key)
            self.errors.append(f"{coordinate}「{label}」出现两个不同的值「{previous}」和「{value}」，请统一型号。")
        else:
            self.names[key] = value

    def set_batch(self, key: str, label: str, value: str, coordinate: str) -> None:
        def invalid(reason: str) -> None:
            if self.color_names or key == "color_names":
                self.errors.append(f"{coordinate}「{label}」{reason}。")
            else:
                self.preserve(label, value, coordinate, reason)

        if key == "manufacture_month":
            try:
                result = production_month(value)
            except ValueError:
                invalid("无法识别有效的生产日期，例如 2026-12 或 2026-12-01")
                return
        elif key == "batch_number":
            try:
                result = IDENTITY_TEXT.validate_python(value)
            except ValidationError:
                invalid("请填写不超过 120 个字符的单行批号")
                return
        else:
            parts = COLOR_SEPARATORS.split(value)
            colors = {}
            for part in parts:
                name = part.strip()
                if not name:
                    continue
                if COLOR_DELIMITERS.search(name):
                    self.errors.append(f"{coordinate}「{label}」请用半角斜杠、全角斜杠或顿号分隔颜色，例如黑色/白色/蓝色。")
                    return
                try:
                    IDENTITY_TEXT.validate_python(name)
                except ValidationError:
                    self.errors.append(f"{coordinate}「{label}」每个颜色须为不超过 120 个字符的单行文字。")
                    return
                colors.setdefault(key_text(name), name)
            if not colors:
                self.errors.append(f"{coordinate}「{label}」请填写有效的颜色名称或留空，不能只填分隔符。")
                return
            if len(colors) > 100:
                self.errors.append(f"{coordinate}「{label}」一次最多填写 100 个颜色。")
                return
            result = list(colors.values())
            if len(result) != len(parts):
                self.warnings.append(f"{coordinate}「{label}」已忽略空项或重复项，请核对识别出的 {len(result)} 个颜色。")
        if getattr(self, key) and getattr(self, key) != result:
            invalid("与同一工作表中的另一处填写值不同")
        else:
            setattr(self, key, result)

    def preserve(self, label: str, value: str, coordinate: str, reason: str) -> None:
        self.pending.append(custom_value(f"{coordinate} {label}", value, visible=False))
        self.warnings.append(f"{coordinate}「{label}」{reason}，原文已保存在不公开的「Excel 待核对资料」中。")

    def set_basic(self, key: str, label: str, value: str, coordinate: str) -> None:
        original = value
        value = " / ".join(part.strip() for part in value.replace("\t", " ").splitlines() if part.strip())
        unit = {"rated_voltage": "V", "nominal_energy": "Wh", "approximate_weight": "g"}.get(key)
        if unit and NUMERIC.fullmatch(value) and re.search(rf"[,，/]\s*{unit}\s*[)）]$", label, re.I):
            value = f"{value} {unit}"
        if len(original) > 300 or len(value) > 300:
            reason = "超过基本信息字段的 300 字符上限"
        elif key in self.basic_info and self.basic_info[key] != value:
            reason = "与同一工作表中的另一处填写值不同"
        else:
            self.basic_info[key] = value
            return
        self.preserve(label, original, coordinate, reason)

    def set_field(self, section: str, key: str, label: str, value: str, coordinate: str) -> None:
        fields = self.sections.setdefault(section, {}).setdefault("fields", {})
        if key in fields and fields[key]["value"] != value:
            self.preserve(label, value, coordinate, "与同一工作表中的另一处填写值不同")
        else:
            fields[key] = {"value": value, "visible": True}

    def set_custom(self, section: str, label: str, value: str, coordinate: str, *, visible: bool = True) -> None:
        fields = self.sections.setdefault(section, {}).setdefault("custom", [])
        key = field_key(label)
        previous = next((item for item in fields if field_key(item["label"]) == key), None)
        if previous is None:
            fields.append(custom_value(label, value, visible=visible))
        elif previous["value"] != value:
            self.preserve(label, value, coordinate, "与同一工作表中的另一处填写值不同")

    def export(self, filename: str, *, require_brand: bool) -> dict:
        if len(self.pending) > 40:
            raise WorkbookImportError(f"工作表「{self.sheet}」的待核对字段过多，请分开整理。")
        content = {"sections": self.sections}
        custom_sections = [
            {"id": str(uuid4()), "title": title, "visible": True, "fields": list(fields.values())}
            for title, fields in self.importers.items()
        ]
        if self.pending:
            custom_sections.append({
                "id": str(uuid4()), "title": "Excel 待核对资料", "visible": False, "fields": self.pending,
            })
        if custom_sections:
            content["custom_sections"] = custom_sections
        locale = "zh-CN" if CJK.search(" ".join(self.basic_info.values()) + str(self.sections)) else "en"
        try:
            ContentForm.model_validate({"locale": locale, "basic_info": self.basic_info, "content": content})
        except ValidationError as exc:
            raise WorkbookImportError(f"工作表「{self.sheet}」的资料格式或容量超出系统支持范围。") from exc
        item = {
            "filename": filename,
            "sheet": self.sheet,
            "row": self.row,
            "factory_model": self.names.get("factory_model", ""),
            "brand_model": self.names.get("brand_model", ""),
            "batch_number": self.batch_number,
            "manufacture_month": self.manufacture_month,
            "color_names": self.color_names,
            "review_fields": self.review_fields,
            "locale": locale,
            "basic_info": self.basic_info,
            "content": content,
            "warnings": self.warnings,
            "errors": self.errors,
            "brand_cell": self.brand_cell,
            "model_cell": self.model_cell,
            **({"brand_hint": self.brand_hint} if self.brand_hint else {}),
        }
        self.errors.extend(required_import_errors(item, self.cells, require_brand=require_brand))
        return item


def custom_value(label: str, value: str, *, visible: bool = True) -> dict:
    return {"id": str(uuid4()), "label": label[:120], "kind": "textarea" if "\n" in value else "text",
            "value": value, "visible": visible}


def contact_section(group: str) -> str | None:
    if "制造商" in group or "manufacturer" in group:
        return "manufacturer"
    if "欧代" in group or "欧盟授权代表" in group or "eu authori" in group:
        return "representative"
    if "英代" in group or "英国授权代表" in group or "uk authori" in group:
        return "英国授权代表"
    if "进口商" in group or "importer" in group:
        return "进口商信息"
    return None


def add_contact(draft: ModelDraft, section: str, key: str, label: str, value: str, coordinate: str) -> None:
    if key == "contact":
        if EMAIL.fullmatch(value):
            key = "email"
        elif secure_url(value) or HOST.fullmatch(value):
            key = "website"
        elif re.fullmatch(r"\+[\d\s().-]{6,}", value):
            key = "phone"
        else:
            draft.preserve(label, value, coordinate, "无法确认是邮箱、网址还是电话")
            return
    if key == "website":
        if HOST.fullmatch(value):
            value = f"https://{value}"
            draft.warnings.append(f"{coordinate}「{label}」已补 HTTPS 前缀，请核对网址。")
        try:
            url = urlsplit(value)
            valid = secure_url(value) and not re.search(r"\s", value) and HOST.fullmatch(url.hostname or "") and url.port != 0
        except ValueError:
            valid = False
        if not valid:
            draft.preserve(label, value, coordinate, "不是可用的 HTTPS 网址")
            return
    if section in {"manufacturer", "representative"}:
        draft.set_field(section, key, label, value, coordinate)
    else:
        fields = draft.importers.setdefault(section, {})
        if key in fields and fields[key]["value"] != value:
            draft.preserve(label, value, coordinate, f"与同一工作表的另一处{section}不一致")
        else:
            fields[key] = custom_value(label, value)


def add_product_details(draft: ModelDraft, key: str, label: str, value: str, coordinate: str) -> bool:
    if key.startswith(("外形尺寸", "dimensions", "可充电类型", "rechargeable")):
        draft.set_custom("specifications", label, value, coordinate)
    elif key in REVIEW_FIELDS["cell"] or key in REVIEW_FIELDS["recycling"]:
        draft.set_custom("composition", label, value, coordinate)
    elif key in REVIEW_FIELDS["substances"]:
        draft.set_field("substances", "statement", label, value, coordinate)
    elif key in REVIEW_FIELDS["materials"]:
        draft.set_field("composition", "description", label, value, coordinate)
    elif key in REVIEW_FIELDS["extinguishing"]:
        draft.set_field("extinguishing", "instructions", label, value, coordinate)
    elif key in REVIEW_FIELDS["reports"]:
        draft.set_custom("reports", label, value, coordinate)
    elif key in ("符合性声明编号", "eu doc no"):
        draft.set_field("declaration", "reference", label, value, coordinate)
    elif key in ("分类回收标识", "separate collection", "ce 标志", "ce marking"):
        section = "category" if key.startswith("ce") else "waste"
        draft.set_custom(section, label, value, coordinate)
    elif key in ("备注", "remarks"):
        draft.set_custom("basic", label, value, coordinate, visible=False)
    else:
        return False
    return True


def import_value(draft: ModelDraft, group: str, label: str, value: str, coordinate: str) -> None:
    key = field_key(label)
    if match_field(key, REVIEW_FIELDS):
        draft.review_fields.append({"cell": coordinate, "label": label, "value": value})
    if key in QR_LINKS:
        draft.warnings.append(f"{coordinate}「{label}」不导入。正式链接由系统生成，历史链接请单独登记。")
    elif key in ("颜色", "colour", "color"):
        draft.warnings.append(f"{coordinate}「{label}」不参与导入。需要自动建档时请填写「本批次生产颜色」。")
    elif key in AMBIGUOUS_MODEL:
        draft.row = int(coordinate.lstrip("C"))
        draft.errors.append(f"{coordinate}「{label}」请将字段名改为品牌型号或工厂型号，并分开填写。")
    elif key in BRAND_MODEL + FACTORY_MODEL:
        draft.add_name("factory_model" if key in FACTORY_MODEL else "brand_model", label, value, coordinate)
    elif key in BRAND and ("品牌" in group or "brand" in group or key in {"品牌", "brand"}):
        draft.set_brand(value, coordinate)
    elif len(value) > 6000:
        raise WorkbookImportError(f"工作表「{draft.sheet}」的 {coordinate}「{label[:120]}」超过 6000 字符。")
    elif basic := match_field(key, BASIC_FIELDS):
        draft.set_basic(basic, label, value, coordinate)
    elif (section := contact_section(group)) and (contact := match_field(key, CONTACT_FIELDS)):
        add_contact(draft, section, contact, label, value, coordinate)
    elif not add_product_details(draft, key, label, value, coordinate):
        draft.preserve(label, value, coordinate, "暂无确定的系统字段")


V2_FIELDS = {(key_text(item.module), key_text(item.label)): item for item in FIELDS}


def parse_v2(rows, draft, filename, generate_qr):
    module = ""
    seen = set()
    presets = {}
    values = []
    for number, cells in enumerate(rows, 4):
        group, label, value = map(cell_text, cells)
        if group:
            module = key_text(group)
        item = V2_FIELDS.get((module, key_text(label)))
        coordinate = f"C{number}"
        if item and item.required:
            draft.cells[item.key] = coordinate
            if item.key == "brand_hint":
                draft.brand_cell = coordinate
            else:
                draft.model_cell = coordinate
        if generate_qr is False and not (item and item.kind == "identity"):
            continue
        if any(cell.data_type in {"e", "f"} for cell in cells):
            draft.errors.append(f"{coordinate}「{label}」含公式或错误值，请用实际值补录。")
        elif not item:
            if value or label:
                draft.errors.append(f"B{number}「{label}」无法识别，请恢复原分组和字段名。")
        elif item in seen:
            draft.errors.append(f"B{number}「{label}」重复，请将同一明细的多条数据按行填写。")
        elif value and value != item.default:
            section, key = item.section, item.key
            if item.kind == "identity":
                seen.add(item)
                if key == "brand_hint":
                    draft.set_brand(value, coordinate)
                else:
                    draft.add_name(key, label, value, coordinate)
                continue
            values.append(value)
            if item.kind == "basic":
                draft.set_basic(key, label, value, coordinate)
            elif item.kind == "field":
                draft.set_field(section, key, label, value, coordinate)
            elif item.kind == "title":
                draft.sections.setdefault(section, {})["title"] = value
                if section == "declaration":
                    draft.sections.setdefault("reports", {})["title"] = value
            elif item.kind == "preset":
                presets[key] = value
            elif item.kind == "group":
                groups = draft.sections.setdefault(section, {}).setdefault("groups", {})
                entries = groups.setdefault(item.group, [])
                for index, line in enumerate(value.splitlines()):
                    if index >= 100:
                        draft.errors.append(f"{coordinate} 明细最多支持 100 条。")
                        break
                    if not line.strip():
                        continue
                    while len(entries) <= index:
                        entries.append({"id": str(uuid4()), "values": {}})
                    entries[index]["values"][key] = line.strip()
        if item:
            seen.add(item)
    locale = "zh-CN" if any(CJK.search(value) for value in values) else "en"
    for key, section in initial_content_defaults(locale).items():
        for preset in section["items"]:
            if preset["id"] in presets:
                value = presets[preset["id"]]
                draft.sections.setdefault(key, {}).setdefault("custom", []).append({
                    **preset, "value": value, "kind": "textarea" if len(value) > 80 or "\n" in value else "text",
                })
    for section in draft.sections.values():
        for entries in section.get("groups", {}).values():
            entries[:] = [entry for entry in entries if entry["values"]]
    return {**draft.export(filename, require_brand=True), "locale": locale}


def parse_sheet(
    sheet, filename: str, *, require_brand: bool = True, generate_qr: bool | None = None,
) -> dict | None:
    if sheet.sheet_state != "visible":
        return None
    rows = sheet.iter_rows(min_col=1, max_col=3, max_row=MAX_SHEET_ROWS)
    draft = ModelDraft(sheet.title, 1)
    incomplete_header = None
    for number, columns in enumerate(rows, start=1):
        group, label, value = map(cell_text, columns)
        if number == 1 and group == TITLE:
            next(rows, None)
            header = tuple(map(cell_text, next(rows, ())))
            if header != ("分组", "字段", "填写值"):
                raise WorkbookImportError(f"工作表「{sheet.title}」A3:C3 表头有误，请恢复模板。")
            return parse_v2(rows, draft, filename, generate_qr)
        if match := re.fullmatch(r"(?:品牌|Brand)\s*[:：]\s*(.+)", group, re.I):
            draft.set_brand(match.group(1).strip(), f"A{number}")
        header = (key_text(group) == "分组", field_key(label) in {"字段", "字段名", "字段名称"}, key_text(value) == "填写值")
        if all(header):
            break
        if sum(header) == 2:
            incomplete_header = number
        if incomplete_header and field_key(label) in BRAND_MODEL + FACTORY_MODEL and value:
            raise WorkbookImportError(
                f"工作表「{sheet.title}」A{incomplete_header}:C{incomplete_header} 表头有误，请恢复为「分组」「字段」「填写值」。"
            )
        if number >= 30:
            return None
    else:
        return None

    draft.row = number + 1
    section_group = ""
    batch_identity = []
    used = False
    for number, columns in enumerate(rows, start=number + 1):
        group, label, value = map(cell_text, columns)
        if group:
            section_group = key_text(group)
        coordinate = f"C{number}"
        key = field_key(label)
        batch_key = match_field(key, BATCH_FIELDS)
        if generate_qr is False and key not in BRAND_MODEL + BRAND:
            continue
        if generate_qr is not None and batch_key:
            continue
        if key in BRAND_MODEL:
            draft.model_cell = coordinate
            draft.cells["brand_model"] = coordinate
        elif key in BRAND and not draft.brand_hint:
            draft.brand_cell = coordinate
            draft.cells["brand_hint"] = coordinate
        elif batch_key == "manufacture_month" and isinstance(columns[2].value, datetime):
            value = columns[2].value.date().isoformat()
        invalid = [cell.coordinate for cell in columns if cell.data_type in {"e", "f"}]
        if invalid:
            draft.errors.append(f"{'、'.join(invalid)}「{label}」含公式或错误值，请用实际值补录。")
            used = True
        elif value and not label:
            draft.errors.append(f"B{number} 缺少字段名，请恢复模板字段或清空 {coordinate}。")
            used = True
        elif value:
            used = True
            if batch_key == "color_names":
                draft.set_batch(batch_key, label, value, coordinate)
            elif batch_key:
                batch_identity.append((batch_key, label, value, coordinate))
            else:
                import_value(draft, section_group, label, value, coordinate)
    for identity in batch_identity:
        draft.set_batch(*identity)
    return draft.export(filename, require_brand=require_brand) if used or draft.model_cell else None



QUICK_IMPORT_HEADERS = ("品牌", "品牌型号", "是否生成二维码")


def quick_import_cells(source: dict) -> tuple[str, str, str]:
    if (row := source.get("row")) is not None:
        return f"A{row}", f"B{row}", f"C{row}"
    column = source["column"]
    return f"{column}1", f"{column}2", f"{column}3"


def parse_quick_model_item(cells, filename: str, sheet: str, source: dict) -> dict | None:
    values = [cell_text(cell) if cell is not None else "" for cell in cells]
    invalid = [cell.coordinate for cell in cells if getattr(cell, "data_type", None) in {"e", "f"}]
    if not any(values) and not invalid:
        return None
    brand, model, choice = values
    brand_cell, model_cell, choice_cell = quick_import_cells(source)
    errors = [f"{coordinate} 含公式或错误值，请填写实际值。" for coordinate in invalid]
    if not brand and brand_cell not in invalid:
        errors.append(f"{brand_cell} 请填写品牌。")
    if not model and model_cell not in invalid:
        errors.append(f"{model_cell} 请填写品牌型号。")
    if choice not in {"是", "否"} and choice_cell not in invalid:
        errors.append(f"{choice_cell} 请选择「是」或「否」。")
    return {
        "filename": filename, "sheet": sheet, **source, "brand_hint": brand,
        "brand_model": model, "generate_qr": choice == "是", "errors": errors,
    }


def parse_quick_model_sheet(sheet, filename: str) -> list[dict]:
    if sheet.sheet_state != "visible":
        return []
    sheet.reset_dimensions()
    header = next(sheet.iter_rows(min_row=1, max_row=1, max_col=3), ())
    if tuple(map(cell_text, header)) == QUICK_IMPORT_HEADERS:
        entries = (
            (cells, {"row": row})
            for row, cells in enumerate(sheet.iter_rows(min_row=2, max_row=MAX_SHEET_ROWS, max_col=3), start=2)
        )
    else:
        rows = tuple(sheet.iter_rows(min_row=1, max_row=3))
        columns = iter(zip_longest(*rows))
        header = next(columns, None)
        if header is None:
            return []
        titles = tuple(cell_text(cell) if cell is not None else "" for cell in header)
        if titles != QUICK_IMPORT_HEADERS:
            raise WorkbookImportError(
                f"工作表「{sheet.title}」的 A1 至 C1 应依次为「品牌」「品牌型号」「是否生成二维码」。"
            )
        entries = ((cells, {"column": get_column_letter(index)}) for index, cells in enumerate(columns, start=2))
    return [
        item for cells, source in entries
        if (item := parse_quick_model_item(cells, filename, sheet.title, source)) is not None
    ]


def parse_model_workbook(
    data: bytes, filename: str, *, require_brand: bool = True, generate_qr: bool | None = None,
    quick_import: bool = False,
) -> list[dict]:
    if not filename.casefold().endswith(".xlsx"):
        raise WorkbookImportError("请选择 .xlsx 格式的 Excel 文件。")
    try:
        validate_archive(data)
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
        try:
            if len(workbook.worksheets) > MAX_SHEETS:
                raise WorkbookImportError("Excel 工作表数量超过限制。")
            if quick_import:
                candidates = [item for sheet in workbook.worksheets for item in parse_quick_model_sheet(sheet, filename)]
            else:
                candidates = [
                    candidate for sheet in workbook.worksheets
                    if (candidate := parse_sheet(sheet, filename, require_brand=require_brand, generate_qr=generate_qr))
                ]
        finally:
            workbook.close()
    except WorkbookImportError:
        raise
    except (BadZipFile, DefusedXmlException, InvalidFileException, LookupError, OSError, OverflowError,
            ParseError, TypeError, ValueError) as exc:
        raise WorkbookImportError("Excel 文件无法读取，请使用正常的 .xlsx 工作簿。") from exc
    if not candidates:
        if quick_import:
            raise WorkbookImportError("快速建档模板中没有填写资料的型号。")
        raise WorkbookImportError("没有找到填写了资料的产品工作表。前三列应为「分组」「字段」「填写值」。")
    return candidates
