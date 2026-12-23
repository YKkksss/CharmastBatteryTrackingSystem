from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from itertools import groupby
from typing import Annotated
from uuid import UUID

from psycopg.rows import dict_row
from pydantic import AfterValidator, Field, StringConstraints, TypeAdapter, ValidationError

from app.config import PUBLICATION_LOCALES
from app.errors import ApiError
from app.modules.audit_changes import qr_content_audit
from app.modules.auth.permissions import check_permissions, is_admin, lock_permissions
from app.modules.catalog.batch_attachments import resolve_refs
from app.modules.catalog.batch_review_lock import ensure_batch_review_editable
from app.modules.catalog.brand_support import validate_display_text, write_brand_audit
from app.modules.catalog.bulk_exchange_export import revision_attachments
from app.modules.catalog.bulk_exchange_writes import insert_exchange_models
from app.modules.catalog.bulk_exchange_translations import (
    ExchangeScanTranslations, check_qr_translations, import_qr_translations, qr_translation_records,
    translation_revision_digest,
)
from app.modules.catalog.bulk_repository import stale_validation
from app.modules.catalog.bulk_validation import calculate_digest
from app.modules.catalog.content_routes import BatchContentEdit, ModelContentEdit
from app.modules.catalog.entry_content import entry_draft
from app.modules.catalog.entry_repository import BATCH, MODEL, VARIANT, fetch_entry, insert_entry, replace_batch_colors, update_catalog_entry
from app.modules.catalog.entry_schemas import BatchCreate, BatchPatch, EntryKey, ModelCreate, ModelPatch, VariantCreate, VariantPatch
from app.modules.catalog.identity import production_host
from app.modules.catalog.model_import_parser import key_text
from app.modules.catalog.model_qr_repository import (
    check_withdrawal_idle, create_qr, missing_template_files, one_qr, persist_page_update, prepare_page_update, read_qr_domain,
)
from app.modules.catalog.model_qr_routes import ModelQrContentEdit, check_not_pending, qr_translation_page, sync_qr_translation_source
from app.modules.catalog.product_content import apply_form, content_image_slots
from app.modules.catalog.product_templates import ContentEdit, append_content
from app.modules.catalog.scan_layout import BrandScanLayout, ScanTitleLayout


TABLES = ("models", "variants", "batches", "qr_pages")
KINDS = {"models": "model", "variants": "variant", "batches": "batch", "qr_pages": "qr_page"}
ENTRIES = {"models": MODEL, "variants": VARIANT, "batches": BATCH}
CONTENT_SCHEMAS = {"models": ModelContentEdit, "variants": ContentEdit, "batches": BatchContentEdit, "qr_pages": ModelQrContentEdit}
KEY = TypeAdapter(EntryKey)
COLORS = TypeAdapter(Annotated[list[EntryKey], Field(max_length=100)])
VERSION = TypeAdapter(Annotated[int, Field(ge=1, le=2**63 - 1)])
IDENTIFIER = TypeAdapter(UUID)
PENDING_ID = UUID(int=0)


def preserve_translation(value: str) -> str:
    validate_display_text(value, "\n\r\t")
    return value


TranslationKey = Annotated[str, StringConstraints(min_length=1, max_length=256), AfterValidator(validate_display_text)]
TranslationText = Annotated[str, StringConstraints(max_length=16_000), AfterValidator(preserve_translation)]
TRANSLATIONS = TypeAdapter(Annotated[dict[str, dict[TranslationKey, TranslationText]], Field(max_length=25)])
Progress = Callable[[int, int], Awaitable[None]]


@dataclass
class ExchangeRow:
    sheet: str
    raw: dict
    brand_id: UUID | None = None
    target: dict | None = None
    parent: dict | None = None
    parent_key: tuple | None = None
    key: tuple | None = None
    colors: list[tuple] = field(default_factory=list)
    primary_color: bool = False
    generate_qr: bool = False
    body: ModelCreate | VariantCreate | BatchCreate | None = None
    content: ContentEdit | None = None
    translations: dict | None = None
    scan_translations: ExchangeScanTranslations | None = None
    translation_revision: str | None = None
    inherited_layout: dict | None = None
    issues: list[dict] = field(default_factory=list)
    permissions: set[str] = field(default_factory=set)
    references: list[dict] = field(default_factory=list)

    def problem(self, name: str, code: str, message: str) -> None:
        self.issues.append({"field": name, "code": code, "message": message})

    def result(self, resource_id: UUID | None = None) -> dict:
        status = "invalid" if self.issues else "valid"
        if self.issues and all(issue["code"].startswith("DUPLICATE") for issue in self.issues):
            status = "duplicate"
        return {
            "sheet_name": self.sheet, "source_row": self.raw["source_row"], "record_kind": KINDS[self.sheet],
            "outcome": "applied" if resource_id else status, "issues": self.issues,
            "resource_id": str(resource_id) if resource_id else None,
        }

    def evidence(self) -> dict:
        def pin(record):
            return [str(record["id"]), record["version"], str(record.get("draft_revision_id"))]
        return {
            **self.result(), "raw": self.raw, "brand": str(self.brand_id),
            "records": [pin(record) for record in [self.target, self.parent, *self.references] if record],
            **({"translation_revision": self.translation_revision} if self.translation_revision is not None else {}),
        }


