from typing import Annotated
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from pydantic import AfterValidator, Field, ValidationError, field_validator, model_validator

from app.errors import ApiError
from app.modules.catalog.batch_attachments import BatchAttachment, attachment_fields, resolve_refs
from app.modules.catalog.brand_support import validate_display_text
from app.modules.catalog.entry_content import basic_info_view, with_basic_info
from app.modules.catalog.entry_schemas import EntryInput
from app.modules.catalog.model_qr_repository import one_qr
from app.modules.catalog.product_content import SECTIONS
from app.modules.catalog.scan_translation import source_units, unit_options
from app.modules.translation.engine import matching_units, register_translation_source, store_units


QrName = Annotated[str, AfterValidator(validate_display_text), Field(min_length=1, max_length=50)]


class QrSource(EntryInput):
    qr_id: UUID
    version: int = Field(gt=0)
    release_id: UUID | None = None


class QrBasicFields(EntryInput):
    requested_quantity: int | None = Field(default=None, gt=0, le=2_147_483_647, strict=True)
    po_number: str | None = None
    sn_code: str | None = None

    @field_validator("po_number", "sn_code")
    @classmethod
    def normalize_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = validate_display_text(value)
        if len(value) > 128:
            raise ValueError("PO 号和 S/N 码最多为 128 个字符。")
        return value or None


class NamedQr(QrBasicFields):
    qr_name: QrName | None = None
    source: QrSource | None = None


class RenameQr(QrBasicFields):
    qr_name: QrName
    previous_name: QrName
    basic_version: int | None = Field(default=None, gt=0, strict=True)

    @model_validator(mode="after")
    def require_basic_version(self):
        if self.basic_version is None and self.model_fields_set.intersection(QrBasicFields.model_fields):
            raise ValueError("编辑二维码基础信息需要提供当前版本。")
        return self


def usable(document):
    if any(basic_info_view(document).values()) or any(f.get("visible", True) for f in document.get("attachments", [])):
        return True
    content = document.get("product_content", {})
    for section in [*content.get("sections", {}).values(), *content.get("custom_sections", [])]:
        if not section.get("visible", True):
            continue
        fields = section.get("fields", {})
        if isinstance(fields, dict):
            fields = fields.values()
        if any(f.get("visible", True) and f.get("value") for f in [*fields, *section.get("custom", [])]):
            return True
        if any(section.get("groups", {}).values()):
            return True
    return False


async def copy_options(connection, brand_id, model_id):
    rows = await connection.execute("""
        SELECT q.id, q.qr_name, q.published_release_id, q.published_version, p.version, p.source_data
        FROM public.model_qr_codes q JOIN public.model_qr_pages p ON p.qr_id = q.id
        WHERE q.brand_id = %s AND q.model_id = %s AND q.deleted_at IS NULL
        ORDER BY q.created_at, q.id
    """, (brand_id, model_id))
    return [{"qr_id": qr, "qr_name": name, "release_id": release, "published_version": published,
             "draft_version": version if usable(document) else None}
            for qr, name, release, published, version, document in await rows.fetchall()]


def legacy_document(approved):
    content = approved.get("page_content") or {}
    sections = {"summary": {"visible": content.get("summary_visible", True),
                            "fields": {k: {"value": v} for k, v in content.get("summary", {}).items()}}}
    custom = []
    order = []
    for section in content.get("sections", []):
        key = section["key"]
        order.append(key)
        fields = {f["key"]: {"visible": False} for f in SECTIONS.get(key, {}).get("fields", [])}
        extras = []
        for row in section["rows"]:
            name = row["key"]
            if name in fields:
                fields[name] = {"value": row["value"]}
            elif not row.get("group"):
                try:
                    UUID(name)
                except ValueError:
                    continue
                extras.append({"id": name, "label": row["label"], "kind": row.get("kind", "text"),
                               "value": row.get("structured", row["value"])})
        if key not in SECTIONS:
            custom.append({"id": key, "title": section["title"], "fields": extras})
            continue
        groups = {g["key"]: [{k: v for k, v in r.items() if k != "href"} for r in g["rows"]] for g in section["groups"]}
        sections[key] = {"title": section["title"], "fields": fields, "custom": extras, "groups": groups}
    item = {"sections": sections, "custom_sections": custom, "order": order, "basic_hidden": content.get("basic_hidden", [])}
    files = [f for f in approved["attachments"] if f["role"] not in {"logo", "favicon"}]
    return with_basic_info({"product_content": item, "attachments": files},
                           {r["key"]: r["value"] for r in approved["basic_info"]})


async def read_source(connection, brand_id, model_id, selection, max_bytes):
    row = await one_qr(connection, brand_id, model_id, selection.qr_id, locked=True)
    changed = ApiError(409, "QR_COPY_SOURCE_CHANGED", "复用来源已变化，请重新选择二维码及版本。")
    translations = None
    layout, locale, document = row["layout"], row["source_locale"], row["source_data"]
    if selection.release_id:
        if selection.release_id != row["published_release_id"] or selection.version != row["published_version"]:
            raise changed
        jobs = await connection.execute("""
            SELECT payload FROM public.background_jobs WHERE id = %s AND kind = 'model_qr.publish'
                AND state = 'succeeded' AND payload->>'qr_id' = %s AND result->>'status' = 'verified'
        """, (selection.release_id, str(row["id"])))
        result = await jobs.fetchone()
        if not result:
            raise changed
        payload = result[0]
        approved = payload["approved"]
        layout, locale = approved.get("layout") or {}, approved["locale"]
        document = payload.get("copy_document")
        if document is None:
            document = row["source_data"] if row["version"] == selection.version else legacy_document(approved)
        translations = {target: source_units({**approved, **data}) for target, data in (approved.get("translations") or {}).items()}
    elif selection.version != row["version"] or not usable(document):
        raise changed
    try:
        refs = [BatchAttachment(**attachment_fields(f)) for f in document.get("attachments", [])]
    except ValidationError:
        raise ApiError(409, "QR_COPY_FILE_INVALID", "来源附件格式不兼容，请先检查来源页。") from None
    files = await resolve_refs(connection, brand_id, refs, [], max_bytes=max_bytes)
    document = {**document, "attachments": jsonable_encoder(files)}
    return (row["template_revision_id"], document, locale, layout), translations


async def copy_translations(connection, source_id, target_id, page, translations):
    units = source_units(page)
    locale = page["locale"]
    options = unit_options(locale, units)
    if translations is None:
        translations, origins, _, _ = await matching_units(connection, "qr", source_id, locale, units, **options)
    else:
        origins = {target: {key: "automatic" for key in values if target != locale or units.get(key) != values[key]}
                   for target, values in translations.items()}
    registered = False
    for target, values in translations.items():
        for origin in ("automatic", "manual"):
            selected = {k: v for k, v in values.items() if k in units and origins[target].get(k) == origin}
            if not selected:
                continue
            if not registered:
                await register_translation_source(connection, "qr", target_id, locale, units, **options)
                registered = True
            await store_units(connection, "qr", target_id, locale, units, target, selected, origin, **options)
