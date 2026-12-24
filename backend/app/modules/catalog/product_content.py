from collections.abc import Iterator
from typing import Annotated, ClassVar, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AfterValidator, Field, StrictBool, StringConstraints, field_validator, model_validator

from app.errors import FormValidationError
from app.modules.catalog.brand_support import validate_display_text
from app.modules.catalog.entry_content import BASIC_FIELDS, basic_info_view, with_basic_info
from app.modules.catalog.entry_schemas import BasicInfo, EntryInput
from app.modules.catalog.identity import IdentityInputError, parse_manufacture_date, parse_manufacture_month


def field(key: str, zh: str, en: str, kind: str = "text") -> dict:
    return {"key": key, "zh": zh, "en": en, "kind": kind}


def group(key: str, zh: str, en: str, *fields: dict) -> dict:
    return {"key": key, "zh": zh, "en": en, "fields": fields}


def section(key: str, number: str, zh: str, en: str, fields=(), groups=()) -> dict:
    return {"key": key, "number": number, "zh": zh, "en": en, "fields": fields, "groups": groups}


CAPACITY = ("approximate_weight", "rated_capacity", "nominal_energy", "rated_voltage")
LABEL_SYMBOLS = {
    f"65c1ef3d-d8bf-48b2-8a05-{number:012d}": name
    for number, name in ((12, "rechargeable"), (13, "ce"), (14, "separate"), (15, "recycle"))
}
IDENTITY = (
    field("model", "品牌型号", "Model"),
    field("color", "颜色", "Colour"), field("brand_name", "品牌", "Brand"),
    field("manufacture_month", "制造年月", "Manufactured"), field("batch_code", "实际批号", "Batch number"),
)
SUMMARY_REFERENCES = (
    field("product_name", "电池名称", "Battery name"),
    field("battery_category", "电池类别", "Battery category"),
    field("chemistry", "化学体系", "Battery chemistry"),
    field("manufacturer_name", "制造商名称", "Manufacturer name"),
    *(item for item in IDENTITY if item["key"] in {"model", "color", "batch_code", "manufacture_month"}),
)
FIELD_NAMES_ZH = {
    "product_name": "电池名称", "battery_category": "电池类别", "chemistry": "化学体系",
    "rated_voltage": "额定电压", "rated_capacity": "额定容量", "nominal_energy": "标称能量",
    "approximate_weight": "近似重量", "manufacture_location": "制造地点", "country_of_origin": "原产国",
}
CONTACTS = (
    field("name", "名称", "Name"), field("address", "地址", "Address", "textarea"),
    field("postal_code", "邮政编码", "Postal code"), field("website", "网址", "Website", "https"),
    field("email", "电子邮件", "Email"), field("phone", "电话", "Telephone"),
)
LAYOUT = (
    section("summary", "", "顶部摘要", "Overview", (
        field("heading", "页面标题", "Page heading"), field("page_title", "浏览器标题", "Browser title"),
        field("regulation", "法规名称", "Regulation"), field("subtitle", "适用说明 / 副标题", "Applicability / subtitle", "textarea"),
    )),
    section("basic", "01", "基本信息", "Basic information", (
        field("manufacture_date", "产品制造日期", "Product manufacture date", "manufacture_date"),
    )),
    section("manufacturer", "02", "制造商", "Manufacturer", CONTACTS),
    section("representative", "03", "欧盟授权代表", "EU authorised representative", (
        *CONTACTS, field("contact", "联系人", "Contact person"),
    )),
    section("specifications", "04", "电池特性数据表", "Battery characteristics", (
        field("image_caption", "产品图片说明", "Product image caption", "textarea"),
    )),
    section("composition", "05", "化学成分", "Chemical composition", (
        field("description", "成分说明", "Composition statement", "textarea"),
    ), (group("components", "成分", "Components", field("name", "成分化学名称", "Chemical name"),
              field("proportion", "质量占比", "Mass proportion"), field("note", "备注", "Notes")),)),
    section("extinguishing", "06", "可用灭火剂", "Extinguishing agents", (
        field("instructions", "灭火及冷却说明", "Extinguishing and cooling instructions", "textarea"),
    ), (group("agents", "灭火剂", "Agents", field("name", "名称", "Name")),)),
    section("substances", "07", "有害物质声明", "Hazardous substance statement", (
        field("name", "声明标题", "Statement title"), field("statement", "声明正文", "Statement", "textarea"),
        field("marking", "Cd/Pb 加标阈值说明", "Cd/Pb marking thresholds", "textarea"),
        field("reach", "REACH 声明", "REACH statement", "textarea"),
        field("pops", "POPs 声明", "POPs statement", "textarea"), field("svhc", "SVHC 声明", "SVHC statement", "textarea"),
    ), (group("limits", "物质限值", "Substance limits", field("name", "名称 / 化学符号", "Name / symbol"),
              field("limit", "限值", "Limit"), field("unit", "单位", "Unit"), field("note", "适用说明", "Applicability")),)),
    section("safety", "08", "警告与注意事项", "Warnings and precautions", groups=(
        group("warnings", "警告", "Warnings", field("text", "警告内容", "Warning", "textarea")),
        group("precautions", "注意事项", "Precautions", field("text", "注意事项内容", "Precaution", "textarea")),
    )),
    section("waste", "09", "电池废弃物预防与管理信息", "Waste prevention and management", (
        field("prevention", "终端用户在废弃物预防中的作用", "Role in waste prevention", "textarea"),
        field("collection", "终端用户参与分类收集", "Role in separate collection", "textarea"),
        field("recovery", "回收点、再利用、梯次利用及处理", "Collection, reuse, repurposing and treatment", "textarea"),
        field("safe_handling", "废弃电池处理安全须知", "Safety in handling waste batteries", "textarea"),
        field("symbols", "标签与符号说明", "Labels and symbols", "textarea"),
        field("impact", "对环境与人体健康的影响", "Impact on the environment and health", "textarea"),
    ), (group("symbols", "标签与符号", "Labels and symbols", field("symbol", "符号", "Symbol"),
              field("name", "名称", "Name"), field("meaning", "含义", "Meaning", "textarea")),)),
    section("category", "10", "类别专属合规声明", "Category-specific compliance", (
        field("name", "声明名称", "Declaration name"), field("category", "适用类别", "Applicable category"),
        field("replaceable", "可拆卸性与可更换性", "Removability and replaceability", "textarea"),
        field("permitted", "允许方式", "Permitted methods", "textarea"),
        field("prohibited", "禁止方式", "Prohibited methods", "textarea"),
        field("instructions", "使用及拆换说明", "Use and replacement instructions", "textarea"),
        field("exemption", "豁免或适用条件", "Exemptions or conditions", "textarea"),
    ), (group("statements", "其他类别声明", "Other declarations", field("name", "声明名称", "Name"),
              field("statement", "声明正文", "Statement", "textarea")),)),
    section("declaration", "11", "符合性声明", "Declaration of conformity", (
        field("reference", "声明编号", "Reference number"), field("date", "签发日期", "Issue date", "date"),
        field("version", "版本", "Version"), field("signatory", "签署人", "Signatory"),
        field("statement", "声明正文", "Declaration", "textarea"),
    )),
    section("reports", "12", "相关测试报告", "Related test reports", groups=(
        group("links", "外部报告", "External reports", field("name", "显示名称", "Display name"),
              field("category", "类别", "Category"), field("version", "版本", "Version"),
              field("url", "HTTPS 地址", "HTTPS address", "https"), field("description", "说明", "Description", "textarea")),
    )),
)
SECTIONS = {item["key"]: item for item in LAYOUT}
NUMBERED_SECTIONS = tuple(key for key in SECTIONS if key != "summary")
ATTACHMENT_SECTIONS = {"product_image": "specifications", "symbol": "waste", "declaration": "declaration"}