@dataclass
class ExchangePlan:
    records: list[ExchangeRow]
    validation_digest: str

    @property
    def rows(self) -> list[dict]:
        return [item.result() for item in self.records]


async def records(connection, query: str, values=()) -> list[dict]:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(query, values)
        return await cursor.fetchall()


def validation_issues(row: ExchangeRow, error: ValidationError, prefix: str = "") -> None:
    for issue in error.errors(include_input=False, include_url=False, include_context=False):
        location = ".".join(str(part) for part in issue["loc"])
        row.problem(".".join(part for part in (prefix, location) if part) or "row",
                    "INVALID_FIELD", issue["msg"].removeprefix("Value error, "))


def parse_generate(value) -> bool:
    match str(value).strip().casefold():
        case "true" | "1" | "yes" | "是":
            return True
        case "" | "false" | "0" | "no" | "否" | "none":
            return False
        case _:
            raise ValueError("请选择是或否。")


async def catalog_state(connection, brand_ids: list[UUID], rows: list[ExchangeRow], *, locked: bool) -> dict:
    if not brand_ids:
        return {key: [] for key in TABLES} | {"owners": []}
    locked_query = " FOR NO KEY UPDATE OF e" if locked else ""
    selected_ids = defaultdict(list)
    model_keys = set()
    model_names = set()
    raw_ids = {}
    for row in rows:
        if row.issues:
            continue
        if isinstance(row.raw.get("model_key"), str) and row.raw["model_key"]:
            model_keys.add((row.brand_id, row.raw["model_key"]))
        elif row.sheet == "models" and isinstance(row.raw.get("brand_model"), str) and row.raw["brand_model"]:
            model_names.add((row.brand_id, key_text(row.raw["brand_model"])))
        if row.raw.get("id"):
            try:
                item_id = IDENTIFIER.validate_python(row.raw["id"])
            except ValidationError:
                continue
            selected_ids[row.sheet].append(item_id)
            raw_ids[(row.sheet, row.raw["source_row"])] = item_id
    model_query = """
        SELECT e.id, e.brand_id, e.model_key, e.brand_model, e.factory_model,
               e.status, e.deleted_at, e.lock_version AS version, s.draft_revision_id
        FROM public.product_models e
        LEFT JOIN public.content_subjects s ON s.brand_id = e.brand_id AND s.model_id = e.id
    """
    model_ids = set(selected_ids["models"])
    if model_names:
        candidates = await records(connection, """
            SELECT id, brand_id, brand_model FROM public.product_models
            WHERE deleted_at IS NULL AND brand_id = ANY(%s::uuid[])
        """, (list({brand for brand, _ in model_names}),))
        model_ids.update(item["id"] for item in candidates
                         if (item["brand_id"], key_text(item["brand_model"])) in model_names)
    keys = list(model_keys)
    models = await records(connection, model_query + """
        WHERE e.id = ANY(%s::uuid[]) OR (
            e.deleted_at IS NULL AND (e.brand_id, e.model_key) IN (
                SELECT brand_id, model_key FROM unnest(%s::uuid[], %s::text[]) AS refs(brand_id, model_key)
            )
        )
        ORDER BY e.id
    """ + locked_query, (list(model_ids), [brand for brand, _ in keys], [key for _, key in keys]))
    model_by_key = {(item["brand_id"], item["model_key"]): item["id"] for item in models if not item["deleted_at"]}
    child_model_ids = {
        model_by_key.get((row.brand_id, row.raw["model_key"]))
        for row in rows if row.sheet == "batches" and isinstance(row.raw.get("model_key"), str)
    } - {None}
    batches = await records(connection, """
        SELECT e.id, e.brand_id, e.model_id, e.variant_id, e.batch_code,
               to_char(e.manufacture_month, 'YYYY-MM') AS manufacture_month,
               e.status, e.lock_version AS version, s.draft_revision_id,
               EXISTS (SELECT 1 FROM public.batch_reviews r WHERE r.brand_id = e.brand_id
                       AND r.batch_id = e.id AND r.status = 'pending') AS pending_review,
               EXISTS (SELECT 1 FROM public.batch_routes r WHERE r.brand_id = e.brand_id
                       AND r.batch_id = e.id AND (r.ever_served OR r.issued_at IS NOT NULL
                            OR r.preprinted_at IS NOT NULL)) AS issued,
               e.usage_class, e.owner_id, color.color_key
        FROM public.production_batches e
        LEFT JOIN public.content_subjects s ON s.brand_id = e.brand_id AND s.batch_id = e.id
        LEFT JOIN public.model_variants color ON color.id = e.variant_id
        WHERE e.model_id = ANY(%s::uuid[]) OR e.id = ANY(%s::uuid[]) ORDER BY e.id
    """, (list(child_model_ids), selected_ids["batches"])) if any(row.sheet == "batches" for row in rows) else []
    batch_colors = {item["id"]: item["color_key"] for item in batches}
    color_keys = set()
    for row in rows:
        if row.issues or row.sheet not in {"variants", "batches"} or not isinstance(row.raw.get("model_key"), str):
            continue
        model_id = model_by_key.get((row.brand_id, row.raw.get("model_key")))
        if model_id is None:
            continue
        color = row.raw.get("color_key", batch_colors.get(raw_ids.get((row.sheet, row.raw["source_row"]))))
        if isinstance(color, str) and color:
            color_keys.add((model_id, color))
        colors = row.raw.get("color_keys")
        if isinstance(colors, list):
            color_keys.update((model_id, color) for color in colors if isinstance(color, str))
    colors = list(color_keys)
    variants = await records(connection, """
        SELECT e.id, e.brand_id, e.model_id, e.color_key, e.color_name,
               e.status, e.lock_version AS version, s.draft_revision_id
        FROM public.model_variants e
        LEFT JOIN public.content_subjects s ON s.brand_id = e.brand_id AND s.variant_id = e.id
        WHERE e.id = ANY(%s::uuid[]) OR (e.model_id, e.color_key) IN (
            SELECT model_id, color_key FROM unnest(%s::uuid[], %s::text[]) AS refs(model_id, color_key)
        )
        ORDER BY e.id
    """ + locked_query, (selected_ids["variants"], [model for model, _ in colors], [key for _, key in colors]))
    qrs = await records(connection, """
        SELECT e.id, e.brand_id, e.model_id, e.deleted_at, p.version,
               EXISTS (SELECT 1 FROM public.model_qr_reviews r WHERE r.qr_id = e.id AND r.status = 'pending')
                   OR EXISTS (SELECT 1 FROM public.model_qr_withdrawal_reviews r
                              WHERE r.qr_id = e.id AND r.status = 'pending')
                   OR COALESCE(j.kind = 'model_qr.withdraw' AND j.state IN ('queued', 'running'), false) AS pending_review
        FROM public.model_qr_codes e JOIN public.model_qr_pages p ON p.qr_id = e.id
        LEFT JOIN public.background_jobs j ON j.id = e.job_id
        WHERE e.id = ANY(%s::uuid[]) ORDER BY e.id
    """ + locked_query, (selected_ids["qr_pages"],)) if selected_ids["qr_pages"] else []
    owners = await records(connection, "SELECT id FROM public.app_users WHERE status = 'active'") if any(
        row.sheet == "batches" and row.raw.get("owner_id") for row in rows
    ) else []
    return {"models": models, "variants": variants, "batches": batches, "qr_pages": qrs, "owners": owners}


