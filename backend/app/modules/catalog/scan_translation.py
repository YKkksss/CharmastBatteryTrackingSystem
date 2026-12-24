from collections.abc import Iterator
from copy import deepcopy
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, Field, StringConstraints, field_validator

from app.config import PUBLICATION_LOCALES
from app.errors import ApiError
from app.modules.catalog.entry_schemas import EntryInput
from app.modules.catalog.product_content import CAPACITY, clean_text
from app.modules.catalog.publication_page import FILE_ACTION_LABELS, localized_approved, project_for_page, publication_ui_labels
from app.modules.catalog.scan_layout import initial_scan_document, page_layout
from app.modules.catalog.scan_title import TITLE_TOKEN
from app.modules.translation.engine import (
    ready_translations, register_translation_source, save_manual_translation, store_units, translation_state,
)
from app.modules.translation.translate_worker import protected_pattern


class TranslationRequest(EntryInput):
    locales: Annotated[list[str], Field(max_length=25)] | None = None
    retry: bool = False
    replace: bool = False
    source_locale: str | None = None

    @field_validator("locales")
    @classmethod
    def validate_locales(cls, values):
        if values is not None and set(values) - PUBLICATION_LOCALES:
            raise ValueError("请选择支持的语言。")
        return values

    @field_validator("source_locale")
    @classmethod
    def validate_source_locale(cls, value):
        return translation_locale(value) if value is not None else value


def translation_locale(value: str) -> str:
    if value not in PUBLICATION_LOCALES:
        raise ValueError("请选择支持的语言。")
    return value


ScanTranslationLocale = Annotated[str, AfterValidator(translation_locale)]


TranslationText = Annotated[str, StringConstraints(min_length=1, max_length=18000), AfterValidator(clean_text)]


class TranslationEdit(EntryInput):
    locale: str
    values: Annotated[dict[str, TranslationText], Field(min_length=1, max_length=10000)]
    source_units: Annotated[dict[str, str], Field(max_length=10000)]
    expected_revisions: Annotated[dict[str, UUID | None], Field(max_length=10000)]


FIXED_KEYS = {
    *CAPACITY, "brand_name", "model", "factory_model", "batch_code", "manufacture_date", "manufacture_month",
    "url", "website", "email", "phone", "postal_code", "reference", "version", "date", "signatory", "symbol",
    "limit", "proportion", "unit", "contact",
}


def ui_fields(labels: dict, path: str) -> Iterator[tuple[str, dict | list, str | int]]:
    for key, value in labels.items():
        if isinstance(value, dict):
            yield from ui_fields(value, f"{path}.{key}")
        elif isinstance(value, (tuple, list)):
            yield from ((f"{path}.{key}.{index}", value, index) for index in range(len(value)))
        else:
            yield f"{path}.{key}", labels, key


def page_translation_fields(page: dict) -> Iterator[tuple[str, dict | list, str | int]]:
    for unit in ui_fields(page["ui_labels"], "ui"):
        if unit[0] not in {"ui.field_labels.manufacture_location", "ui.field_labels.factory_model"}:
            yield unit
    for key in ("h1", "title", "home_label"):
        if key in page["layout"]:
            yield f"layout.{key}", page["layout"], key
    content = page["page_content"] or {}
    hidden_basic = set(content.get("basic_hidden", []))
    for item in page["basic_info"]:
        if item["key"] not in FIXED_KEYS | hidden_basic:
            yield f"basic.{item['key']}", item, "value"
    for key in content.get("summary", {}):
        yield f"summary.{key}", content["summary"], key
    for section in content.get("sections", []):
        section_path = f"sections.{section['key']}"
        yield f"{section_path}.title", section, "title"
        for row in section["rows"]:
            if row.get("group"):
                continue
            key = row["key"]
            row_path = f"{section_path}.fields.{key}"
            if key not in {"manufacture_location", "factory_model"}:
                yield f"{row_path}.label", row, "label"
            if key not in FIXED_KEYS and not row.get("href") and row.get("kind") not in {"date", "month", "manufacture_date"}:
                value_path = f"basic.{key}" if key in page["ui_labels"]["field_labels"] else f"{row_path}.value"
                yield value_path, row, "value"
            structured = row.get("structured", {})
            for item in structured.get("items", []):
                yield f"{row_path}.items.{item['id']}", item, "value"
            for column in structured.get("columns", []):
                yield f"{row_path}.columns.{column['id']}", column, "label"
            for item in structured.get("rows", []):
                for key in item["values"]:
                    yield f"{row_path}.rows.{item['id']}.{key}", item["values"], key
        for group in section["groups"]:
            group_path = f"{section_path}.groups.{group['key']}"
            yield f"{group_path}.title", group, "title"
            for column in group["columns"]:
                yield f"{group_path}.columns.{column['key']}", column, "label"
            for index, item in enumerate(group["rows"]):
                for key in item["values"].keys() - FIXED_KEYS:
                    row_id = item.get("id", index)
                    yield f"{group_path}.rows.{row_id}.{key}", item["values"], key
    for slot, labels in page["attachment_labels"].items():
        for key in labels:
            yield f"attachments.{slot}.{key}", labels, key