def clean_text(value: str) -> str:
    return validate_display_text(value, "\n\r\t")


def secure_url(value: str) -> str | None:
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password and "\\" not in value:
        return value
    return None


ContentText = Annotated[str, StringConstraints(max_length=6000), AfterValidator(clean_text)]
LabelText = Annotated[str, StringConstraints(max_length=120), AfterValidator(clean_text)]
FieldKind = Literal["text", "textarea", "https", "date", "measurement", "month", "manufacture_date", "image", "list", "table"]
MeasurementKey = Literal["approximate_weight", "rated_capacity", "nominal_energy", "rated_voltage"]
DecimalText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=40,
                                               pattern=r"^(?:[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))?$")]
UnitText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=32), AfterValidator(validate_display_text)]


class MeasurementValue(EntryInput):
    number: DecimalText = ""
    unit: UnitText = ""


class ImageValue(EntryInput):
    slot_key: UUID


class ListItem(EntryInput):
    id: UUID
    value: ContentText = ""
    visible: StrictBool = True


class ListValue(EntryInput):
    items: Annotated[list[ListItem], Field(max_length=100)] = Field(default_factory=list)


class TableColumn(EntryInput):
    id: UUID
    label: LabelText = ""


class TableRow(EntryInput):
    id: UUID
    values: Annotated[dict[UUID, ContentText], Field(max_length=12)] = Field(default_factory=dict)
    visible: StrictBool = True


