from uuid import UUID

from app.config import PUBLICATION_LOCALES
from app.modules.catalog.batch_attachments import list_revision_refs
from app.modules.catalog.brand_profiles import load_profile, profile_view
from app.modules.catalog.entry_repository import resource_not_found
from app.modules.catalog.product_content import FIELD_NAMES_ZH, IDENTITY, NUMBERED_SECTIONS, SECTIONS, SUMMARY_REFERENCES
from app.modules.catalog.scan_content_defaults import template_defaults
from app.modules.catalog.scan_templates import scan_template_revision
from app.modules.catalog.scan_translation import source_units, template_translation_page


LAYOUT_FIELDS = {
    "variant": "版式", "h1": "页面主标题", "title": "浏览器标题", "home_visible": "官网入口显示",
}
VARIANTS = {"single_column": "单栏", "wide": "宽版", "brand_default": "品牌默认"}
COLOR_FIELDS = {
    "heading": "主标题颜色", "section_heading": "栏目标题颜色", "table_header_background": "表头底色",
    "table_header_text": "表头文字颜色", "table_border": "表格边框颜色", "table_background": "表格底色",
}
LAYOUT_LISTS = {
    "section_order": "栏目顺序", "hidden_sections": "隐藏栏目", "field_order": "字段顺序",
    "hidden_fields": "隐藏字段", "required_fields": "必填字段", "row_order": "明细行顺序",
    "hidden_rows": "隐藏明细行", "attachment_order": "附件顺序", "hidden_attachments": "隐藏附件",
}
ASSET_ROLES = {"logo": "品牌 Logo", "favicon": "站点图标"}
UI_FIELDS = {
    "title": "默认页面标题", "contents": "目录", "reports": "测试报告", "home": "品牌官网",
    "view": "查看附件", "download": "下载附件", "documents": "附件", "back_to_top": "返回顶部",
    "close": "关闭", "language": "切换语言", "language_search": "语言搜索",
    "language_fallback": "语言回退提示", "manufacturer": "制造商", "other_reports": "其他报告",
}
MATERIAL_LABELS = {"primary_color": "品牌主色", "public_name": "公开品牌名", "official_website_url": "品牌官网",
                   "logo_width": "Logo 宽度"}


async def brand_materials(connection, brand_id: UUID) -> dict:
    profile = await load_profile(connection, brand_id)
    theme = profile_view(profile)
    materials = {key: theme[key] for key in MATERIAL_LABELS if theme.get(key) is not None}
    if theme["logo_file_id"]:
        materials["logo"] = {"version_id": str(theme["logo_file_id"])}
    for item in await list_revision_refs(connection, brand_id, profile["revision_id"]):
        if item["role"] in ASSET_ROLES:
            materials[item["role"]] = {
                "name": item["display_name"] or item["original_filename"],
                "version": item["version_label"] or item["version_no"],
                "version_id": str(item["file_version_id"]),
            }
    return materials


def template_version(name: str, *, revision_id: UUID | None = None, number: int | None = None,
                     layout: dict | None = None, translations: dict | None = None) -> dict:
    return {"name": name, "revision_id": str(revision_id) if revision_id else None, "version": number,
            "layout": layout, "translations": translations}


async def approved_version(connection, row: dict) -> dict | None:
    if revision_id := row["approved_revision_id"]:
        revision = await scan_template_revision(connection, row["brand_id"], revision_id)
        return template_version(row["name"], revision_id=revision_id, number=revision["revision_number"])
    if row["is_default"]:
        return template_version(row["name"], layout={})
    return None


async def active_version(connection, row: dict) -> dict:
    revision_id = row["brand_active_revision_id"]
    if revision_id is None:
        return template_version("默认模板", layout={})
    result = await connection.execute("""
        SELECT n.name, r.revision_number
        FROM public.brand_scan_template_revisions r
        JOIN public.named_brand_scan_templates n ON n.brand_id = r.brand_id AND n.id = r.template_id
        WHERE r.brand_id = %s AND r.id = %s
    """, (row["brand_id"], revision_id))
    name, number = await result.fetchone()
    return template_version(name, revision_id=revision_id, number=number)


async def freeze_comparison(connection, row: dict, operation: str, activate: bool,
                            revision_id: UUID | None, revision_number: int | None, translations: dict | None) -> dict:
    materials = await brand_materials(connection, row["brand_id"])
    before = await (active_version(connection, row) if activate else approved_version(connection, row))
    if operation == "delete":
        if before is None or row["draft"] is not None:
            before = template_version(row["name"], layout=row["draft"] or {}, translations=translations)
        return {"kind": "delete", "baseline": "selected", "before": before, "after": None,
                "before_materials": materials, "after_materials": None}
    after = template_version(row["name"], revision_id=revision_id, number=revision_number,
                             layout=None if revision_id else {})
    before_materials = None
    if before and before["revision_id"]:
        result = await connection.execute("""
            SELECT comparison_snapshot->'after_materials'
            FROM public.brand_scan_template_reviews
            WHERE brand_id = %s AND revision_id = %s AND status = 'approved'
              AND operation IN ('content', 'activate') AND comparison_snapshot IS NOT NULL
            ORDER BY decided_at DESC, id DESC LIMIT 1
        """, (row["brand_id"], before["revision_id"]))
        if record := await result.fetchone():
            before_materials = record[0]
    kind = operation
    if operation == "content":
        kind = "restore" if row["draft_restored_from_revision_id"] else (
            "update" if row["approved"] is not None else "create"
        )
    return {
        "kind": kind, "baseline": "active" if activate else "approved",
        "before": before, "after": after, "before_materials": before_materials, "after_materials": materials,
        "restored_from_version": row["draft_restored_from_revision_number"] if kind == "restore" else None,
    }


