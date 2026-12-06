from typing import Annotated, ClassVar, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AfterValidator, Field, StrictBool, StringConstraints, field_validator, model_validator

from app.modules.catalog.brand_support import validate_display_text
from app.modules.catalog.entry_content import BASIC_FIELDS, basic_info_view, with_basic_info
from app.modules.catalog.entry_schemas import BasicInfo, EntryInput


def field(key: str, zh: str, en: str, kind: str = "text") -> dict:
    return {"key": key, "zh": zh, "en": en, "kind": kind}


def group(key: str, zh: str, en: str, *fields: dict) -> dict:
    return {"key": key, "zh": zh, "en": en, "fields": fields}


def section(key: str, number: str, zh: str, en: str, fields=(), groups=()) -> dict:
    return {"key": key, "number": number, "zh": zh, "en": en, "fields": fields, "groups": groups}


CAPACITY = ("approximate_weight", "rated_capacity", "nominal_energy", "rated_voltage")
IDENTITY = (
    field("model", "品牌型号", "Model"), field("factory_model", "工厂型号", "Factory model"),
    field("color", "颜色", "Colour"), field("brand_name", "品牌", "Brand"),
    field("manufacture_month", "制造年月", "Manufactured"), field("batch_code", "实际批号", "Batch number"),
)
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
    section("basic", "01", "基本信息", "Basic information"),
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
FieldKind = Literal["text", "textarea", "https", "date"]


class ContentValue(EntryInput):
    value: ContentText = ""
    visible: StrictBool = True


class ContentRow(EntryInput):
    id: UUID
    values: Annotated[dict[str, ContentText], Field(max_length=8)] = Field(default_factory=dict)
    visible: StrictBool = True


class CustomValue(ContentValue):
    id: UUID
    label: LabelText = ""
    kind: FieldKind = "text"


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


def check_link(kind: str, value: str) -> None:
    if kind == "https" and (text := value.strip()) and not secure_url(text):
        raise ValueError("外部链接必须使用有效的 HTTPS 地址。")


def check_fields(values: dict[str, str], definitions: tuple, require_secure_links: bool) -> None:
    allowed = {item["key"]: item for item in definitions}
    if values.keys() - allowed.keys():
        raise ValueError("栏目包含未知字段。")
    if require_secure_links:
        for key, value in values.items():
            check_link(allowed[key]["kind"], value)


class ProductContent(EntryInput):
    require_secure_links: ClassVar[bool] = True

    sections: Annotated[dict[str, ContentSection], Field(max_length=len(LAYOUT))] = Field(default_factory=dict)
    custom_sections: Annotated[list[CustomSection], Field(max_length=20)] = Field(default_factory=list)
    order: Annotated[list[str], Field(max_length=len(LAYOUT) + 20)] = Field(default_factory=list)
    basic_hidden: Annotated[list[str], Field(max_length=20)] = Field(default_factory=list)
    removed_sections: Annotated[list[str], Field(max_length=len(NUMBERED_SECTIONS))] = Field(default_factory=list, exclude_if=lambda values: not values)

    @field_validator("basic_hidden")
    @classmethod
    def valid_hidden(cls, values):
        if set(values) - (set(BASIC_FIELDS) | {item["key"] for item in IDENTITY}):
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
            check_fields({name: item.value for name, item in section.fields.items()}, definition["fields"], self.require_secure_links)
            groups = {item["key"]: item for item in definition["groups"]}
            if section.groups.keys() - groups.keys():
                raise ValueError("栏目包含未知的明细组。")
            for name, rows in section.groups.items():
                for row in rows:
                    identifiers.append(row.id)
                    check_fields(row.values, groups[name]["fields"], self.require_secure_links)
            custom_fields.extend(section.custom)
        for item in custom_fields:
            if self.require_secure_links:
                check_link(item.kind, item.value)
            identifiers.append(item.id)
        if len(identifiers) != len(set(identifiers)) or len(self.model_dump_json()) > 250_000:
            raise ValueError("字段标识重复，或草稿超过资料容量上限。")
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
    updated = with_basic_info(document, form.basic_info.values_for_draft())
    content = form.content.model_dump(mode="json")
    removed = set(form.content.removed_sections)
    if removed:
        content["sections"] = {key: item for key, item in content["sections"].items() if key not in removed}
        content["order"] = [key for key in content["order"] if key not in removed]
    updated["product_content"] = content
    return updated