def validate_target(row: ExchangeRow, mode: str, target: dict | None) -> None:
    row.target = target
    if target and (target.get("deleted_at") or target.get("status") in {"archived", "deleted_test"}):
        row.problem("id", "RECORD_READ_ONLY", "已归档、删除或撤下的记录不可重新导入。")
    elif mode == "create_drafts" and target:
        row.problem("id", "DUPLICATE_EXISTING", "目标记录已存在，可在修改草稿模式下更新。")
    elif mode == "update_drafts" and not target:
        row.problem("id", "RECORD_NOT_FOUND", "没有找到可更新的记录。")
    elif target and target.get("pending_review"):
        row.problem("id", "REVIEW_PENDING", "记录正在审核或撤下，当前资料已锁定。")
    if target and (value := row.raw.get("version")) not in (None, ""):
        try:
            if VERSION.validate_python(value) != target["version"]:
                row.problem("version", "VERSION_CONFLICT", "导出后记录已变化，请重新导出后核对修改。")
        except ValidationError as error:
            validation_issues(row, error, "version")


def parse_content(row: ExchangeRow) -> None:
    content = row.raw.get("content")
    if content is not None and content != "":
        try:
            if isinstance(content, dict):
                content = dict(content)
                if "translations" in content:
                    row.translations = TRANSLATIONS.validate_python(content.pop("translations"))
                    if row.translations.keys() - PUBLICATION_LOCALES:
                        row.problem("content.translations", "INVALID_LANGUAGE", "译文包含不支持的语言代码。")
                    if sum(len(unit) + len(text) for entries in row.translations.values()
                           for unit, text in entries.items()) > 250_000:
                        row.problem("content.translations", "INVALID_CONTENT", "译文超过单页容量上限。")
                if row.sheet == "qr_pages" and "scan_translations" in content:
                    try:
                        row.scan_translations = ExchangeScanTranslations.model_validate(content.pop("scan_translations"))
                    except ValidationError as error:
                        validation_issues(row, error, "content.scan_translations")
                if row.sheet in {"batches", "qr_pages"} and "inherited_layout" in content:
                    layout_type = BrandScanLayout if row.sheet == "batches" else ScanTitleLayout
                    row.inherited_layout = layout_type.model_validate(content.pop("inherited_layout")).model_dump(exclude_none=True)
            row.content = CONTENT_SCHEMAS[row.sheet].model_validate(content)
        except ValidationError as error:
            validation_issues(row, error, "content")
            return
        if row.sheet == "models" and (row.content.model_identity or not row.content.save_content):
            row.problem("content", "INVALID_CONTENT", "请在型号表内填写身份字段。")
        if row.sheet == "batches" and row.content.inherit_current_layout:
            row.problem("content.layout", "INVALID_CONTENT", "请在资料中直接保存排版设置。")
        if row.sheet == "qr_pages":
            document = apply_form({}, row.content)
            image_refs = {str(item.slot_key) for item in row.content.attachments if item.role in {"product_image", "symbol"}}
            if content_image_slots(document) - image_refs:
                row.problem("content.attachments", "MISSING_IMAGE_REFERENCE", "扫码页使用的图片缺少对应文件版本。")