def translation_projection(approved: dict) -> dict:
    labels = publication_ui_labels("zh-CN" if approved["locale"] == "zh-CN" else "en") | (approved.get("ui_labels") or {})
    labels["identity"] = list(labels["identity"])
    return deepcopy({
        "ui_labels": labels, "layout": approved.get("layout") or {},
        "basic_info": approved["basic_info"], "page_content": approved["page_content"],
        "attachment_labels": {
            str(item["slot_key"]): {key: item.get(key) or "" for key in ("display_name", "description", "category_name")}
            for item in approved["attachments"] if item.get("role") not in {"logo", "favicon"}
        },
    })


def source_units(approved: dict) -> dict[str, str]:
    return {path: parent[key] for path, parent, key in page_translation_fields(translation_projection(approved))
            if isinstance(parent[key], str) and parent[key].strip()}


def localized_projection(approved: dict, values: dict[str, str], original: dict[str, str] | None = None) -> dict:
    projection = translation_projection(approved)
    for path, parent, key in page_translation_fields(projection):
        if path in values and (original is None or original.get(path) == parent[key]):
            parent[key] = values[path]
    return projection


def template_translation_page(layout: dict, locale: str) -> dict:
    document = initial_scan_document({}, layout, locale)
    page_settings = page_layout(layout)
    return {
        "locale": locale, "layout": page_settings, "basic_info": [], "attachments": layout.get("default_attachments", []),
        "page_content": project_for_page(document, [], {}, locale, draft_preview=True, layout=page_settings),
    }


@lru_cache(maxsize=25)
def system_translation_units(locale: str) -> dict[str, str]:
    if locale in {"en", "zh-CN"}:
        units = source_units(template_translation_page({"content_defaults": {}}, locale))
        defaults = source_units(template_translation_page({}, locale))
        units.update({key: text for key, text in defaults.items()
                      if key.startswith(("sections.specifications.", "sections.safety."))})
        return units
    if labels := FILE_ACTION_LABELS.get(locale):
        return {"ui.view": labels[0], "ui.download": labels[1]}
    return {}


def unit_options(locale: str, units: dict[str, str]) -> dict:
    if locale in {"en", "zh-CN"}:
        return {}
    defaults = source_units(template_translation_page({}, "en"))
    return {"field_source_locales": {key: "en" for key, value in units.items() if defaults.get(key) == value}}


