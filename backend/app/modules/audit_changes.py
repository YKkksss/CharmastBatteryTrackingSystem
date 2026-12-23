import re
from urllib.parse import parse_qsl, urlsplit, urlunsplit
from uuid import UUID

from app.modules.auth.permissions import OPERATION_PERMISSIONS, PAGE_PERMISSIONS
from app.modules.catalog.entry_content import BASIC_FIELDS, basic_info_view
from app.modules.catalog.product_content import SECTIONS
from app.modules.catalog.scan_layout import ScanPageLayout


MISSING = object()
MEMBER_FIELDS = frozenset({"username", "role", "status", "permissions", "pages"})
ENTRY_FIELDS = frozenset({
    "internal_name", "description", "public_name", "official_website_url", "primary_color", "logo_file_id",
    "name", "factory_model", "brand_model", "product_template_id", "model_key", "color_name", "color_key",
    "color_names", "import_batch_code", "import_manufacture_month", "manufacture_month", "batch_code", "usage_class",
    "owner_id", "model_id", "variant_id", "status", "display_name", "category_id", "file_version_id",
    "original_filename", "original_file_name", "version_label", "media_type", "size_bytes", "byte_size", "sha256", "format",
    "confirmation_id", "generation", "review_status",
    "variant_ids", "published_release_id", "published_version",
    "slot_key", "role", "visible", "sort_order", "basic_info", "value", "label", "kind", "version", "locale",
    *BASIC_FIELDS,
})
BUSINESS_METADATA = frozenset({
    "address_retained", "archived_colors", "artifact", "batch_id", "blocker", "canonical_url", "confirmation_id",
    "count", "delivery", "draft_revision_id", "error", "file_version_id", "host", "job_id", "manufacture_month",
    "path", "purpose", "reused_blob", "route_id", "source_model_id", "source_row", "test_only", "variant_count",
    "bulk_run_id", "revision_id", "before_revision_id", "published_revision_id", "publication_id", "snapshot_id",
    "review_id", "rollback_source_id", "target_generation", "template_revision_id",
    "submitted_by", "submitted_name", "decided_by", "decided_name", "review_status",
    "model_id", "model_name", "batch_code", "qr_token", "revision_number",
    "restored_from_revision_id", "restored_from_revision_number",
    "template_id", "template_name", "operation", "activate_on_approval",
    "sample_id", "resource_kind", "http_status", "used_bytes", "capacity_bytes", "threshold_percent",
    "verification_note_changed",
    "before_release_id", "source_release_id", "release_id", "page_version", "failed_job_id", "source_sheet",
    "translation_count", "locale", "locales", "requested_by", "request_id", "draft_version",
    "request_type", "applicant_id", "target_kind", "target_id", "result_resource_id",
})
SECURITY_METADATA = frozenset({"method", "route", "missing_permissions", "missing_pages"})
SCAN_LAYOUT_FIELDS = frozenset({
    *ScanPageLayout.model_fields, *SECTIONS, "section_order", "hidden_sections", "heading", "section_heading",
    "table_header_background", "table_header_text", "table_border", "table_background",
})
LAYOUT_MAPS = frozenset({"field_order", "hidden_fields", "required_fields", "row_order", "hidden_rows"})
CONTENT_FIELDS = frozenset({
    "title", "visible", "fields", "value", "groups", "values", "custom", "id", "label", "kind",
    "items", "columns", "rows", "number", "unit", "slot_key", "image_slot_key", *BASIC_FIELDS,
})
URL_PATTERN = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
PRIVATE_QUERY_PARAMETERS = frozenset({
    "signature", "sig", "token", "access_token", "auth", "authorization", "password", "secret", "secret_id",
    "secret_key", "security-token", "key-pair-id", "ossaccesskeyid", "googleaccessid", "session", "session_id",
})
RUN_FIELDS = frozenset({
    "total", "valid", "invalid", "processed", "created", "filename", "sheet", "file_name", "sheet_name",
    "source_row", "row", "cell",
})
REVISION_OBJECTS = {
    "model_content_update": ("model_default", "model_id"),
    "variant_content_update": ("variant_default", "variant_id"),
    "batch_content_update": ("batch", "batch_id"),
    "product_template_create": ("product_template", "product_template_id"),
    "product_template_update": ("product_template", "product_template_id"),
}


def scrub_audit_text(value: str) -> str:
    def scrub(match):
        try:
            parts = urlsplit(match[0])
            if parts.username is not None or any(
                name.lower() in PRIVATE_QUERY_PARAMETERS or name.lower().startswith(("x-amz-", "x-cos-", "q-sign-"))
                for name, _ in parse_qsl(parts.query, keep_blank_values=True)
            ):
                return urlunsplit((parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path, "", ""))
        except ValueError:
            return "[链接已隐藏]"
        return match[0]

    return URL_PATTERN.sub(scrub, value)


def projected(value, fields, *, include_ids=False):
    if isinstance(value, dict):
        return {
            key: projected(item, fields, include_ids=include_ids) for key, item in value.items()
            if key in fields or include_ids and read_uuid(key)
        }
    if isinstance(value, list):
        return [projected(item, fields, include_ids=include_ids) for item in value]
    if isinstance(value, str):
        return scrub_audit_text(value)
    return value