class TableValue(EntryInput):
    columns: Annotated[list[TableColumn], Field(max_length=12)] = Field(default_factory=list)
    rows: Annotated[list[TableRow], Field(max_length=100)] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_columns(self):
        columns = {column.id for column in self.columns}
        if any(row.values.keys() - columns for row in self.rows):
            raise ValueError("自定义表格含有未知的列。")
        return self


STRUCTURED_TYPES = {"measurement": MeasurementValue, "image": ImageValue, "list": ListValue, "table": TableValue}


class ContentValue(EntryInput):
    value: ContentText = ""
    visible: StrictBool = True


class ContentRow(EntryInput):
    id: UUID
    values: Annotated[dict[str, ContentText], Field(max_length=8)] = Field(default_factory=dict)
    visible: StrictBool = True
    image_slot_key: UUID | None = Field(default=None, exclude_if=lambda value: value is None)


class CustomValue(EntryInput):
    id: UUID
    label: LabelText = ""
    kind: FieldKind = "text"
    value: ContentText | MeasurementValue | ImageValue | ListValue | TableValue = ""
    visible: StrictBool = True

    @model_validator(mode="after")
    def validate_kind(self):
        expected = STRUCTURED_TYPES.get(self.kind, str)
        if self.value != "" and not isinstance(self.value, expected):
            raise ValueError("自定义字段值与所选类型不匹配。")
        return self


class ContentSection(EntryInput):
    title: LabelText = ""
    visible: StrictBool = True
    fields: Annotated[dict[str, ContentValue], Field(max_length=20)] = Field(default_factory=dict)
    groups: Annotated[dict[str, Annotated[list[ContentRow], Field(max_length=100)]], Field(max_length=5)] = Field(default_factory=dict)
    custom: Annotated[list[CustomValue], Field(max_length=40)] = Field(default_factory=list)


class CustomSection(EntryInput):
    id: UUID
    title: LabelText = ""
    visible: StrictBool = True
    fields: Annotated[list[CustomValue], Field(max_length=40)] = Field(default_factory=list)


def check_link(kind: str, value: str, label: str = "自定义链接") -> None:
    if kind == "https" and (text := value.strip()) and not secure_url(text):
        raise FormValidationError(f"{label}须填写完整的 HTTPS 地址，例如 https://www.example.com。")


def check_date(kind: str, value: str, label: str = "自定义日期") -> None:
    if kind == "manufacture_date" and value.strip():
        try:
            parse_manufacture_date(value)
        except IdentityInputError:
            raise FormValidationError(f"{label}须使用 YYYY-MM 或 YYYY-MM-DD 格式。") from None
    if kind == "month" and value.strip():
        try:
            parse_manufacture_month(value)
        except IdentityInputError:
            raise FormValidationError(f"{label}须使用 YYYY-MM 格式。") from None


def check_fields(values: dict[str, str], definitions: tuple, require_secure_links: bool, section: str) -> None:
    allowed = {item["key"]: item for item in definitions}
    if values.keys() - allowed.keys():
        raise ValueError("栏目包含未知字段。")
    for key, value in values.items():
        label = f"{section} · {allowed[key]['zh']}"
        check_date(allowed[key]["kind"], value, label)
        if require_secure_links:
            check_link(allowed[key]["kind"], value, label)