async def seed_template_translations(connection, qr: dict, revision: dict, locale: str, units: dict[str, str],
                                     targets: list[str] | None, protected_values: tuple[str, ...]) -> int:
    data = revision.get("translations") or {}
    translations = data.get("units") or {}
    template_locale = data.get("source_locale", "en")
    template_source = source_units(template_translation_page(revision["layout"], template_locale))
    options = unit_options(locale, units)
    native = options.get("field_source_locales", {})
    template_native = unit_options(template_locale, template_source).get("field_source_locales", {})
    pattern = protected_pattern(list(protected_values))
    shared = {
        key for key, value in units.items()
        if value == template_source.get(key) and native.get(key, locale) == template_native.get(key, template_locale)
    }
    if not shared:
        return 0
    await register_translation_source(connection, "qr", qr["id"], locale, units, **options)
    state = await translation_state(connection, "qr", qr["id"], locale, units, **options)
    seeded = 0
    for language in state["languages"]:
        target = language["locale"]
        if targets is not None and target not in targets:
            continue
        current = state["units"].get(target, {})
        stale = state["stale_units"].get(target, {})
        values = {
            key: value for key, value in translations.get(target, {}).items()
            if key in shared and key not in current
            and stale.get(key, {}).get("origin") != "manual"
            and all(match.group() in value for match in pattern.finditer(units[key]))
        }
        if values:
            await store_units(connection, "qr", qr["id"], locale, units, target, values, "automatic", **options)
            seeded += len(values)
    return seeded


async def translation_response(connection, scope: str, subject_id: UUID, locale: str, units: dict[str, str]) -> dict:
    return await translation_state(connection, scope, subject_id, locale, units, **unit_options(locale, units))


def validate_translated_value(key: str, original: str, value: str, pattern) -> None:
    if not value.strip() or sorted(TITLE_TOKEN.findall(original)) != sorted(TITLE_TOKEN.findall(value)):
        raise ApiError(422, "SCAN_TRANSLATION_VALUE", "译文不能为空，标题中的变量需要保留。", details={"field": key})
    if any(match.group() not in value for match in pattern.finditer(original)):
        raise ApiError(422, "SCAN_TRANSLATION_PROTECTED_VALUE", "请保留原文中的标识、数值、单位及链接。",
                       details={"field": key})


async def save_translation_edit(connection, scope: str, subject_id: UUID, locale: str, units: dict[str, str],
                                body: TranslationEdit, *, protected_values: tuple[str, ...] = ()) -> tuple[dict, dict]:
    if body.locale not in PUBLICATION_LOCALES:
        raise ApiError(422, "SCAN_TRANSLATION_LOCALE", "请选择支持的语言。")
    if body.values.keys() - units.keys() or any(units[key] != body.source_units.get(key) for key in body.values):
        raise ApiError(409, "SCAN_TRANSLATION_SOURCE_CHANGED", "原文字段已有更新，请刷新后重新校对。")
    if body.expected_revisions.keys() != body.values.keys():
        raise ApiError(422, "SCAN_TRANSLATION_REVISION_REQUIRED", "请提供本次修改字段的译文版本。")
    pattern = protected_pattern(list(protected_values))
    for key, value in body.values.items():
        validate_translated_value(key, units[key], value, pattern)
    try:
        return await save_manual_translation(connection, scope, subject_id, locale, units, body.locale, body.values,
                                             expected_revisions=body.expected_revisions,
                                             **unit_options(locale, units))
    except ValueError as error:
        raise ApiError(422, "SCAN_TRANSLATION_VALUE", str(error)) from error


async def available_qr_translations(connection, qr_id: UUID, approved: dict) -> dict[str, dict]:
    original = source_units(approved)
    translations = await ready_translations(connection, "qr", qr_id, approved["locale"], original,
                                            **unit_options(approved["locale"], original))
    return {locale: localized_projection(approved, values) for locale, values in translations.items()}


async def qr_preview_translations(connection, qr_id: UUID, approved: dict, target: str) -> dict:
    if target == approved["locale"] and target in {"en", "zh-CN"}:
        return approved
    base = {**approved, "page_content": approved["translation_source_content"]}
    original = source_units(base)
    state = await translation_response(connection, "qr", qr_id, approved["locale"], original)
    values = state["units"].get(target)
    if not values or not any(row["locale"] == target and row["status"] in {"ready", "stale", "source"}
                             for row in state["languages"]):
        raise ApiError(409, "SCAN_TRANSLATION_NOT_READY", "此语言的完整译文尚未准备好。")
    return localized_approved({**approved, "translations": {
        target: localized_projection(approved, values, original),
    }}, target)