async def read_version(connection, brand_id: UUID, version: dict | None) -> dict | None:
    if not version or not version["revision_id"]:
        return version
    revision = await scan_template_revision(connection, brand_id, version["revision_id"])
    return {**version, "layout": revision["layout"], "translations": revision["translations"]}


def section_label(key: str) -> str:
    return SECTIONS.get(key, {}).get("zh", key)


def field_label(section: str, key: str, names: dict) -> str:
    if key in names:
        return names[key]
    fields = SECTIONS.get(section, {}).get("fields", ())
    if section == "summary":
        fields = (*fields, *SUMMARY_REFERENCES)
    if section == "basic":
        fields = (*fields, *IDENTITY)
    return next((item["zh"] for item in fields if item["key"] == key), FIELD_NAMES_ZH.get(key, key))


def display_value(value) -> str:
    if type(value) is bool:
        return "显示" if value else "隐藏"
    return str(value)


def layout_entries(version: dict | None, materials: dict | None) -> dict:
    if version is None:
        return {}
    layout = version["layout"]
    entries = {
        ("layout", key): ("版式与标题", label, VARIANTS.get(layout[key], layout[key]) if key == "variant"
                          else display_value(layout[key]))
        for key, label in LAYOUT_FIELDS.items() if key in layout
    }
    entries[("layout", "variant")] = entries.get(("layout", "variant"), ("版式与标题", "版式", "品牌默认"))
    for key, value in layout.get("colors", {}).items():
        entries[("colors", key)] = ("颜色", COLOR_FIELDS.get(key, key), value)
    defaults = template_defaults(layout)
    roles = {"product_image": "产品图片", "symbol": "回收标识", "declaration": "符合性声明", "report": "报告"}
    for index, item in enumerate(layout.get("default_attachments", []), 1):
        label = roles[item["role"]]
        detail = " · ".join(filter(None, (str(index), label, item["display_name"], item.get("original_filename"),
            item.get("version_label") or str(item.get("version_no") or ""), display_value(item["visible"]),
            item.get("description"), item["file_version_id"])))
        entries[("attachment", item["slot_key"])] = ("默认附件", label, detail)
    item_names = {}
    for section, content in defaults.items():
        label = section_label(section)
        entries[("content", section, "title")] = (label, "栏目标题", content["title"])
        for key, text in content.get("field_values", {}).items():
            entries[("content", section, key, "value")] = (
                label, f"{field_label(section, key, item_names)} · 默认值", display_value(text),
            )
        for item in content["items"]:
            key = item["id"]
            name = item["label"] or key
            item_names[key] = name
            for prop, title in (("label", "名称"), ("value", "默认值"), ("visible", "显隐")):
                entries[("content", section, key, prop)] = (label, f"{name} · {title}", display_value(item[prop]))
        if content["items"]:
            item_order = " → ".join(item_names[item["id"]] for item in content["items"])
            entries[("content", section, "order")] = (label, "默认字段顺序", item_order)
    material_names = {
        value["version_id"]: value.get("name") or ASSET_ROLES[key]
        for key, value in (materials or {}).items() if key in ASSET_ROLES
    }
    for name, label in LAYOUT_LISTS.items():
        value = layout.get(name)
        category = "显隐与必填" if name.startswith(("hidden", "required")) else "展示顺序"
        if name == "section_order":
            keys = dict.fromkeys((*(value or []), *NUMBERED_SECTIONS))
            entries[("list", name)] = (category, label, " → ".join(map(section_label, keys)))
        elif isinstance(value, list) and value:
            labels = map(section_label, value) if name == "hidden_sections" else (material_names.get(key, key) for key in value)
            entries[("list", name)] = (category, label, " → ".join(labels))
        elif isinstance(value, dict):
            for scope, keys in value.items():
                if not keys:
                    continue
                section, _, group = scope.partition(".")
                title = section_label(section)
                if group:
                    groups = SECTIONS.get(section, {}).get("groups", [])
                    title += " · " + next((item["zh"] for item in groups if item["key"] == group), group)
                values = " → ".join(field_label(section, key, item_names) for key in keys)
                entries[("list", name, scope)] = (category, f"{title} · {label}", values)
    return entries