def catalog_key(row: ExchangeRow, key_name: str) -> str | None:
    value = row.raw.get(key_name)
    return KEY.validate_python(value) if value not in (None, "") else None


def record_permissions(row: ExchangeRow, mode: str) -> None:
    row.permissions.add("batch.import" if row.sheet == "batches" else "model.import")
    operation = "edit" if mode == "update_drafts" else "create"
    kind = KINDS[row.sheet]
    row.permissions.add(f"model.qr.{operation}" if kind == "qr_page" else f"{kind}.{operation}")
    if row.generate_qr:
        row.permissions.add("model.qr.create")
    if row.raw.get("content") not in (None, ""):
        row.permissions.add({
            "models": "model.content.edit", "variants": "variant.edit",
            "batches": "batch.content.edit", "qr_pages": "model.qr.edit",
        }[row.sheet])


def validate_row(row, mode, raw_id, lookup, model_keys, model_names, planned_models,
                 variants, planned_colors, batches, owners) -> None:
    source = row.raw
    brand_id = row.brand_id
    model_key = catalog_key(row, "model_key")
    model_ref = (brand_id, model_key)
    if row.sheet == "models":
        row.body = ModelCreate(brand_model=source.get("brand_model"), factory_model=source.get("factory_model") or "",
                               model_key=model_key)
        names = model_names[(brand_id, key_text(row.body.brand_model))] if not model_key else []
        if len(names) > 1:
            row.problem("brand_model", "AMBIGUOUS_MODEL", "同一品牌有多个同名型号，请填写型号标识。")
            return
        target = lookup or model_keys.get(model_ref) or (names[0] if names else None)
        if target and ((model_key and target["model_key"] != model_key)
                       or (raw_id and not lookup and mode == "update_drafts")):
            row.problem("id", "RECORD_SCOPE_MISMATCH", "型号 ID 与当前型号标识不匹配。")
        row.key = (brand_id, target["model_key"] if target else model_key or key_text(row.body.brand_model))
        try:
            row.generate_qr = parse_generate(source.get("generate_qr"))
        except ValueError as error:
            row.problem("generate_qr", "INVALID_FIELD", str(error))
        validate_target(row, mode, target)
        if not row.issues:
            planned_models[row.key] = row
    else:
        if model_key is None:
            row.problem("model_key", "MODEL_REQUIRED", "请填写所属型号的标识。")
            return
        row.parent_key = model_ref
        row.parent = model_keys.get(model_ref)
        if row.parent and row.parent["status"] != "active":
            row.problem("model_key", "MODEL_READ_ONLY", "该型号已归档。")
        elif row.parent is None and model_ref not in planned_models:
            row.problem("model_key", "MODEL_NOT_FOUND", "没有找到该品牌下的型号标识。")
        if row.issues:
            return
        model_id = row.parent["id"] if row.parent else PENDING_ID
        if lookup and lookup["model_id"] != model_id:
            row.problem("id", "RECORD_SCOPE_MISMATCH", "记录不属于所选型号。")
            return
        if row.sheet == "variants":
            color = catalog_key(row, "color_key")
            if not color:
                row.problem("color_key", "COLOR_REQUIRED", "请填写颜色标识。")
                return
            row.body = VariantCreate(color_name=source.get("color_name"), color_key=color)
            row.key = (*model_ref, color)
            target = lookup or variants.get((model_id, color))
            if target and (target["color_key"] != color or (raw_id and not lookup and mode == "update_drafts")):
                row.problem("id", "RECORD_SCOPE_MISMATCH", "颜色 ID 与颜色标识不匹配。")
            validate_target(row, mode, target)
            if not row.issues:
                planned_colors[row.key] = row
        elif row.sheet == "batches":
            validate_batch(row, mode, lookup, model_id, raw_id, variants, planned_colors, batches, owners)
        else:
            row.key = raw_id if raw_id else (*model_ref, source["source_row"])
            validate_target(row, mode, lookup)
            if not source.get("content"):
                row.problem("content", "CONTENT_REQUIRED", "请提供二维码扫码页资料。")
    record_permissions(row, mode)