def display_value(value):
    if value is MISSING:
        return {"present": False, "value": None}
    return {"present": True, "value": value}


def keyed_records(value):
    if not isinstance(value, list):
        return None
    rows = {}
    for index, row in enumerate(value):
        key = (row.get("slot_key") or row.get("id")) if isinstance(row, dict) else None
        if not isinstance(key, str) or key in rows:
            return None
        name = row.get("display_name") or row.get("label") or row.get("title")
        rows[key] = (name or str(index + 1), {
            **{field: item for field, item in row.items() if field not in {"id", "slot_key"}},
            "sort_order": row.get("sort_order", index),
        })
    return rows


def changes_between(before, after, path=()):
    if type(before) is type(after) and before == after:
        return
    if isinstance(before, dict) or isinstance(after, dict):
        if before is MISSING or after is MISSING or isinstance(before, dict) and isinstance(after, dict):
            old = before if isinstance(before, dict) else {}
            new = after if isinstance(after, dict) else {}
            for key in dict.fromkeys((*new, *old)):
                if key != "id":
                    yield from changes_between(old.get(key, MISSING), new.get(key, MISSING), (*path, key))
            return
    old_rows = keyed_records([] if before is MISSING else before)
    new_rows = keyed_records([] if after is MISSING else after)
    if old_rows is not None and new_rows is not None and (old_rows or new_rows):
        for key in dict.fromkeys((*new_rows, *old_rows)):
            old = old_rows.get(key)
            new = new_rows.get(key)
            name = (new or old)[0]
            yield from changes_between(old[1] if old else MISSING, new[1] if new else MISSING, (*path, name))
        return
    yield {"path": path, "before": display_value(before), "after": display_value(after)}


def read_uuid(value):
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        return None


def permission_labels(codes):
    return [OPERATION_PERMISSIONS[code][1] for code in codes if isinstance(code, str) and code in OPERATION_PERMISSIONS]


def page_labels(codes):
    return [PAGE_PERMISSIONS[code] for code in codes if isinstance(code, str) and code in PAGE_PERMISSIONS]


def content_snapshot(row):
    source = row["source_data"]
    content = source.get("product_content", {})
    sections = {}
    for key, settings in content.get("sections", {}).items():
        schema = SECTIONS.get(key)
        if schema is None or not isinstance(settings, dict):
            continue
        schema_fields = {item["key"] for item in schema["fields"]}
        row_fields = {item["key"] for group in schema["groups"] for item in group["fields"]}
        groups = {group["key"] for group in schema["groups"]}
        sections[key] = projected(settings, CONTENT_FIELDS | schema_fields | row_fields | groups, include_ids=True)
    return {
        "locale": row["source_locale"],
        "basic_info": projected(basic_info_view(source), CONTENT_FIELDS),
        "sections": sections,
        "custom_sections": projected(content.get("custom_sections", []), CONTENT_FIELDS, include_ids=True),
        "basic_measurements": projected(content.get("basic_measurements", {}), CONTENT_FIELDS),
        "order": content.get("order", []),
        "basic_hidden": content.get("basic_hidden", []),
        "removed_sections": content.get("removed_sections", []),
        "attachments": projected(source.get("attachments", []), ENTRY_FIELDS),
    }


def layout_snapshot(layout):
    result = projected(layout, SCAN_LAYOUT_FIELDS)
    for key in LAYOUT_MAPS & layout.keys():
        result[key] = {name: items for name, items in layout[key].items()}
    if defaults := layout.get("content_defaults"):
        result["content_defaults"] = projected(defaults, CONTENT_FIELDS | SECTIONS.keys())
    return result


def qr_content_audit(before, after):
    def snapshot(row):
        source = row["source_data"]
        return {
            **content_snapshot(row), "layout": layout_snapshot(row["layout"]),
            "title_overrides": projected(source.get("scan_title_overrides", {}), SCAN_LAYOUT_FIELDS),
        }

    old, new = snapshot(before), snapshot(after)
    keys = [key for key in old if old[key] != new[key]]
    return {"before": {key: old[key] for key in keys}, "after": {key: new[key] for key in keys}}


def translation_audit(locale, before, after):
    old = {key: {name: scrub_audit_text(value) for name, value in values.items()} for key, values in before.items()}
    new = {key: {name: scrub_audit_text(value) for name, value in values.items()} for key, values in after.items()}
    fields = [key for key in new if new[key] != old.get(key)]
    return {"locale": locale, "before": {key: old[key] for key in fields if key in old},
            "after": {key: new[key] for key in fields}}


def translation_changes(data):
    locale = data.get("locale")
    if not isinstance(locale, str):
        return
    states = (data.get("before", {}), data.get("after", {}))
    snapshots = ({key: projected(value, {"text", "origin"}) for key, value in state.items()} for state in states)
    yield from changes_between(*snapshots, ("translations", locale))