def material_entries(materials: dict | None) -> dict:
    entries = {}
    for key, value in (materials or {}).items():
        if key in ASSET_ROLES:
            name = value.get("name") or ASSET_ROLES[key]
            version = f"V{value['version']}" if value.get("version") else None
            text = " · ".join(part for part in (name, version, value["version_id"]) if part)
            entries[key] = ("品牌素材", ASSET_ROLES[key], text)
        else:
            entries[key] = ("品牌素材", MATERIAL_LABELS[key], str(value))
    return entries


def differences(before: dict, after: dict) -> list[dict]:
    changes = []
    for key in dict.fromkeys((*before, *after)):
        old, new = before.get(key), after.get(key)
        if old and new and old[2:] == new[2:]:
            continue
        section, label, *_ = new or old
        changes.append({"section": section, "field": label, "before": old[2] if old else None,
                        "after": new[2] if new else None})
    return changes


def translation_entries(version: dict | None, locale: str) -> dict:
    if not version:
        return {}
    translations = version["translations"] or {}
    layout = version["layout"]
    names = {item["id"]: item["label"] for section in template_defaults(layout).values()
             for item in section["items"]}
    entries = {}
    for path, value in translations.get("units", {}).get(locale, {}).items():
        kind, _, field = path.partition(".")
        if kind == "sections":
            section, _, parts = field.partition(".")
            section_name = section_label(section)
            subgroup, _, detail = parts.partition(".")
            if subgroup == "fields":
                key, _, suffix = detail.partition(".")
                suffix = {"label": "字段名称", "value": "字段内容"}.get(suffix, suffix)
                label = f"{field_label(section, key, names)} · {suffix}" if suffix else field_label(section, key, names)
            else:
                label = "栏目标题" if parts == "title" else detail or parts
        elif kind == "ui":
            section_name, label = "页面文案", UI_FIELDS.get(field, field)
        elif kind == "layout":
            section_name, label = "版式与标题", LAYOUT_FIELDS.get(field, field)
        else:
            section_name, label = section_label(kind), field_label(kind, field, names)
        entries[path] = (section_name, label, value)
    return entries


def language_progress(version: dict | None) -> list[dict]:
    if not version:
        return []
    translations = version["translations"] or {}
    if "languages" in translations:
        return translations["languages"]
    if not translations:
        return []
    source = translations["source_locale"]
    units = translations.get("source_units") or source_units(template_translation_page(version["layout"], source))
    result = []
    for target in [source, *sorted(PUBLICATION_LOCALES - {source})]:
        done = len(units.keys() & translations["units"].get(target, {}).keys())
        status = ("source" if target == source else "ready") if done == len(units) else "partial" if done else "missing"
        result.append({"locale": target, "status": status, "done": done, "total": len(units), "error": None})
    return result


def version_info(version: dict | None) -> dict | None:
    if version is None:
        return None
    return {key: version[key] for key in ("name", "revision_id", "version")}


async def compare_template_review(connection, review_id: UUID, locale: str | None) -> dict:
    result = await connection.execute("""
        SELECT brand_id, comparison_snapshot, impact_snapshot, revision_id
        FROM public.brand_scan_template_reviews WHERE id = %s
    """, (review_id,))
    record = await result.fetchone()
    if record is None:
        raise resource_not_found()
    brand_id, snapshot, impact, revision_id = record
    if snapshot is None:
        proposed = None
        if revision_id:
            revision = await scan_template_revision(connection, brand_id, revision_id)
            proposed = template_version("", revision_id=revision_id, number=revision["revision_number"],
                                        layout=revision["layout"], translations=revision["translations"])
        return {"available": False, "impact": impact, "translation_progress": language_progress(proposed)}
    before = await read_version(connection, brand_id, snapshot["before"])
    after = await read_version(connection, brand_id, snapshot["after"])
    before_materials, after_materials = snapshot["before_materials"], snapshot["after_materials"]
    layout_changes = differences(layout_entries(before, before_materials), layout_entries(after, after_materials))
    materials = material_entries(after_materials if after else before_materials)
    if after is not None and (before is None or before_materials is not None):
        layout_changes += differences(material_entries(before_materials), material_entries(after_materials))
    source = ((after or before).get("translations") or {}).get("source_locale") if after or before else None
    selected_locale = locale or source or "en"
    translated_changes = differences(translation_entries(before, selected_locale), translation_entries(after, selected_locale))
    return {
        "available": True, "impact": impact, "kind": snapshot["kind"], "baseline": snapshot["baseline"],
        "before": version_info(before), "after": version_info(after),
        "restored_from_version": snapshot.get("restored_from_version"),
        "changes": layout_changes, "materials": [{"label": label, "value": value} for _, label, value in materials.values()],
        "materials_comparable": before is None or before_materials is not None,
        "translation_changes": translated_changes, "translation_progress": language_progress(after or before),
        "previous_translation_progress": language_progress(before) if after else [],
        "locale": selected_locale,
    }