def validate_batch(row, mode, lookup, model_id, raw_id, variants, planned_colors, batches, owners) -> None:
    data = row.raw
    current_primary = lookup.get("color_key") if lookup else None
    primary = catalog_key(row, "color_key") if "color_key" in data else current_primary
    choices = COLORS.validate_python(data["color_keys"]) if data.get("color_keys") not in (None, "") else []
    requested = list(dict.fromkeys(([primary] if primary else []) + choices))
    if len(requested) > 100:
        row.problem("color_keys", "INVALID_FIELD", "每条批次最多关联 100 种颜色。")
    row.primary_color = bool(primary)
    for color in requested:
        color_key = (*row.parent_key, color)
        existing = variants.get((model_id, color))
        if existing and existing["status"] == "active":
            row.references.append(existing)
        elif color_key not in planned_colors:
            row.problem("color_keys", "COLOR_NOT_FOUND", f"型号下没有启用的颜色 {color}。")
        row.colors.append(color_key)
    existing_primary = variants.get((model_id, primary))
    legacy = lookup if mode == "update_drafts" and lookup else {}
    row.body = BatchCreate(
        model_id=model_id, variant_id=existing_primary["id"] if existing_primary else None,
        batch_code=data.get("batch_code", legacy.get("batch_code")) or None,
        manufacture_month=data.get("manufacture_month", legacy.get("manufacture_month")) or None,
        usage_class=data.get("usage_class") or legacy.get("usage_class") or "production",
        owner_id=data.get("owner_id", legacy.get("owner_id")) or None,
    )
    if row.body.owner_id and data.get("owner_id") and row.body.owner_id not in owners:
        row.problem("owner_id", "OWNER_NOT_ACTIVE", "请选择有效的负责人。")
    collisions = batches.get((model_id, row.body.batch_code), [])
    matches = [item for item in collisions
               if not primary or not item["variant_id"] or
               (item["variant_id"] == row.body.variant_id and row.body.manufacture_month is not None
                and row.body.manufacture_month == item["manufacture_month"])]
    target = lookup
    if mode == "update_drafts" and not raw_id:
        if len(matches) == 1:
            target = matches[0]
        elif len(matches) > 1:
            row.problem("batch_code", "AMBIGUOUS_BATCH", "同一型号存在多个对应批次，请填写批次 ID。")
    elif mode == "create_drafts" and matches:
        target = target or matches[0]
    if target:
        row.key = target["id"]
    else:
        row.key = (*row.parent_key, row.body.batch_code, primary, row.body.manufacture_month) if row.body.batch_code else (
            *row.parent_key, row.raw["source_row"],
        )
    validate_target(row, mode, target)
    if mode == "update_drafts" and target:
        if target["variant_id"] != row.body.variant_id:
            row.problem("color_key", "PRIMARY_COLOR_IMMUTABLE", "已有批次的主颜色身份已固定，请在关联颜色列维护颜色。")
        if any(item["id"] != target["id"] for item in matches):
            row.problem("batch_code", "DUPLICATE_EXISTING", "相同批号已被另一条现有批次占用。")


def prevent_batch_conflicts(rows: list[ExchangeRow]) -> None:
    groups = defaultdict(list)
    for row in rows:
        if row.sheet == "batches" and row.body and row.body.batch_code and not row.issues:
            groups[(*row.parent_key, row.body.batch_code)].append(row)
    for group in groups.values():
        primary_scopes = defaultdict(list)
        for row in group:
            if row.primary_color and row.body.manufacture_month:
                primary_scopes[(row.colors[0], row.body.manufacture_month)].append(row)
        duplicates = group if len(group) > 1 and any(not row.primary_color for row in group) else [
            row for matching in primary_scopes.values() if len(matching) > 1 for row in matching
        ]
        for row in duplicates:
            row.problem("batch_code", "DUPLICATE_IN_FILE", "同一型号内的批号与文件中的另一条批次冲突。")


async def exchanged_qr_draft(connection, row: ExchangeRow, record: dict, max_bytes: int | None, *, defaults=()) -> dict:
    body = row.content
    if defaults:
        inherited = missing_template_files(defaults, [item.model_dump() for item in body.attachments])
        if len(body.attachments) + len(inherited) > 100:
            raise ApiError(422, "ATTACHMENT_LIMIT", "合并品牌模板后附件超过 100 个，请减少附件。")
        body = body.model_copy(update={"attachments": [*body.attachments, *inherited]})
    document, layout = await prepare_page_update(
        connection, row.brand_id, record, body, max_bytes=max_bytes,
        layout=None if body.layout is None else body.layout.model_dump(exclude_none=True),
        title_overrides=None if body.title_overrides is None else body.title_overrides.model_dump(exclude_none=True),
        title_defaults=row.inherited_layout, translations=row.translations,
    )
    return {**record, "source_data": document, "source_locale": body.locale, "layout": layout}


async def validate_qr_translations(connection, rows: list[ExchangeRow], max_bytes: int | None) -> None:
    selected = [row for row in rows if not row.issues and row.target and row.scan_translations is not None]
    units = await qr_translation_records(connection, [row.target["id"] for row in selected])
    for row in selected:
        qr_id = row.target["id"]
        archive = row.scan_translations
        row.translation_revision = translation_revision_digest(units.get(qr_id, []))
        if archive.source_qr_id == qr_id and archive.revision_digest != row.translation_revision:
            row.problem("content.scan_translations", "SCAN_TRANSLATION_CONFLICT", "导出后扫码页译文已有更新，请重新导出后核对修改。")
            continue
        if archive.units:
            model_id = row.parent["id"]
            try:
                record = await one_qr(connection, row.brand_id, model_id, qr_id)
                draft = await exchanged_qr_draft(connection, row, record, max_bytes)
                model = await fetch_entry(connection, MODEL, row.brand_id, model_id)
                check_qr_translations(archive, await qr_translation_page(connection, row.brand_id, model, draft))
            except ApiError as error:
                row.problem("content.scan_translations", error.code, error.message)