def file_section(item: dict) -> str:
    return ATTACHMENT_SECTIONS.get(item.get("role"), "reports")


def visible_files(document: dict, files: list[dict]) -> list[dict]:
    content = document.get("product_content", {})
    sections = content.get("sections", {})
    removed = set(content.get("removed_sections", []))
    return [item for item in files if (key := file_section(item)) not in removed and sections.get(key, {}).get("visible", True)]


def localised(item: dict, locale: str) -> str:
    return item["zh" if locale == "zh-CN" else "en"]


def public_value(key: str, label: str, value: str, kind: str = "text", href: str | None = None) -> dict:
    return {"key": key, "label": label, "value": value, "href": href or (secure_url(value) if kind == "https" else None)}


def project_group(definition: dict, rows: list[dict], locale: str, draft_preview: bool) -> tuple[dict, list[dict]]:
    key = definition["key"]
    title = localised(definition, locale)
    fields = definition["fields"]
    projected = []
    flat = []
    for row in rows:
        if not row.get("visible", True):
            continue
        values = {entry["key"]: row["values"].get(entry["key"], "").strip() for entry in fields}
        if not draft_preview and not any(values.values()):
            continue
        href = secure_url(values["url"]) if key == "links" else None
        projected.append({"values": values, "href": href})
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
                    draft_preview: bool = False) -> dict | None:
    content = document.get("product_content")
    if content is None:
        return None
    sections = content.get("sections", {})
    custom = {item["id"]: item for item in content.get("custom_sections", [])}
    hidden = set(content.get("basic_hidden", []))
    summary = sections.get("summary", {})
    summary_fields = {
        name: item["value"] for name, item in summary.get("fields", {}).items()
        if item.get("visible", True) and item.get("value", "").strip()
    } if summary.get("visible", True) else {}
    basics = {item["key"]: item["value"] for item in basic}
    removed = set(content.get("removed_sections", []))
    order = [key for key in dict.fromkeys([*content.get("order", []), *NUMBERED_SECTIONS, *custom])
             if key != "summary" and key not in removed]
    result = []
    for index, key in enumerate(order, start=1):
        item = custom.get(key) or sections.get(key, {})
        if not item.get("visible", True):
            continue
        definition = SECTIONS.get(key)
        rows = []
        groups = []
        if key in {"basic", "specifications"}:
            keys = BASIC_FIELDS if key == "basic" else CAPACITY
            rows.extend(public_value(name, names[name], basics.get(name, "")) for name in keys
                        if name not in hidden and (draft_preview or name in basics))
        if key == "basic":
            rows.extend(public_value(entry["key"], localised(entry, locale), identity.get(entry["key"]) or "")
                        for entry in IDENTITY if entry["key"] not in hidden and (draft_preview or identity.get(entry["key"])))
        if definition:
            for entry in definition["fields"]:
                field = item.get("fields", {}).get(entry["key"], {})
                value = field.get("value", "").strip()
                if not field.get("visible", True) or (not value and not draft_preview):
                    continue
                href = None
                if entry["key"] == "email" and "@" in value and all(c.isalnum() or c in "@._+-" for c in value):
                    href = f"mailto:{value}"
                if entry["key"] == "phone" and any(c.isdigit() for c in value) and all(c.isdigit() or c in "+ -()" for c in value):
                    href = f"tel:{value.replace(' ', '')}"
                rows.append(public_value(entry["key"], localised(entry, locale), value, entry["kind"], href))
            for group in definition["groups"]:
                projected, flat = project_group(group, item.get("groups", {}).get(group["key"], []), locale, draft_preview)
                if draft_preview or projected["rows"]:
                    groups.append(projected)
                    rows.extend(flat)
        for entry in item.get("custom", item.get("fields", []) if not definition else []):
            label, value = entry.get("label", "").strip(), entry.get("value", "").strip()
            if entry.get("visible", True) and (draft_preview or (label and value)):
                label = label or ("自定义字段" if locale == "zh-CN" else "Custom field")
                rows.append(public_value(entry["id"], label, value, entry["kind"]))
        default_title = localised(definition, locale) if definition else (
            ("自定义栏目" if locale == "zh-CN" else "Custom section") if draft_preview else ""
        )
        result.append({
            "key": key, "number": f"{index:02d}",
            "title": item.get("title", "").strip() or default_title,
            "rows": rows, "groups": groups,
        })
    return {"summary": summary_fields, "sections": result, "basic_hidden": sorted(hidden),
            "summary_visible": summary.get("visible", True)}
