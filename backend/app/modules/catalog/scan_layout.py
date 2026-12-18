from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, StrictBool, StringConstraints, field_validator

from app.modules.catalog.brand_support import validate_display_text
from app.modules.catalog.batch_attachments import BatchAttachment
from app.modules.catalog.entry_content import BASIC_FIELDS
from app.modules.catalog.entry_schemas import EntryInput
from app.modules.catalog.product_content import CAPACITY, IDENTITY, NUMBERED_SECTIONS, SECTIONS, SUMMARY_REFERENCES, secure_url
from app.modules.catalog.scan_content_defaults import CATEGORY_VALUES, SectionDefaults, with_content_defaults
from app.modules.catalog.scan_title import validate_scan_title


HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$", to_lower=True)]
LayoutText = Annotated[
    str, StringConstraints(max_length=120), AfterValidator(validate_display_text), AfterValidator(validate_scan_title),
]
ColorSlot = Literal["heading", "section_heading", "table_header_background", "table_header_text", "table_border", "table_background"]
SectionFieldList = Annotated[dict[str, Annotated[list[str], Field(max_length=64)]], Field(max_length=len(SECTIONS) + 20)]


def canonical_id(value: str) -> str:
    return str(UUID(value))


StableId = Annotated[str, AfterValidator(canonical_id)]
RowList = Annotated[dict[str, Annotated[list[StableId], Field(max_length=100)]], Field(max_length=1500)]
AttachmentList = Annotated[list[StableId], Field(max_length=100)]


def is_custom_id(key: str) -> bool:
    try:
        return str(UUID(key)) == key
    except ValueError:
        return False


def unique_items(values: list) -> list:
    if len(values) != len(set(values)):
        raise ValueError("排版设置不能包含重复标识。")
    return values


class ScanTitleLayout(EntryInput):
    h1: LayoutText | None = None
    title: LayoutText | None = None

    @field_validator("h1", "title")
    @classmethod
    def blank_title_inherits(cls, value):
        return value if value and value.strip() else None


class ScanPageLayout(ScanTitleLayout):
    variant: Literal["brand_default", "single_column", "wide"] | None = None
    colors: Annotated[dict[ColorSlot, HexColor], Field(max_length=6)] | None = None
    home_url: Annotated[str, StringConstraints(max_length=2048), AfterValidator(validate_display_text)] | None = None
    home_visible: StrictBool | None = None
    field_order: SectionFieldList | None = None
    hidden_fields: SectionFieldList | None = None
    required_fields: SectionFieldList | None = None
    row_order: RowList | None = None
    hidden_rows: RowList | None = None
    attachment_order: AttachmentList | None = None
    hidden_attachments: AttachmentList | None = None

    @field_validator("home_url")
    @classmethod
    def validate_home(cls, value):
        if value and not secure_url(value):
            raise ValueError("官网跳转地址必须使用有效的 HTTPS 链接。")
        return value

    @field_validator("field_order", "hidden_fields", "required_fields")
    @classmethod
    def validate_field_order(cls, value):
        for name, keys in (value or {}).items():
            section = SECTIONS.get(name)
            if section is None and not is_custom_id(name):
                raise ValueError("字段设置包含未知栏目。")
            field_keys = {item["key"] for item in section["fields"]} if section else set()
            if name == "basic":
                field_keys.update(BASIC_FIELDS)
                field_keys.add("factory_model")
                field_keys.update(item["key"] for item in IDENTITY)
            elif name == "specifications":
                field_keys.update(CAPACITY)
            elif name == "summary":
                field_keys.update(item["key"] for item in SUMMARY_REFERENCES)
            unique_items(keys)
            if any(not is_custom_id(key) for key in set(keys) - field_keys):
                raise ValueError("字段设置包含未知字段。")
        return value

    @field_validator("row_order", "hidden_rows")
    @classmethod
    def validate_rows(cls, value):
        groups = {f"{key}.{group['key']}" for key, section in SECTIONS.items() for group in section["groups"]}
        for key, rows in (value or {}).items():
            section, _, group = key.partition(".")
            if key not in groups and not (
                (section in NUMBERED_SECTIONS or is_custom_id(section)) and is_custom_id(group)
            ):
                raise ValueError("明细行设置包含未知的表格。")
            unique_items(rows)
        return value

    @field_validator("attachment_order", "hidden_attachments")
    @classmethod
    def validate_attachment_slots(cls, value):
        return unique_items(value) if value else value