class ProductContent(EntryInput):
    require_secure_links: ClassVar[bool] = True

    sections: Annotated[dict[str, ContentSection], Field(max_length=len(LAYOUT))] = Field(default_factory=dict)
    custom_sections: Annotated[list[CustomSection], Field(max_length=20)] = Field(default_factory=list)
    order: Annotated[list[str], Field(max_length=len(LAYOUT) + 20)] = Field(default_factory=list)
    basic_hidden: Annotated[list[str], Field(max_length=20)] = Field(default_factory=list)
    basic_measurements: dict[MeasurementKey, MeasurementValue] = Field(default_factory=dict, exclude_if=lambda value: not value)
    removed_sections: Annotated[list[str], Field(max_length=len(NUMBERED_SECTIONS))] = Field(default_factory=list, exclude_if=lambda values: not values)

    @field_validator("basic_hidden")
    @classmethod
    def valid_hidden(cls, values):
        if set(values) - (set(BASIC_FIELDS) | {"factory_model"} | {item["key"] for item in IDENTITY}):
            raise ValueError("基本信息包含未知字段。")
        return values

    @field_validator("removed_sections")
    @classmethod
    def valid_removed_sections(cls, values):
        keys = set(values)
        if len(keys) != len(values) or keys - set(NUMBERED_SECTIONS):
            raise ValueError("被删除的栏目必须是不重复的预设正文栏目。")
        return values

    @model_validator(mode="after")
    def validate_layout(self):
        if self.sections.keys() - SECTIONS.keys():
            raise ValueError("资料包含未知栏目。")
        custom_keys = {str(section.id) for section in self.custom_sections}
        if len(custom_keys) != len(self.custom_sections) or len(set(self.order)) != len(self.order):
            raise ValueError("栏目标识不能重复。")
        if set(self.order) - (SECTIONS.keys() | custom_keys):
            raise ValueError("栏目排序包含未知项。")
        identifiers = []
        custom_fields = [field for section in self.custom_sections for field in section.fields]
        for key, section in self.sections.items():
            definition = SECTIONS[key]
            check_fields({name: item.value for name, item in section.fields.items()}, definition["fields"],
                         self.require_secure_links, definition["zh"])
            groups = {item["key"]: item for item in definition["groups"]}
            if section.groups.keys() - groups.keys():
                raise ValueError("栏目包含未知的明细组。")
            for name, rows in section.groups.items():
                for index, row in enumerate(rows, 1):
                    identifiers.append(row.id)
                    check_fields(row.values, groups[name]["fields"], self.require_secure_links,
                                 f"{groups[name]['zh']}第 {index} 行")
                    if row.image_slot_key is not None and (key, name) != ("waste", "symbols"):
                        raise ValueError("仅标签与符号明细行可以关联符号图片。")
            custom_fields.extend(section.custom)
        for item in custom_fields:
            identifiers.append(item.id)
            value = item.value
            if isinstance(value, str):
                if self.require_secure_links:
                    check_link(item.kind, value)
                check_date(item.kind, value)
            elif isinstance(value, ListValue):
                identifiers.extend(row.id for row in value.items)
            elif isinstance(value, TableValue):
                identifiers.extend(column.id for column in value.columns)
                identifiers.extend(row.id for row in value.rows)
        if len(identifiers) != len(set(identifiers)) or len(self.model_dump_json()) > 250_000:
            raise FormValidationError("字段标识重复，或草稿超过资料容量上限。")
        return self


class PreviewProductContent(ProductContent):
    require_secure_links: ClassVar[bool] = False


class ContentForm(EntryInput):
    locale: Literal["en", "zh-CN"]
    basic_info: BasicInfo
    content: ProductContent


def form_from_document(document: dict, locale: str) -> dict:
    return {"locale": locale, "basic_info": basic_info_view(document), "content": document.get("product_content", {})}


def apply_form(document: dict, form: ContentForm) -> dict:
    content = form.content.model_dump(mode="json")
    basic = form.basic_info.values_for_draft()
    for key, value in content.get("basic_measurements", {}).items():
        basic[key] = measurement_text(value)
    updated = with_basic_info(document, basic)
    removed = set(form.content.removed_sections)
    if removed:
        content["sections"] = {key: item for key, item in content["sections"].items() if key not in removed}
        content["order"] = [key for key in content["order"] if key not in removed]
    updated["product_content"] = content
    return updated