async def revision_changes(cursor, event):
    action = event["action"]
    if action not in REVISION_OBJECTS:
        return None
    data = event["changes"]
    old_id = read_uuid(data.get("before_revision_id"))
    new_id = read_uuid(data.get("revision_id"))
    object_id = read_uuid(event["object_id"])
    created = action == "product_template_create"
    if new_id is None or object_id is None or (old_id is None and not created):
        return None
    subject_kind, object_column = REVISION_OBJECTS[action]
    await cursor.execute(f"""
        SELECT r.id, r.source_data, r.source_locale
        FROM public.content_revisions r
        JOIN public.content_subjects s ON (s.brand_id, s.id) = (r.brand_id, r.subject_id)
        WHERE r.brand_id = %s AND s.subject_kind = %s AND s.{object_column} = %s AND r.id = ANY(%s)
    """, (event["brand_id"], subject_kind, object_id, [item for item in (old_id, new_id) if item]))
    revisions = {row["id"]: content_snapshot(row) for row in await cursor.fetchall()}
    if new_id not in revisions or (not created and old_id not in revisions):
        return None
    return revisions.get(old_id, {}), revisions[new_id]


async def audit_detail(cursor, event, *, security):
    data = event["changes"]
    action = event["action"]
    fields = MEMBER_FIELDS if security else ENTRY_FIELDS
    if action in {"brand_scan_template_create", "brand_scan_template_update", "brand_scan_template_restore"}:
        fields = SCAN_LAYOUT_FIELDS
    elif action in {"model_qr_create", "model_qr_rename"}:
        fields = frozenset({"qr_name", "requested_quantity", "po_number", "sn_code"})
        if action == "model_qr_create":
            data = {**data, "after": {key: data[key] for key in fields if data.get(key) is not None}}
        else:
            data = {**data, **{
                key: {"qr_name": data[key]} for key in ("before", "after") if isinstance(data.get(key), str)
            }}
    elif action == "brand_seo_settings_update":
        fields = frozenset({"verification_status", "verification_host"})
    root = ("attachments",) if action == "batch_attachment_update" else ()
    if action == "model_template_bind":
        data = {**data, **{
            key: {"product_template_id": data[key]}
            for key in ("before", "after") if key in data and not isinstance(data[key], dict)
        }}
    if action == "batch_delete_test" and "status" in data and "previous_status" in data:
        data = {**data, "before": {"status": data["previous_status"]}, "after": {"status": data["status"]}}
    stored_before = data.get("before", MISSING)
    stored_after = data.get("after", MISSING)
    if action == "model_qr_content_update":
        content_fields = {"locale", "basic_info", "sections", "custom_sections", "basic_measurements", "order",
                          "basic_hidden", "removed_sections", "attachments", "layout", "title_overrides"}
        before, after = ({key: item for key, item in state.items() if key in content_fields}
                         if isinstance(state, dict) else state for state in (stored_before, stored_after))
    elif action in {"model_qr_translation_edit", "brand_scan_template_translation_edit"}:
        before, after = MISSING, MISSING
    elif action in {"brand_scan_template_create", "brand_scan_template_update", "brand_scan_template_restore"}:
        before, after = (layout_snapshot(state) if isinstance(state, dict) else state for state in (stored_before, stored_after))
    else:
        before, after = projected(stored_before, fields), projected(stored_after, fields)
    if security:
        for state in (before, after):
            if isinstance(state, dict):
                if isinstance(state.get("permissions"), list):
                    state["permissions"] = permission_labels(state["permissions"])
                if isinstance(state.get("pages"), list):
                    state["pages"] = page_labels(state["pages"])
    changes = list(changes_between(before, after, root))
    if not security and (revision_pair := await revision_changes(cursor, event)):
        changes.extend(changes_between(*revision_pair))
    if action == "model_qr_content_update":
        for name, allowed in (("layout", SCAN_LAYOUT_FIELDS), ("attachments", ENTRY_FIELDS)):
            values = data.get(name, {})
            changes.extend(changes_between(projected(values.get("before", MISSING), allowed),
                           projected(values.get("after", MISSING), allowed), (name,)))
        for values in data.get("translations", []):
            changes.extend(translation_changes(values))
    if action in {"model_qr_translation_edit", "brand_scan_template_translation_edit"}:
        changes.extend(translation_changes(data))
    metadata = projected(data, SECURITY_METADATA if security else BUSINESS_METADATA)
    if security and action == "transfer_super_admin":
        metadata = projected(data, {"previous_owner"})
        if isinstance(after, dict) and after.get("username"):
            metadata["new_owner"] = after["username"]
        if data.get("method") in ("password", "email"):
            metadata["verification_method"] = data["method"]
    if security and isinstance(metadata.get("missing_permissions"), list):
        metadata["missing_permissions"] = permission_labels(metadata["missing_permissions"])
    if security and isinstance(metadata.get("missing_pages"), list):
        metadata["missing_pages"] = page_labels(metadata["missing_pages"])
    if not security:
        for key in ("summary", "import_source"):
            if key in data:
                metadata[key] = projected(data[key], RUN_FIELDS)
    return {
        "reason": None if security else event["reason"],
        "field_changes": changes,
        "metadata": metadata,
    }