async def validate_exchange(
    connection, session, tables: dict[str, list[dict]], *, mode: str, brand_id: UUID | None = None,
    progress: Progress | None = None, locked: bool = False, max_bytes: int | None = None,
) -> ExchangePlan:
    brands = await records(connection, """
        SELECT id, code, internal_name, status, lock_version AS version FROM public.brand_workspaces
        WHERE deleted_at IS NULL ORDER BY id
    """)
    brands_by_id = {brand["id"]: brand for brand in brands}
    brands_by_name = defaultdict(set)
    for brand in brands:
        for value in {brand["code"], brand["internal_name"]}:
            brands_by_name[key_text(value)].add(brand["id"])

    rows = []
    for sheet in TABLES:
        for source in tables.get(sheet, []):
            row = ExchangeRow(sheet, source, issues=list(source.get("source_issues", [])))
            rows.append(row)
            if row.issues:
                continue
            if source.get("status") in {"archived", "deleted_test", "withdrawn"}:
                row.problem("status", "RECORD_READ_ONLY", "此归档记录仅供留档查看，不能写入草稿。")
                continue
            value = source.get("brand")
            matches = brands_by_name[key_text(value)] if value else ({brand_id} if brand_id else set())
            if len(matches) != 1:
                row.problem("brand", "INVALID_BRAND", "请填写唯一的品牌代码或名称。")
                continue
            row.brand_id = next(iter(matches))
            brand = brands_by_id.get(row.brand_id)
            if brand is None or brand["status"] != "active" or (brand_id and brand_id != row.brand_id):
                row.problem("brand", "BRAND_OUT_OF_SCOPE", "请选择导入范围内的启用品牌。")
            else:
                row.references.append(brand)
    selected_brands = sorted({row.brand_id for row in rows if not row.issues})
    if locked:
        current_brands = await records(connection, """
            SELECT id, code, internal_name, status, lock_version AS version FROM public.brand_workspaces
            WHERE deleted_at IS NULL AND id = ANY(%s::uuid[]) ORDER BY id FOR SHARE
        """, (selected_brands,))
        if current_brands != [brands_by_id[identifier] for identifier in selected_brands]:
            raise stale_validation()
        names = sorted({
            (row.brand_id, key_text(row.raw["brand_model"])) for row in rows
            if not row.issues and row.sheet == "models" and not row.raw.get("model_key")
            and isinstance(row.raw.get("brand_model"), str) and row.raw["brand_model"]
        })
        if names:
            await connection.execute("""
                SELECT pg_advisory_xact_lock(hashtextextended(name, 0))
                FROM unnest(%s::text[]) WITH ORDINALITY AS keys(name, position) ORDER BY position
            """, ([f"bulk-model-name:{brand}:{name}" for brand, name in names],))
    state = await catalog_state(connection, selected_brands, rows, locked=locked)
    batch_refs = {}
    if any(row.sheet == "batches" and row.raw.get("content") for row in rows):
        batch_refs = await revision_attachments(connection, [
            item["draft_revision_id"] for item in state["batches"] if item["draft_revision_id"]
        ])
    by_id = {sheet: {item["id"]: item for item in state[sheet]} for sheet in TABLES}
    model_keys = {(item["brand_id"], item["model_key"]): item for item in state["models"] if not item["deleted_at"]}
    model_names = defaultdict(list)
    for item in model_keys.values():
        model_names[(item["brand_id"], key_text(item["brand_model"]))].append(item)
    variants = {(item["model_id"], item["color_key"]): item for item in state["variants"]}
    batches = defaultdict(list)
    for item in state["batches"]:
        if item["batch_code"] and item["status"] != "deleted_test":
            batches[(item["model_id"], item["batch_code"])].append(item)
    owners = {item["id"] for item in state["owners"]}
    planned_models = {}
    planned_colors = {}
    collisions = defaultdict(list)
    domain_cache = {}
    content_cache = {}
    for index, row in enumerate(rows, 1):
        if not row.issues:
            try:
                raw_id = IDENTIFIER.validate_python(row.raw["id"]) if row.raw.get("id") else None
                lookup = by_id[row.sheet].get(raw_id)
                if lookup and lookup["brand_id"] != row.brand_id:
                    row.problem("id", "RECORD_SCOPE_MISMATCH", "记录不属于当前品牌。")
                else:
                    validate_row(row, mode, raw_id, lookup, model_keys, model_names, planned_models,
                                 variants, planned_colors, batches, owners)
            except ValidationError as error:
                validation_issues(row, error)
        if not row.issues:
            parse_content(row)
            if row.sheet == "batches" and row.target and row.target["issued"] and not is_admin(session.role):
                if row.target["usage_class"] != row.body.usage_class:
                    row.problem("usage_class", "ACCESS_DENIED", "已出码或公开的批次仅管理员可更改用途。")
            if row.sheet == "batches" and row.content:
                current_refs = batch_refs.get(row.target["draft_revision_id"], []) if row.target else []
                if current_refs != row.content.model_dump(mode="json")["attachments"]:
                    row.permissions.add("batch.attachments.edit")
        if not row.issues and (row.generate_qr or (row.sheet == "qr_pages" and not row.target)):
            if row.brand_id not in domain_cache:
                domain_cache[row.brand_id] = await read_qr_domain(connection, row.brand_id, locked=locked)
            domain = domain_cache[row.brand_id]
            if not domain or not production_host(domain[1]):
                row.problem("brand", "PUBLIC_DOMAIN_REQUIRED", "请先为品牌登记正式扫码子域名。")
            else:
                row.references.append({"id": domain[0], "version": domain[1]})
        if not row.issues and row.content and row.content.attachments:
            attachments = row.content.model_dump(mode="json")["attachments"]
            cache_key = (row.brand_id, calculate_digest(attachments))
            try:
                if cache_key not in content_cache:
                    content_cache[cache_key] = await resolve_refs(
                        connection, row.brand_id, row.content.attachments, [], max_bytes=max_bytes,
                    )
            except ApiError as error:
                row.problem("content.attachments", error.code, error.message)
        try:
            if row.permissions:
                check_permissions(session, *sorted(row.permissions))
        except ApiError as error:
            row.problem("row", error.code, error.message)
        if row.key is not None:
            collisions[(row.sheet, row.key)].append(row)
        if progress and (index % 100 == 0 or index == len(rows)):
            await progress(index, len(rows))
    for group in collisions.values():
        if len(group) > 1:
            for row in group:
                row.problem("row", "DUPLICATE_IN_FILE", "文件中有重复的业务记录。")
    prevent_batch_conflicts(rows)
    await validate_qr_translations(connection, rows, max_bytes)
    if locked:
        await lock_permissions(connection, session, *sorted({code for row in rows for code in row.permissions}))
    return ExchangePlan(rows, calculate_digest({"mode": mode, "rows": [row.evidence() for row in rows]}))