def file_section(item: dict) -> str:
    return ATTACHMENT_SECTIONS.get(item.get("role"), "reports")


def apply_item_layout(items: list[dict], key: str, order: list[str], hidden: list[str]) -> list[dict]:
    if hidden:
        excluded = set(hidden)
        items = [item for item in items if str(item[key]) not in excluded]
    if order:
        ranks = {value: index for index, value in enumerate(order)}
        items = sorted(items, key=lambda item: ranks.get(str(item[key]), len(ranks)))
    return items


def custom_section_fields(content: dict) -> Iterator[tuple[str, dict, list[dict]]]:
    for key, section in content.get("sections", {}).items():
        yield key, section, section.get("custom", [])
    for section in content.get("custom_sections", []):
        yield section["id"], section, section.get("fields", [])


def inline_image_slots(document: dict, layout: dict, *, visible_only: bool) -> set[str]:
    content = document.get("product_content", {})
    hidden_sections = set(content.get("removed_sections", [])) | set(layout.get("hidden_sections", []))
    hidden_fields = layout.get("hidden_fields", {})
    slots = set()
    for key, section, fields in custom_section_fields(content):
        if visible_only and (key in hidden_sections or not section.get("visible", True)):
            continue
        hidden = hidden_fields.get(key, [])
        for field in fields:
            if field.get("kind") != "image" or not isinstance(field.get("value"), dict):
                continue
            if not visible_only or (field.get("visible", True) and field["id"] not in hidden):
                slots.add(str(field["value"]["slot_key"]))
        if key != "waste":
            continue
        symbols = section.get("fields", {}).get("symbols", {})
        if visible_only and ("symbols" in hidden or not symbols.get("visible", True)):
            continue
        hidden_rows = layout.get("hidden_rows", {}).get("waste.symbols", [])
        for row in section.get("groups", {}).get("symbols", []):
            if row.get("image_slot_key") and (not visible_only or (row.get("visible", True) and row["id"] not in hidden_rows)):
                slots.add(str(row["image_slot_key"]))
    return slots


def content_image_slots(document: dict) -> set[str]:
    return inline_image_slots(document, {}, visible_only=False)


def visible_files(document: dict, files: list[dict], layout: dict | None = None) -> list[dict]:
    layout = layout or {}
    content = document.get("product_content", {})
    sections = content.get("sections", {})
    removed = set(content.get("removed_sections", [])) | set(layout.get("hidden_sections", []))
    all_slots = content_image_slots(document)
    inline_slots = inline_image_slots(document, layout, visible_only=True) if all_slots else set()
    visible = []
    for file in files:
        slot = str(file.get("slot_key"))
        if slot in all_slots:
            if slot in inline_slots and file.get("role") in {"product_image", "symbol"}:
                visible.append({**file, "content_inline": True})
        elif (key := file_section(file)) not in removed and sections.get(key, {}).get("visible", True):
            visible.append(file)
    return apply_item_layout(visible, "slot_key", layout.get("attachment_order", []), layout.get("hidden_attachments", []))


def localised(item: dict, locale: str) -> str:
    return item["zh" if locale == "zh-CN" else "en"]


def public_value(key: str, label: str, value: str, kind: str = "text", href: str | None = None) -> dict:
    return {"key": key, "label": label, "value": value, "href": href or (secure_url(value) if kind == "https" else None)}


def measurement_text(value: dict) -> str:
    number = value.get("number", "").strip()
    unit = value.get("unit", "").strip()
    return f"{number} {unit}" if number and unit else ""


def project_custom(section: str, entry: dict, locale: str, layout: dict) -> dict:
    label = entry.get("label", "").strip() or ("自定义字段" if locale == "zh-CN" else "Custom field")
    key = entry["id"]
    kind = entry["kind"]
    value = entry.get("value", "")
    if not isinstance(value, dict):
        return public_value(key, label, value.strip(), kind)
    if kind == "measurement":
        return public_value(key, label, measurement_text(value))
    if kind in {"list", "table"}:
        row_key = "items" if kind == "list" else "rows"
        path = f"{section}.{key}"
        rows = [row for row in value[row_key] if row.get("visible", True)]
        rows = apply_item_layout(rows, "id", layout.get("row_order", {}).get(path, []), layout.get("hidden_rows", {}).get(path, []))
        value = {**value, row_key: rows}
    return {**public_value(key, label, ""), "kind": kind, "structured": value}