class BrandScanLayout(ScanPageLayout):
    section_order: Annotated[list[str], Field(max_length=len(NUMBERED_SECTIONS) + 20)] | None = None
    hidden_sections: Annotated[list[str], Field(max_length=len(SECTIONS) + 20)] | None = None

    @field_validator("section_order", "hidden_sections")
    @classmethod
    def validate_sections(cls, value, info):
        keys = value or []
        allowed = NUMBERED_SECTIONS if info.field_name == "section_order" else SECTIONS
        unique_items(keys)
        if any(not is_custom_id(key) for key in set(keys) - set(allowed)):
            raise ValueError("模板包含未知栏目。")
        return value


class TemplateAttachment(BatchAttachment):
    available: bool | None = Field(None, exclude=True)
    file_id: UUID | None = Field(None, exclude=True)
    original_filename: str | None = Field(None, max_length=1024, exclude=True)
    version_label: str | None = Field(None, max_length=256, exclude=True)
    version_no: int | None = Field(None, exclude=True)
    media_type: str | None = Field(None, max_length=256, exclude=True)
    category_name: str | None = Field(None, max_length=256, exclude=True)


class BrandTemplateLayout(BrandScanLayout):
    content_defaults: dict[str, SectionDefaults] | None = None
    default_attachments: Annotated[list[TemplateAttachment], Field(max_length=100)] | None = None

    @field_validator("default_attachments")
    @classmethod
    def check_attachments(cls, value):
        items = value or []
        unique_items([item.slot_key for item in items])
        if any(item.external_url or item.role not in {"report", "declaration", "product_image", "symbol"} for item in items):
            raise ValueError("模板附件须选择文件库中的图片、声明或报告。")
        if sum(item.role == "declaration" for item in items) > 1:
            raise ValueError("只能选择一份符合性声明。")
        if len({(item.role, item.file_version_id) for item in items}) != len(items):
            raise ValueError("同一用途不能重复添加相同文件版本。")
        return value

    @field_validator("content_defaults")
    @classmethod
    def check_defaults(cls, value):
        if value is not None:
            if value.keys() - set(NUMBERED_SECTIONS):
                raise ValueError("默认内容只能设置在预设正文栏目中。")
            for key, section in value.items():
                if section.field_values and (key != "category" or section.field_values.keys() - CATEGORY_VALUES.keys()):
                    raise ValueError("类别专属合规声明的默认值包含未知字段。")
            unique_items([item.id for section in value.values() for item in section.items])
            if sum(len(section.model_dump_json()) for section in value.values()) > 200_000:
                raise ValueError("模板默认内容超出容量限制。")
        return value


def initial_scan_document(document: dict, layout: dict, locale: str) -> dict:
    return apply_default_sections(with_content_defaults(document, layout, locale), layout)


def apply_default_sections(document: dict, layout: dict) -> dict:
    if not (layout.get("section_order") or layout.get("hidden_sections")):
        return document
    content = document.get("product_content") or {}
    removed = set(content.get("removed_sections", []))
    sections = dict(content.get("sections", {}))
    hidden = set(layout.get("hidden_sections", []))
    custom = {item["id"]: item for item in content.get("custom_sections", [])}
    for key in hidden:
        if key in SECTIONS and key not in removed:
            sections[key] = {**sections.get(key, {}), "visible": False}
    allowed = (set(NUMBERED_SECTIONS) | custom.keys()) - removed
    order = dict.fromkeys((*layout.get("section_order", []), *content.get("order", []), *NUMBERED_SECTIONS, *custom))
    result = {**content, "sections": sections, "order": [key for key in order if key in allowed]}
    if custom:
        result["custom_sections"] = [{**item, "visible": False} if key in hidden else item for key, item in custom.items()]
    return {**document, "product_content": result}


def page_layout(layout: dict) -> dict:
    return {key: value for key, value in layout.items()
            if key not in {"section_order", "hidden_sections", "content_defaults", "default_attachments"}}


def brand_template_layout(layout: dict) -> dict:
    return {key: value for key, value in layout.items() if key != "home_url"}
