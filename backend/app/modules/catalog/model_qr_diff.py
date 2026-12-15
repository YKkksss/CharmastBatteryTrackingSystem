from app.modules.catalog.product_content import FIELD_NAMES_ZH, IDENTITY, SECTIONS, SUMMARY_REFERENCES
from app.modules.catalog.publication_page import BASIC_GROUPS, IDENTITY_KEYS, publication_ui_labels


LAYOUT_LABELS = {
    "h1": "页面主标题", "title": "浏览器标题", "variant": "版式",
    "heading": "主标题颜色", "section_heading": "栏目标题颜色",
    "table_header_background": "表头底色", "table_header_text": "表头文字颜色",
    "table_border": "表格边框颜色", "table_background": "表格底色",
}
VARIANTS = {"single_column": "单栏", "wide": "宽版", "brand_default": "品牌默认"}
ORDER_FIELDS = {"row_order", "field_order", "section_order", "attachment_order"}
COPY_LABELS = {
    "heading": "默认页标题", "basic": "基本信息标题", "documents": "文档标题", "view_documents": "查看文件",
    "contents": "目录", "brand_website": "Home 链接文案", "language": "当前语言",
    "view": "查看附件", "download": "下载附件", "top": "回到顶部", "skip": "跳转至正文",
    "choose_language": "选择语言", "close": "关闭", "image": "图片占位",
    "language_search": "搜索语言", "language_empty": "语言搜索空态", "language_fallback": "语言回退提示",
    "manufacturer": "制造商摘要", "other_reports": "其他报告",
}


def numbered(items: list[str]) -> str:
    return "\n".join(f"{index}. {item}" for index, item in enumerate(items, 1))


def text_value(row: dict) -> str:
    value = row.get("structured") or {}
    if row.get("kind") == "list":
        return numbered([item["value"] for item in value.get("items", [])])
    if row.get("kind") == "table":
        columns = value.get("columns", [])
        return numbered([
            " · ".join(f"{column['label']}：{item['values'].get(column['id'], '—')}" for column in columns)
            for item in value.get("rows", [])
        ]) or " · ".join(column["label"] for column in columns)
    if row.get("kind") == "image":
        return value.get("alt") or row.get("value") or ""
    return row.get("value") or row.get("href") or ""


def table_content(row: dict) -> tuple:
    table = row.get("structured") or {}
    columns = tuple(column["id"] for column in table.get("columns", []))
    rows = tuple((item["id"], tuple(item["values"].get(key, "") for key in columns)) for item in table.get("rows", []))
    return columns, rows


def attachment_value(item: dict) -> str:
    version = item.get("version_label") or item.get("version") or item.get("file_version")
    detail = [item.get("display_name"), f"版本 {version}" if version else None,
              item.get("description"), item.get("category_name"), item.get("external_url")]
    return "\n".join(str(piece) for piece in detail if piece) or item["slot_key"]