def project_group(definition: dict, rows: list[dict], locale: str) -> tuple[dict, list[dict]]:
    key = definition["key"]
    title = localised(definition, locale)
    fields = definition["fields"]
    projected = []
    flat = []
    for row in rows:
        if not row.get("visible", True):
            continue
        values = {entry["key"]: row["values"].get(entry["key"], "").strip() for entry in fields}
        href = secure_url(values["url"]) if key == "links" else None
        projected_row = {"id": row["id"], "values": values, "href": href}
        if row.get("image_slot_key"):
            projected_row["image_slot_key"] = row["image_slot_key"]
        projected.append(projected_row)
        first = values[fields[0]["key"]]
        if len(fields) == 1:
            label, details = title, first
        else:
            label = first or title
            details = "\n".join(f"{localised(entry, locale)} · {values[entry['key']]}"
                                for entry in fields[1:] if values[entry["key"]] and entry["key"] != "url")
        flat.append({**public_value(row["id"], label, details, href=href), "group": key})
    columns = [{"key": entry["key"], "label": localised(entry, locale)} for entry in fields]
    return {"key": key, "title": title, "columns": columns, "rows": projected}, flat


def project_content(document: dict, basic: list[dict], identity: dict, locale: str, names: dict[str, str], *,
                    draft_preview: bool = False, layout: dict | None = None) -> dict | None:
    content = document.get("product_content")
    if content is None:
        return None
    sections = content.get("sections", {})
    custom = {item["id"]: item for item in content.get("custom_sections", [])}
    hidden = set(content.get("basic_hidden", []))
    layout = layout or {}
    hidden_fields = layout.get("hidden_fields", {})
    hidden_sections = set(layout.get("hidden_sections", []))
    summary = sections.get("summary", {})
    summary_visible = summary.get("visible", True) and "summary" not in hidden_sections
    summary_fields = {
        name: item.get("value", "").strip() for name, item in summary.get("fields", {}).items()
        if item.get("visible", True) and name not in hidden_fields.get("summary", [])
    } if summary_visible else {}
    basics = {item["key"]: item["value"] for item in basic}
    basics.update({key: measurement_text(value) for key, value in content.get("basic_measurements", {}).items()})
    removed = set(content.get("removed_sections", [])) | hidden_sections
    order = [key for key in dict.fromkeys([*content.get("order", []), *NUMBERED_SECTIONS, *custom])
             if key != "summary" and key not in removed]
    result = []
    for key in order:
        item = custom.get(key) or sections.get(key, {})
        if not item.get("visible", True):
            continue
        definition = SECTIONS.get(key)
        rows = []
        groups = []
        symbol_section = key == "specifications" and any(
            entry["id"] in LABEL_SYMBOLS for entry in item.get("custom", [])
        )
        if key == "basic" or (key == "specifications" and not symbol_section):
            keys = BASIC_FIELDS if key == "basic" else CAPACITY
            rows.extend(public_value(name, names[name], basics.get(name, "")) for name in keys
                        if name not in hidden)
        if key == "basic":
            rows.extend(public_value(entry["key"], localised(entry, locale), identity.get(entry["key"]) or "")
                        for entry in IDENTITY if entry["key"] not in hidden)
        if definition:
            for entry in definition["fields"]:
                field = item.get("fields", {}).get(entry["key"], {})
                value = field.get("value", "").strip()
                if not field.get("visible", True):
                    continue
                href = None
                if entry["key"] == "email" and "@" in value and all(c.isalnum() or c in "@._+-" for c in value):
                    href = f"mailto:{value}"
                if entry["key"] == "phone" and any(c.isdigit() for c in value) and all(c.isdigit() or c in "+ -()" for c in value):
                    href = f"tel:{value.replace(' ', '')}"
                rows.append(public_value(entry["key"], localised(entry, locale), value, entry["kind"], href))
            for group in definition["groups"]:
                group_key = group["key"]
                if (key, group_key) == ("waste", "symbols") and (
                    group_key in hidden_fields.get(key, []) or not item.get("fields", {}).get(group_key, {}).get("visible", True)
                ):
                    continue
                path = f"{key}.{group_key}"
                detail_rows = apply_item_layout(item.get("groups", {}).get(group_key, []), "id",
                                                layout.get("row_order", {}).get(path, []),
                                                layout.get("hidden_rows", {}).get(path, []))
                projected, flat = project_group(group, detail_rows, locale)
                if draft_preview or projected["rows"]:
                    groups.append(projected)
                    rows.extend(flat)
        for entry in item.get("custom", item.get("fields", []) if not definition else []):
            if entry.get("visible", True):
                rows.append(project_custom(key, entry, locale, layout))
        default_title = localised(definition, locale) if definition else ("自定义栏目" if locale == "zh-CN" else "Custom section")
        result.append({
            "key": key, "number": f"{len(result) + 1:02d}",
            "title": item.get("title", "").strip() or default_title,
            "rows": apply_item_layout(rows, "key", layout.get("field_order", {}).get(key, []), hidden_fields.get(key, [])),
            "groups": groups,
        })
    return {"summary": summary_fields, "sections": result, "basic_hidden": sorted(hidden.union(hidden_fields.get("basic", []))),
            "summary_visible": summary_visible}