def patch_for(row: ExchangeRow, color_ids: list[UUID]):
    if row.sheet == "models":
        updates = {"brand_model": row.body.brand_model}
        if "factory_model" in row.raw:
            updates["factory_model"] = row.body.factory_model
        return ModelPatch(**updates)
    if row.sheet == "variants":
        return VariantPatch(color_name=row.body.color_name)
    updates = {key: getattr(row.body, key) for key in ("batch_code", "manufacture_month", "usage_class", "owner_id")
               if key in row.raw}
    if "color_keys" in row.raw:
        updates["variant_ids"] = color_ids
    return BatchPatch(**updates) if updates else None


async def append_catalog_draft(connection, row, entry, entry_id, session, request_id, context, max_bytes) -> None:
    if row.content is None:
        return
    draft = await entry_draft(connection, row.brand_id, entry.subject_kind, entry_id, locked=True)
    if draft is None:
        raise stale_validation()
    layout = getattr(row.content, "layout", None)
    document = dict(draft["source_data"])
    if row.translations is not None:
        document["translations"] = row.translations
    if row.inherited_layout is not None:
        document["inherited_scan_layout"] = row.inherited_layout
    new_id, changed = await append_content(
        connection, row.brand_id, draft, row.content, session.user_id, adopted=entry is MODEL,
        layout=layout.model_dump(exclude_none=True) if layout is not None else None,
        batch_session=session if entry is BATCH else None, max_bytes=max_bytes,
        force=entry is MODEL and draft["adopted_revision_id"] != draft["id"],
        base_document=document,
    )
    if changed:
        await connection.execute(f"""
            UPDATE public.{entry.table}
            SET lock_version = lock_version + 1, updated_by = %s, updated_at = CURRENT_TIMESTAMP
            WHERE brand_id = %s AND id = %s
        """, (session.user_id, row.brand_id, entry_id))
        await write_brand_audit(
            connection, request_id, session, row.brand_id, action=f"{entry.name}_content_update",
            object_kind=entry.table, object_id=entry_id,
            changes={**context, "before_revision_id": draft["id"], "revision_id": new_id},
        )


async def write_entry(connection, row, model_id, color_ids, session, request_id, context, max_bytes) -> UUID:
    entry = ENTRIES[row.sheet]
    if row.target:
        entry_id = row.target["id"]
        patch = patch_for(row, color_ids)
        if patch:
            await update_catalog_entry(
                connection, entry, row.brand_id, entry_id, patch, row.target["version"],
                session, request_id, parent_id=model_id if entry is VARIANT else None,
                audit_context=context,
            )
        elif entry is BATCH and row.content:
            await ensure_batch_review_editable(connection, row.brand_id, entry_id)
            current = await fetch_entry(connection, BATCH, row.brand_id, entry_id, locked=True)
            if current["version"] != row.target["version"]:
                raise stale_validation()
    else:
        body = row.body
        if entry is BATCH:
            body = body.model_copy(update={"model_id": model_id, "variant_id": color_ids[0] if row.primary_color else None})
        entry_id = await insert_entry(connection, entry, row.brand_id, model_id, body, session.user_id)
        if entry is BATCH and color_ids:
            await replace_batch_colors(connection, row.brand_id, model_id, entry_id, color_ids)
        await write_brand_audit(
            connection, request_id, session, row.brand_id, action=f"{entry.name}_create",
            object_kind=entry.table, object_id=entry_id, changes={**context, "after": body.model_dump()},
        )
    await append_catalog_draft(connection, row, entry, entry_id, session, request_id, context, max_bytes)
    return entry_id