def snapshot_fields(snapshot: dict | None) -> dict:
    if snapshot is None:
        return {}
    approved = snapshot["approved"]
    content = approved.get("page_content") or {}
    layout = approved.get("layout") or {}
    theme = approved.get("brand_theme") or {}
    fields = {}

    def add(path: tuple, section: str, label: str, value: str, identity=None) -> None:
        fields[path] = (section, label, value, identity)

    ui_copy = publication_ui_labels(approved.get("locale", "en")) | (approved.get("ui_labels") or {})
    for key, label in COPY_LABELS.items():
        add(("ui", key), "页面文案", label, ui_copy[key])
    identity_labels = {item["key"]: item["zh"] for item in IDENTITY}
    for key, value in zip(IDENTITY_KEYS, ui_copy["identity"], strict=True):
        add(("ui", "identity", key), "页面文案", f"{identity_labels[key]} · 摘要标签", value)
    for key, _, chinese, _ in BASIC_GROUPS:
        if key in ui_copy["basic_groups"]:
            add(("ui", "basic_groups", key), "页面文案", f"{chinese} · 分组标题", ui_copy["basic_groups"][key])
    for key, value in ui_copy["field_labels"].items():
        add(("ui", "field_labels", key), "页面文案", f"{FIELD_NAMES_ZH.get(key, key)} · 通用标签", value)

    summary = content.get("summary", {})
    summary_labels = {item["key"]: item["zh"] for item in (*SECTIONS["summary"]["fields"], *SUMMARY_REFERENCES)}
    if content.get("summary_visible", True):
        add(("summary",), "顶部摘要", "栏目", "显示")
        for key, value in summary.items():
            if key not in ("heading", "page_title"):
                add(("summary", key), "顶部摘要", summary_labels.get(key, key), value)
    for item in IDENTITY:
        key = item["key"]
        value = approved.get("identity", {}).get(key)
        if value and (key == "brand_name" or key not in content.get("basic_hidden", [])):
            add(("identity", key), "产品标识", item["zh"], value)

    section_order = {}
    for section in content.get("sections", []):
        key = section["key"]
        title = section["title"]
        section_order[key] = title
        add((key,), (SECTIONS.get(key) or {}).get("zh", title), "栏目标题", title)
        labels = {item["key"]: item["zh"] for item in (SECTIONS.get(key) or {}).get("fields", ())}
        if key in {"basic", "specifications"}:
            labels.update(FIELD_NAMES_ZH)
            labels.update({item["key"]: item["zh"] for item in IDENTITY})
        row_order = {}
        for row in section["rows"]:
            if row.get("group"):
                continue
            label = labels.get(row["key"], row["label"])
            row_order[row["key"]] = label
            field_path = ("field", key, row["key"])
            add(field_path, title, label, text_value(row), table_content(row) if row.get("kind") == "table" else None)
            add(("field_label", key, row["key"]), title, f"{label} · 字段名称", row["label"])
            if row.get("kind") == "table":
                for column in (row.get("structured") or {}).get("columns", []):
                    add(("field_header", key, row["key"], column["id"]), title, f"{label} · 表头", column["label"])
        if row_order:
            add((key, "field_order"), title, "字段顺序", numbered(list(row_order.values())), tuple(row_order))
        for group in section.get("groups", []):
            group_key = group["key"]
            group_name = group["title"]
            add(("group_title", key, group_key), title, f"{group_name} · 分组标题", group_name)
            for column in group["columns"]:
                add(("group_header", key, group_key, column["key"]), title, f"{group_name} · 表头", column["label"])
            group_rows = group["rows"]
            legacy_ids = [row["key"] for row in section["rows"] if row.get("group") == group_key]
            if len(legacy_ids) != len(group_rows):
                legacy_ids = list(range(len(group_rows)))
            row_ids = []
            for index, (fallback_id, row) in enumerate(zip(legacy_ids, group_rows, strict=True), 1):
                row_id = row.get("id") or fallback_id
                row_ids.append(row_id)
                for column in group["columns"]:
                    column_key = column["key"]
                    add(("group_value", key, group_key, row_id, column_key), title,
                        f"{group_name} · 第 {index} 行 · {column['label']}", row["values"].get(column_key, ""))
                if image_slot := row.get("image_slot_key"):
                    add(("group_value", key, group_key, row_id, "image"), title, f"{group_name} · 第 {index} 行 · 图片", image_slot)
            if row_ids:
                names = [next((value for value in row["values"].values() if value), "—") for row in group_rows]
                add((key, group_key, "row_order"), title, f"{group_name} · 行顺序", numbered(names), tuple(row_ids))
    if section_order:
        add(("section_order",), "页面排版", "栏目顺序", numbered(list(section_order.values())), tuple(section_order))
    if not content:
        for row in approved.get("basic_info", []):
            add(("basic", row["key"]), "基本信息", FIELD_NAMES_ZH.get(row["key"], row["key"]), row["value"])

    for key, value in {**(layout.get("colors") or {}), "h1": layout.get("h1") or summary.get("heading"),
                       "title": layout.get("title") or summary.get("page_title"), "variant": layout.get("variant")}.items():
        if value and value != "brand_default":
            add(("layout", key), "页面排版", LAYOUT_LABELS[key], VARIANTS.get(value, value))
    home = layout.get("home_url") or theme.get("official_website_url")
    if home and layout.get("home_visible") is not False:
        add(("layout", "home"), "页面排版", "品牌官网跳转", home)

    attachment_order = {}
    for item in approved.get("attachments", []):
        slot = item["slot_key"]
        version = item.get("file_version_id") or item.get("version_id") or item.get("sha256")
        name = item.get("display_name") or slot
        attachment_order[slot] = name
        add(("attachment", slot), "公开附件", name, attachment_value(item), version)
    if attachment_order:
        add(("attachment_order",), "公开附件", "附件顺序", numbered(list(attachment_order.values())), tuple(attachment_order))
    return fields


def compare_qr_snapshots(current: dict | None, proposed: dict | None) -> list[dict]:
    before, after = snapshot_fields(current), snapshot_fields(proposed)
    changes = []
    for key in dict.fromkeys((*before, *after)):
        old, new = before.get(key), after.get(key)
        section, field = (new or old)[:2]
        if old and new:
            if key[-1] in ORDER_FIELDS:
                common = set(old[3]).intersection(new[3])
                if [item for item in old[3] if item in common] == [item for item in new[3] if item in common]:
                    continue
            elif key[0] == "field" and old[3] is not None and old[3] == new[3]:
                continue
            elif old[2:] == new[2:]:
                continue
        elif key[-1] in ORDER_FIELDS or key[0] == "field_label":
            continue
        old_value = old[2] if old else None
        new_value = new[2] if new else None
        if old and new and key[0] == "attachment" and old_value == new_value and old[3] and new[3]:
            old_value = f"{old_value}\n版本标识 {str(old[3])[:12]}"
            new_value = f"{new_value}\n版本标识 {str(new[3])[:12]}"
        changes.append({"section": section, "field": field, "before": old_value, "after": new_value})
    return changes
