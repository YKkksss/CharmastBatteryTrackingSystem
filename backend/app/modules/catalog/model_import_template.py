from collections import Counter
from copy import deepcopy

from app.modules.catalog.model_import_parser import field_key
from app.modules.catalog.product_content import CAPACITY, SECTIONS, STRUCTURED_TYPES, form_from_document


def merge_custom_fields(defaults: list[dict], excel: list[dict]) -> list[dict]:
    merged = deepcopy(defaults)
    counts = Counter(field_key(item["label"]) for item in defaults)
    targets = {field_key(item["label"]): item for item in merged if counts[field_key(item["label"])] == 1}
    excel_counts = Counter(field_key(item["label"]) for item in excel)
    for item in excel:
        if not item["value"].strip():
            continue
        label = field_key(item["label"])
        target = targets.get(label) if excel_counts[label] == 1 and label else None
        if target is None or target.get("kind") in STRUCTURED_TYPES:
            merged.append(item)
        else:
            target["value"] = item["value"]
    return merged


def apply_import_template(row: dict, snapshot: dict) -> dict:
    template = form_from_document(snapshot["source_data"], snapshot["source_locale"])
    basic_info = {key: value for key, value in row["basic_info"].items() if value.strip()}
    excel = row["content"]
    merged = deepcopy(template["content"])
    if measurements := merged.get("basic_measurements"):
        merged["basic_measurements"] = {key: value for key, value in measurements.items() if key not in basic_info}
    sections = merged.setdefault("sections", {})
    warnings = list(row.get("warnings", []))
    filled_sections = {"basic"} if basic_info else set()
    if basic_info.keys() & set(CAPACITY):
        filled_sections.add("specifications")
    for key, incoming in excel.get("sections", {}).items():
        fields = {name: item for name, item in incoming.get("fields", {}).items() if item["value"].strip()}
        custom = [item for item in incoming.get("custom", []) if item["value"].strip()]
        if not fields and not custom:
            continue
        filled_sections.add(key)
        current = sections.setdefault(key, {})
        current_fields = current.setdefault("fields", {})
        for name, item in fields.items():
            current_fields.setdefault(name, {**item})["value"] = item["value"]
        if custom:
            current["custom"] = merge_custom_fields(current.get("custom", []), custom)
    if excel.get("custom_sections"):
        custom_sections = merged.setdefault("custom_sections", [])
        for incoming in excel["custom_sections"]:
            title = incoming["title"]
            matches = [section for section in custom_sections if section["title"] == title]
            if title in {"英国授权代表", "进口商信息"} and len(matches) == 1:
                target = matches[0]
                target["fields"] = merge_custom_fields(target["fields"], incoming["fields"])
            else:
                custom_sections.append(incoming)
    for key in list(merged.get("removed_sections", [])):
        if key in filled_sections:
            merged["removed_sections"].remove(key)
            sections.setdefault(key, {})["visible"] = False
            warnings.append(f"「{SECTIONS[key]['zh']}」在模板中已移除，Excel 填写的内容已保留在隐藏栏目。")
    return {
        **row,
        "locale": row["locale"] if filled_sections else template["locale"],
        "basic_info": {**template["basic_info"], **basic_info},
        "content": merged,
        "warnings": warnings,
        "template_revision_id": snapshot["id"],
    }