async def write_qr(connection, row, model_id, session, request_id, context, max_bytes, *, with_content: bool) -> UUID:
    brand_id = row.brand_id
    defaults = []
    if row.target and row.sheet == "qr_pages":
        record = await one_qr(connection, brand_id, model_id, row.target["id"], locked=True)
        check_not_pending(record)
        check_withdrawal_idle(record)
        if record["version"] != row.target["version"]:
            raise stale_validation()
    else:
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        key = f"bulk-exchange:{context['bulk_run_id']}:{row.sheet}:{row.raw['source_row']}"
        record, created = await create_qr(connection, brand_id, model, session.user_id, key, max_bytes=max_bytes)
        if created and with_content and record.get("template_revision_id"):
            from app.modules.catalog.scan_templates import scan_template_revision
            revision = await scan_template_revision(connection, brand_id, record["template_revision_id"])
            defaults = revision["layout"].get("default_attachments", [])
        if created:
            await write_brand_audit(
                connection, request_id, session, brand_id, action="model_qr_create",
                object_kind="model_qr_codes", object_id=record["id"],
                changes={**context, "model_id": model_id, "url": record["url"]},
            )
    if with_content:
        draft = await exchanged_qr_draft(connection, row, record, max_bytes, defaults=defaults)
        changed = any(draft[key] != record[key] for key in ("source_data", "source_locale", "layout"))
        translation_count, translations = 0, []
        if row.scan_translations and row.scan_translations.units:
            model = await fetch_entry(connection, MODEL, brand_id, model_id)
            page = await qr_translation_page(connection, brand_id, model, draft)
            translation_count, translations = await import_qr_translations(connection, record["id"], row.scan_translations, page)
        elif changed:
            model = await fetch_entry(connection, MODEL, brand_id, model_id)
            await sync_qr_translation_source(connection, brand_id, model, draft)
        if changed or translation_count:
            await persist_page_update(connection, record["id"], session.user_id, draft["source_data"],
                                      draft["source_locale"], draft["layout"])
            await write_brand_audit(
                connection, request_id, session, brand_id, action="model_qr_content_update",
                object_kind="model_qr_codes", object_id=record["id"],
                changes={**context, "model_id": model_id, "version": record["version"] + 1,
                         "translation_count": translation_count, "translations": translations,
                         **qr_content_audit(record, draft)},
            )
    return record["id"]


async def apply_exchange(
    connection, session, tables: dict[str, list[dict]], *, mode: str, brand_id: UUID | None = None,
    validation_digest: str, request_id: str, run_id: UUID, progress: Progress | None = None,
    max_bytes: int | None = None,
) -> list[dict]:
    await lock_permissions(connection, session)
    plan = await validate_exchange(connection, session, tables, mode=mode, brand_id=brand_id, locked=True,
                                   max_bytes=max_bytes)
    if plan.validation_digest != validation_digest or any(row.issues for row in plan.records):
        raise stale_validation()
    models = {}
    variants = {}
    results = {}
    ordered = sorted(enumerate(plan.records), key=lambda item: (
        TABLES.index(item[1].sheet),
        (item[1].brand_id, item[1].key[1]) if item[1].sheet == "models" else (item[1].brand_id, item[0]),
    ))
    processed = 0
    for batched, grouped in groupby(ordered, key=lambda item: (
        item[1].sheet == "models" and item[1].target is None and item[1].content is None and not item[1].generate_qr
    )):
        group = list(grouped)
        if batched:
            for offset in range(0, len(group), 100):
                chunk = group[offset:offset + 100]
                created = await insert_exchange_models(connection, [row for _, row in chunk], session, request_id, run_id)
                for (index, row), result_id in zip(chunk, created, strict=True):
                    models[row.key] = result_id
                    results[index] = row.result(result_id)
                processed += len(chunk)
                if progress:
                    await progress(processed, len(plan.records))
            continue
        for index, row in group:
            result_id = await write_exchange_row(connection, row, models, variants, session, request_id, run_id, max_bytes)
            results[index] = row.result(result_id)
            processed += 1
            if progress and (processed % 50 == 0 or processed == len(plan.records)):
                await progress(processed, len(plan.records))
    return [results[index] for index in range(len(plan.records))]


def exchange_context(row: ExchangeRow, run_id: UUID) -> dict:
    return {"bulk_run_id": run_id, "source_sheet": row.sheet, "source_row": row.raw["source_row"]}


async def write_exchange_row(connection, row, models, variants, session, request_id, run_id, max_bytes):
    context = exchange_context(row, run_id)
    model_id = row.parent["id"] if row.parent else models.get(row.parent_key)
    try:
        if row.sheet == "qr_pages":
            return await write_qr(connection, row, model_id, session, request_id, context, max_bytes, with_content=True)
        known_colors = {(*row.parent_key, item["color_key"]): item["id"]
                        for item in row.references if "color_key" in item}
        colors = [variants[key] if key in variants else known_colors[key] for key in row.colors]
        result_id = await write_entry(connection, row, model_id, colors, session, request_id, context, max_bytes)
        if row.sheet == "models":
            models[row.key] = result_id
            if row.generate_qr:
                await write_qr(connection, row, result_id, session, request_id, context, max_bytes, with_content=False)
        elif row.sheet == "variants":
            variants[row.key] = result_id
        return result_id
    except ApiError as error:
        raise ApiError(error.status_code, error.code, error.message, details={
            **(error.details or {}), "sheet_name": row.sheet, "source_row": row.raw["source_row"],
        }) from error