def has_public_value(row: dict, image_slots: set[str]) -> bool:
    match row.get("kind"):
        case "image":
            return row["structured"]["slot_key"] in image_slots
        case "list":
            return any(item["value"].strip() for item in row["structured"]["items"])
        case "table":
            return any(value.strip() for item in row["structured"]["rows"] for value in item["values"].values())
    return bool(row["value"].strip())


def required_summary_rows(document: dict, basics: list[dict], identity: dict, locale: str, layout: dict) -> dict:
    content = document.get("product_content", {})
    sections = content.get("sections", {})
    summary = sections.get("summary", {})
    hidden_fields = layout.get("hidden_fields", {})
    hidden = set(hidden_fields.get("summary", []))
    if not summary.get("visible", True) or "summary" in layout.get("hidden_sections", []):
        return {}
    rows = {}
    for item in SECTIONS["summary"]["fields"]:
        key = item["key"]
        source = summary.get("fields", {}).get(key, {})
        if key not in hidden and source.get("visible", True):
            override = layout.get({"heading": "h1", "page_title": "title"}.get(key, ""))
            rows[key] = public_value(key, localised(item, locale), override or source.get("value", ""))
    basic_hidden = set(content.get("basic_hidden", [])) | set(hidden_fields.get("basic", []))
    basic = {item["key"]: item["value"] for item in basics}
    manufacturer = sections.get("manufacturer", {})
    manufacturer_name = manufacturer.get("fields", {}).get("name", {})
    hidden_sections = set(content.get("removed_sections", [])) | set(layout.get("hidden_sections", []))
    if ("manufacturer" not in hidden_sections and manufacturer.get("visible", True) and manufacturer_name.get("visible", True)
            and "name" not in hidden_fields.get("manufacturer", [])):
        basic["manufacturer_name"] = manufacturer_name.get("value", "")
    for item in SUMMARY_REFERENCES:
        key = item["key"]
        if key not in hidden and key not in basic_hidden:
            rows[key] = public_value(key, localised(item, locale), basic.get(key) or identity.get(key) or "")
    return rows


def missing_required_fields(document: dict, basic: list[dict], identity: dict, locale: str, layout: dict, files: list[dict]) -> list[dict]:
    required = layout.get("required_fields", {})
    if not required:
        return []
    names = FIELD_NAMES_ZH if locale == "zh-CN" else BASIC_FIELDS
    content = project_content(document, basic, identity, locale, names, layout=layout)
    if not content:
        return []
    sections = {item["key"]: (item["title"], {row["key"]: row for row in item["rows"]}) for item in content["sections"]}
    sections["summary"] = (localised(SECTIONS["summary"], locale), required_summary_rows(document, basic, identity, locale, layout))
    image_slots = {str(file["slot_key"]) for file in files if file.get("content_inline") and file.get("visible", True) and file.get("available", True)}
    missing = []
    for section, keys in required.items():
        section_label, rows = sections.get(section, ("", {}))
        for key in keys:
            row = rows.get(key)
            if row and not has_public_value(row, image_slots):
                missing.append({"section": section, "key": key, "label": row["label"], "section_label": section_label})
    return missing
