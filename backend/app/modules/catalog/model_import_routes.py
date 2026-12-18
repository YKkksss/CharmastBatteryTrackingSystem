from collections import Counter, defaultdict
from collections.abc import AsyncGenerator, Iterable
from dataclasses import dataclass, field
from functools import partial
from hashlib import sha256
from pathlib import PureWindowsPath
from typing import Annotated, Literal, TypeVar
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from urllib.parse import quote
from pydantic import Field, StrictBool, StringConstraints, ValidationError, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.errors import ApiError
from app.modules.auth.permissions import check_permissions, lock_permissions, require_page, require_permission
from app.modules.auth.repository import StaffSession
from app.modules.catalog.batch_attachments import list_revision_refs
from app.modules.catalog.brand_support import (
    brand_connection, brand_not_found, require_idempotency_key, validate_display_text, write_brand_audit,
)
from app.modules.catalog.brands import BRAND_RELATIONS
from app.modules.catalog.entry_content import adopted_source, read_product_template_source
from app.modules.catalog.entry_repository import (
    BATCH, MODEL, VARIANT, insert_entry, lock_catalog_create_request, read_brand_status, resource_not_found,
    store_catalog_create_request,
)
from app.modules.catalog.entry_schemas import BatchCreate, EntryInput, ModelCreate, VariantCreate
from app.modules.catalog.identity import parse_manufacture_month, production_host
from app.modules.catalog.model_import_parser import (
    COLOR_DELIMITERS, IDENTITY_TEXT, key_text, parse_model_workbook, required_import_errors,
)
from app.modules.catalog.model_import_template import apply_import_template
from app.modules.catalog.model_import_workbook import import_workbook
from app.modules.catalog.model_qr_repository import create_qr, read_qr_domain
from app.modules.catalog.product_content import apply_form
from app.modules.catalog.product_templates import ContentEdit, append_content, model_content_row
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["型号资料导入"], dependencies=[Depends(require_page("page.models"))])
ModelImporter = Annotated[StaffSession, Depends(require_permission("model.import"))]
PATH = "/brands/{brand_id}/models/import"
MAX_FILES = 20
MAX_ITEMS = 200
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_UPLOAD_BYTES = 40 * 1024 * 1024
MAX_SELECTION_BYTES = 12 * 1024 * 1024


class ImportColorMatch(EntryInput):
    name: str
    variant_id: UUID | None


class ModelImportItem(EntryInput):
    filename: Annotated[str, StringConstraints(min_length=1, max_length=255)]
    sheet: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    row: Annotated[int, Field(ge=1, le=1_048_576)]
    factory_model: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1024)] = ""
    brand_model: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1024)] = ""
    brand_hint: str | None = Field(default=None, max_length=120, exclude_if=lambda value: value is None)
    batch_number: str = Field(default="", exclude_if=lambda value: not value)
    manufacture_month: str = Field(default="", exclude_if=lambda value: not value)
    color_names: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    existing_model_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    color_matches: list[ImportColorMatch] | None = Field(default=None, exclude_if=lambda value: value is None)
    locale: Literal["en", "zh-CN"] = "en"
    basic_info: dict = Field(default_factory=dict)
    content: dict = Field(default_factory=dict)
    template_revision_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)

    def source(self) -> dict:
        return {"filename": self.filename, "sheet": self.sheet, "row": self.row}

    @property
    def planned_batch_count(self) -> int:
        return len(self.color_names) if self.batch_number and self.manufacture_month else 0


class ModelImportOptions(EntryInput):
    generate_qr: StrictBool | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="before")
    @classmethod
    def filter_import_fields(cls, data):
        if not isinstance(data, dict) or not isinstance(data.get("generate_qr"), bool):
            return data
        items = data.get("items")
        if not isinstance(items, list):
            return data
        ignored = {"batch_number", "manufacture_month", "color_names", "color_matches"}
        if data["generate_qr"] is False:
            ignored.update({"basic_info", "content", "locale", "template_revision_id"})
        return {**data, "items": [
            {key: value for key, value in item.items() if key not in ignored and not (
                data["generate_qr"] is False and key == "factory_model" and not isinstance(value, str)
            )} if isinstance(item, dict) else item
            for item in items
        ]}


class ModelImportSelection(ModelImportOptions):
    items: Annotated[list[ModelImportItem], Field(min_length=1, max_length=MAX_ITEMS)]

    @model_validator(mode="after")
    def same_template_revision(self):
        if len({item.template_revision_id for item in self.items}) > 1:
            raise ValueError("同次导入须使用同一份资料模板版本。")
        return self


class AssignedModelImportItem(ModelImportItem):
    brand_id: UUID
    template_revision_id: None = Field(default=None, exclude=True)


class GlobalModelImportSelection(ModelImportOptions):
    fallback_brand_id: UUID | None = None
    items: Annotated[list[AssignedModelImportItem], Field(min_length=1, max_length=MAX_ITEMS)]


Selection = TypeVar("Selection", bound=EntryInput)


async def bounded_body(request: Request, limit: int, message: str) -> AsyncGenerator[bytes, None]:
    length = 0
    async for chunk in request.stream():
        length += len(chunk)
        if length > limit:
            raise ApiError(413, "FILE_TOO_LARGE", message)
        yield chunk


async def read_selection(request: Request, schema: type[Selection]) -> Selection:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "型号导入确认需要 JSON 格式。")
    data = bytearray()
    async for chunk in bounded_body(request, MAX_SELECTION_BYTES, "型号资料超过 12 MiB，请分批导入。"):
        data.extend(chunk)
    try:
        return schema.model_validate_json(data)
    except ValidationError:
        raise ApiError(422, "VALIDATION_FAILED", "请核对预检后的型号资料并重新选择要导入的行。") from None


def parsed_item(row: dict) -> ModelImportItem:
    return ModelImportItem.model_validate({key: value for key, value in row.items() if key in ModelImportItem.model_fields})


def form_uuid(form, field_name: str, label: str) -> UUID | None:
    values = form.getlist(field_name)
    if not values:
        return None
    try:
        if len(values) != 1 or not isinstance(values[0], str):
            raise ValueError
        return UUID(values[0])
    except ValueError:
        raise ApiError(422, "VALIDATION_FAILED", f"所选{label}标识无效。") from None


async def read_workbooks(
    request: Request, *, global_import: bool, quick_import: bool = False,
) -> tuple[list[dict], list[ModelImportItem], list[dict], UUID | None, bool | None]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "multipart/form-data":
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "请上传 .xlsx 文件。")
    parser = MultiPartParser(
        request.headers, bounded_body(request, MAX_UPLOAD_BYTES + 64 * 1024, "上传总量超过 40 MiB，请分批导入。"),
        max_files=MAX_FILES, max_fields=2,
    )
    try:
        form = await parser.parse()
    except MultiPartException:
        raise ApiError(422, "INVALID_MODEL_IMPORT_FILES", f"请一次上传 1 至 {MAX_FILES} 份 Excel 文件。") from None
    rows: list[dict] = []
    items: list[ModelImportItem] = []
    errors: list[dict] = []
    seen: set[str] = set()
    try:
        if global_import and "template_id" in form:
            raise ApiError(422, "VALIDATION_FAILED", "使用产品资料模板前请选择品牌。")
        option = "fallback_brand_id" if global_import else "template_id"
        modes = form.getlist("generate_qr")
        if modes and modes not in (["true"], ["false"]):
            raise ApiError(422, "VALIDATION_FAILED", "请明确是否同时生成二维码。")
        generate_qr = modes[0] == "true" if modes else None
        selected_id = None if generate_qr is False and not global_import else form_uuid(
            form, option, "默认品牌" if global_import else "产品资料模板",
        )
        if quick_import and (modes or selected_id is not None):
            raise ApiError(422, "VALIDATION_FAILED", "请在 Excel 中逐条填写品牌和是否生成二维码。")
        files = [(name, file) for name, file in form.multi_items() if name not in {option, "generate_qr"}]
        options = {"require_brand": False} if global_import else {}
        if generate_qr is not None:
            options["generate_qr"] = generate_qr
        if quick_import:
            options["quick_import"] = True
        parse = partial(parse_model_workbook, **options)
        if not files or any(name != "files" or not isinstance(file, UploadFile) for name, file in files):
            raise ApiError(422, "INVALID_MODEL_IMPORT_FILES", "请在 files 字段上传 Excel 文件。")
        if sum(file.size or 0 for _, file in files) > MAX_UPLOAD_BYTES:
            raise ApiError(413, "FILE_TOO_LARGE", "上传总量超过 40 MiB，请分批导入。")
        async with request.app.state.model_import_workers:
            for _, file in files:
                filename = PureWindowsPath(file.filename or "").name or "未命名文件"
                if filename.casefold() in seen:
                    errors.append({"filename": filename, "error": "本次已选择同名文件，请修改文件名后重试。"})
                    continue
                seen.add(filename.casefold())
                try:
                    if len(filename) > 255 or not validate_display_text(filename).lower().endswith(".xlsx"):
                        raise ValueError("请选择有效的 .xlsx 文件。")
                    if file.size is not None and file.size > MAX_FILE_BYTES:
                        raise ValueError("单份文件超过 10 MiB，请分批导入。")
                    data = await file.read(MAX_FILE_BYTES + 1)
                    if len(data) > MAX_FILE_BYTES:
                        raise ValueError("单份文件超过 10 MiB，请分批导入。")
                    parsed = await run_in_threadpool(parse, data, filename)
                    if len(rows) + len(parsed) > MAX_ITEMS:
                        raise ApiError(413, "MODEL_IMPORT_LIMIT_EXCEEDED", f"本次最多预检 {MAX_ITEMS} 个型号，请分批导入。")
                    file_items = [] if quick_import else [parsed_item(row) for row in parsed]
                    rows.extend(parsed)
                    items.extend(file_items)
                except ValidationError:
                    errors.append({"filename": filename, "error": "表内资料或来源信息超出可解析范围。"})
                except ValueError as exc:
                    errors.append({"filename": filename, "error": str(exc)})
        return rows, items, errors, selected_id, generate_qr
    finally:
        await form.close()


@dataclass
class ImportBrands:
    names: dict[str, set[UUID]] = field(default_factory=dict)
    labels: dict[UUID, str] = field(default_factory=dict)


async def active_import_brands(connection) -> ImportBrands:
    result = await connection.execute(f"""
        SELECT b.id, b.code, b.internal_name, r.source_data #>> '{{theme,public_brand_name}}',
               draft.source_data #>> '{{theme,public_brand_name}}'
        {BRAND_RELATIONS}
        WHERE b.status = 'active' AND b.deleted_at IS NULL
    """)
    brands = ImportBrands()
    for brand_id, code, name, *aliases in await result.fetchall():
        brands.labels[brand_id] = name
        for alias in (code, name, *aliases):
            if alias:
                brands.names.setdefault(key_text(alias), set()).add(brand_id)
    return brands


def resolve_import_brand(
    brands: ImportBrands, hint: str | None, fallback_id: UUID | None, *, cell: str = "品牌",
) -> tuple[UUID | None, Literal["workbook", "fallback"] | None, str | None]:
    if hint and hint.strip():
        ids = brands.names.get(key_text(hint), set())
        if len(ids) == 1:
            return next(iter(ids)), "workbook", None
        if not ids:
            return None, None, f"{cell}「{hint}」未匹配到启用的品牌，请核对品牌名称或代码。"
        return None, None, f"{cell}「{hint}」匹配多个品牌，请在表格中填写准确的品牌代码后重新上传。"
    if fallback_id is None:
        return None, None, f"{cell} 请填写品牌或选择默认品牌。"
    if fallback_id not in brands.labels:
        return None, None, f"{cell} 未填写品牌，所选默认品牌已停用或不存在，请重新选择。"
    return fallback_id, "fallback", None


def import_identity_errors(item: ModelImportItem, *, require_brand: bool = True) -> list[str]:
    errors = required_import_errors(item.model_dump(), require_brand=require_brand)
    if item.batch_number:
        try:
            IDENTITY_TEXT.validate_python(item.batch_number)
        except ValidationError:
            errors.append("批次/序列号须为 1 至 120 位有效文字，不能包含换行或首尾空格。")
    if item.manufacture_month:
        try:
            parse_manufacture_month(item.manufacture_month)
        except ValueError:
            errors.append("生产日期须为有效的 YYYY-MM 格式。")
    if any("/" in color or COLOR_DELIMITERS.search(color) for color in item.color_names):
        errors.append("本批次生产颜色须按 / 分隔为独立颜色。")
    if len({key_text(name) for name in item.color_names}) != len(item.color_names):
        errors.append("本批次生产颜色不能重复，请重新预检查。")
    return errors


@dataclass
class ImportCatalog:
    models: dict[str, list[tuple]] = field(default_factory=lambda: defaultdict(list))
    colors: dict[tuple[UUID, str], list[tuple]] = field(default_factory=lambda: defaultdict(list))
    batches: set[tuple[UUID, str]] = field(default_factory=set)

    def match(
        self, item: ModelImportItem, cell: str, errors: list[str], generate_qr: bool | None,
    ) -> tuple[UUID | None, list[ImportColorMatch]]:
        models = self.models.get(key_text(item.brand_model), [])
        model_id = None
        if len(models) > 1:
            errors.append(f"{cell} 品牌型号「{item.brand_model}」匹配到多个型号，无法确定归属。")
        elif models:
            model_id, factory, status = models[0]
            if generate_qr is not None:
                if generate_qr and status != "active":
                    errors.append(f"{cell} 型号「{item.brand_model}」已归档，不能生成二维码。")
                return model_id, []
            if not item.color_names:
                errors.append(f"{cell} 此品牌已存在型号「{item.brand_model}」，如需追加批次请填写生产颜色。")
            elif status != "active":
                errors.append(f"{cell} 型号「{item.brand_model}」已归档，不能导入颜色或批次。")
            elif item.factory_model and key_text(item.factory_model) != key_text(factory):
                errors.append(f"{cell} 工厂型号「{item.factory_model}」与已有记录「{factory or '未填写'}」不一致，请核对。")
        matches = []
        for name in item.color_names:
            colors = self.colors.get((model_id, key_text(name)), [])
            variant_id = None
            if len(colors) > 1:
                errors.append(f"型号「{item.brand_model}」存在多个同名颜色「{name}」，请先核对颜色列表。")
            elif colors:
                variant_id, status = colors[0]
                if status != "active":
                    errors.append(f"颜色「{name}」已归档，不能继续导入。")
                elif item.planned_batch_count and (variant_id, item.batch_number) in self.batches:
                    errors.append(f"型号「{item.brand_model}」的颜色「{name}」已存在批号「{item.batch_number}」，请勿重复导入。")
            matches.append(ImportColorMatch(name=name, variant_id=variant_id))
        return model_id, matches


async def read_import_catalog(
    connection, brand_id: UUID | None, model_names: Iterable[str], *, include_batches: bool,
    items: Iterable[ModelImportItem] = (),
) -> ImportCatalog:
    catalog = ImportCatalog()
    requested = {key_text(name) for name in model_names}
    if brand_id is None or not requested:
        return catalog
    result = await connection.execute("""
        SELECT id, brand_model, factory_model, status FROM public.product_models WHERE brand_id = %s AND deleted_at IS NULL
    """, (brand_id,))
    model_ids = []
    for model_id, name, factory, status in await result.fetchall():
        key = key_text(name)
        if key in requested:
            catalog.models[key].append((model_id, factory, status))
            model_ids.append(model_id)
    if not model_ids or not include_batches:
        return catalog
    result = await connection.execute("""
        SELECT id, model_id, color_name, status FROM public.model_variants
        WHERE brand_id = %s AND model_id = ANY(%s)
    """, (brand_id, model_ids))
    variant_ids = []
    for variant_id, model_id, name, status in await result.fetchall():
        catalog.colors[model_id, key_text(name)].append((variant_id, status))
        variant_ids.append(variant_id)
    batch_numbers = [item.batch_number for item in items if item.planned_batch_count and "\0" not in item.batch_number]
    if variant_ids and batch_numbers:
        result = await connection.execute("""
            SELECT variant_id, batch_code FROM public.production_batches
            WHERE brand_id = %s AND variant_id = ANY(%s) AND batch_code = ANY(%s) AND status <> 'deleted_test'
        """, (brand_id, variant_ids, batch_numbers))
        catalog.batches.update(await result.fetchall())
    return catalog


async def existing_batch_snapshots(
    connection, brand_id: UUID, model_id: UUID, matches: list[ImportColorMatch], draft: ContentEdit, source: dict,
) -> dict[UUID | None, dict]:
    snapshots = {}
    revisions = {}
    incoming = draft.model_dump(mode="json", exclude_none=True)
    warnings = source.setdefault("warnings", [])
    for match in matches:
        if match.variant_id in snapshots:
            continue
        base = await adopted_source(connection, brand_id, model_id, match.variant_id)
        if base is None:
            base = {"source_data": {}, "source_locale": draft.locale, "id": None}
        if base["id"] in revisions:
            snapshots[match.variant_id] = revisions[base["id"]]
            continue
        merged = apply_import_template(incoming, base)
        warnings.extend(message for message in merged["warnings"] if message not in warnings)
        form = ContentEdit(locale=merged["locale"], basic_info=merged["basic_info"], content=merged["content"], attachments=[])
        revisions[base["id"]] = snapshots[match.variant_id] = {
            **base, "source_data": apply_form(base["source_data"], form), "source_locale": form.locale,
        }
    return snapshots


@dataclass
class ValidImport:
    model: ModelCreate
    draft: ContentEdit
    matches: list[ImportColorMatch]
    snapshots: dict[UUID | None, dict]
    existing_model_id: UUID | None

    def permissions(self, item: ModelImportItem, generate_qr: bool | None) -> list[str]:
        model_id = self.existing_model_id
        if generate_qr is not None:
            permissions = ["model.create"] if model_id is None else []
            if generate_qr:
                permissions.extend(("model.qr.create", "model.qr.edit"))
                if item.template_revision_id is not None:
                    permissions.append("template.bind")
            return permissions
        permissions = []
        if model_id is None:
            permissions.extend(("model.create", "model.content.edit"))
            if self.model.product_template_id is not None:
                permissions.append("template.bind")
        if any(match.variant_id is None for match in self.matches):
            permissions.append("variant.create")
        if item.planned_batch_count:
            permissions.append("batch.create")
            if model_id is not None:
                permissions.append("batch.content.edit")
        return permissions


async def validate_items(
    connection, brand_id: UUID | None, items: list[ModelImportItem], template_id: UUID | None = None,
    *, preview: list[dict] | None = None, names: dict[str, set[UUID]] | None = None,
    generate_qr: bool | None = None, require_brand: bool = True, source_counts: Counter | None = None,
    preview_session: StaffSession | None = None,
) -> tuple[list[dict], list[ValidImport]]:
    counts = Counter(key_text(item.brand_model) for item in items if item.brand_model)
    sources = source_counts if source_counts is not None else Counter((item.filename, item.sheet, item.row) for item in items)
    catalog = await read_import_catalog(
        connection, brand_id, (item.brand_model for item in items), include_batches=generate_qr is None, items=items,
    )
    domain = await read_qr_domain(connection, brand_id) if generate_qr and brand_id is not None else None
    if names is None and any(item.brand_hint for item in items):
        names = (await active_import_brands(connection)).names
    findings: list[dict] = []
    valid: list[ValidImport] = []
    for index, item in enumerate(items):
        source = preview[index] if preview is not None else {}
        errors = list(source.get("errors", [])) if preview is not None else import_identity_errors(item, require_brand=require_brand)
        model_cell = source.get("model_cell") or f"C{item.row}"
        if brand_id and item.brand_hint and brand_id not in (names or {}).get(key_text(item.brand_hint), set()):
            errors.append(f"{source.get('brand_cell') or '品牌'}「{item.brand_hint}」与所选品牌不一致，请核对表内品牌或重新选择。")
        model = draft = None
        try:
            model = ModelCreate(
                factory_model=item.factory_model, brand_model=item.brand_model,
                product_template_id=template_id if generate_qr is None else None, color_names=item.color_names,
            )
        except ValidationError as exc:
            labels = {"factory_model": "工厂型号", "brand_model": "品牌型号"}
            for failure in exc.errors(include_input=False, include_context=False, include_url=False):
                key = failure["loc"][0]
                if source.get("errors"):
                    continue
                if key == "color_names":
                    errors.append("本批次生产颜色最多 100 种，名称须为 1 至 120 位有效文字且不能重复。")
                elif getattr(item, key):
                    errors.append(f"{labels[key]}须为 1 至 120 位有效文字。")
        if generate_qr is None and item.brand_model and counts[key_text(item.brand_model)] > 1:
            errors.append(f"{model_cell} 本次导入中品牌型号「{item.brand_model}」重复，请核对。")
        model_id, matches = catalog.match(item, model_cell, errors, generate_qr)
        if generate_qr and brand_id is not None and (domain is None or not production_host(domain[1])):
            errors.append("请先为品牌登记正式扫码子域名。")
        if preview is not None:
            source["existing_model_id"] = model_id
            source["color_matches"] = [match.model_dump() for match in matches]
        elif generate_qr is None and (
            item.existing_model_id != model_id or
            ((model_id is not None or item.color_matches is not None) and item.color_matches != matches)
        ):
            errors.append("型号或颜色与预检查结果不一致，请重新预检查。")
        elif generate_qr is not None and item.existing_model_id is not None and item.existing_model_id != model_id:
            errors.append("型号与预检查结果不一致，请重新预检查。")
        if sources[(item.filename, item.sheet, item.row)] > 1:
            errors.append("本次选择中重复包含了同一来源行。")
        try:
            draft = ContentEdit(locale=item.locale, basic_info=item.basic_info, content=item.content, attachments=[])
        except ValidationError as exc:
            fields = {failure["loc"][0] for failure in exc.errors(include_input=False, include_context=False, include_url=False)}
            if "basic_info" in fields:
                errors.append("基本信息含有超长或无效的字段，请核对源表。")
            if "content" in fields or not fields:
                errors.append("扫码页资料含有超长或无效的字段，请核对源表。")
        snapshots = {}
        if not errors and item.planned_batch_count and model_id is not None and template_id is None:
            try:
                snapshots = await existing_batch_snapshots(connection, brand_id, model_id, matches, draft, source)
            except ValidationError:
                errors.append("与已有资料合并后，扫码页字段格式或容量超出限制，请核对型号默认资料。")
        if not errors and model is not None and draft is not None:
            accepted = ValidImport(model, draft, matches, snapshots, model_id)
            if preview_session is not None:
                try:
                    check_permissions(preview_session, *accepted.permissions(item, generate_qr))
                except ApiError as exc:
                    if exc.code not in {"ACCESS_DENIED", "PAGE_ACCESS_DENIED"}:
                        raise
                    errors.append(exc.message)
            if not errors:
                valid.append(accepted)
        findings.append({**item.source(), "errors": list(dict.fromkeys(errors))})
    return findings, valid


async def validate_import_groups(
    connection, items: list[ModelImportItem], brand_ids: list[UUID | None], brands: ImportBrands,
    *, preview: list[dict] | None = None, generate_qr: bool | None = None, preview_session: StaffSession | None = None,
) -> tuple[list[dict], dict[int, ValidImport]]:
    groups: dict[UUID, list[int]] = defaultdict(list)
    findings = []
    validated = {}
    for index, (item, brand_id) in enumerate(zip(items, brand_ids, strict=True)):
        errors = list(preview[index].get("errors", [])) if preview is not None else []
        findings.append({**item.source(), "errors": errors})
        if brand_id is not None:
            groups[brand_id].append(index)
    source_counts = Counter((item.filename, item.sheet, item.row) for item in items)
    for brand_id, indexes in groups.items():
        group_findings, group_validated = await validate_items(
            connection, brand_id, [items[index] for index in indexes],
            preview=[preview[index] for index in indexes] if preview is not None else None,
            names=brands.names, require_brand=False, source_counts=source_counts,
            generate_qr=generate_qr, preview_session=preview_session,
        )
        for index, finding in zip(indexes, group_findings, strict=True):
            findings[index] = finding
        if len(group_validated) == len(indexes):
            validated.update(zip(indexes, group_validated, strict=True))
    return findings, validated


async def selected_import_template(connection, brand_id: UUID, body: ModelImportSelection) -> dict | None:
    revision_id = body.items[0].template_revision_id
    if revision_id is None:
        return None
    template = await read_product_template_source(connection, brand_id, revision_id=revision_id)
    if template is None:
        raise resource_not_found()
    return template


@router.get("/models/import-template.xlsx")
def download_model_import_template():
    filename = quote("型号与扫码页资料导入模板.xlsx")
    return Response(import_workbook(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}", "Cache-Control": "no-store"})


@router.post("/models/import-preview")
async def post_auto_model_import_preview(request: Request, session: ModelImporter):
    return await preview_workbooks(request, None, session)


@router.post(f"{PATH}-preview")
async def post_model_import_preview(request: Request, brand_id: UUID, session: ModelImporter):
    return await preview_workbooks(request, brand_id, session)


async def preview_workbooks(request: Request, brand_id: UUID | None, session: StaffSession):
    rows, items, files, selected_id, generate_qr = await read_workbooks(request, global_import=brand_id is None)
    data = {"files": files}
    async with brand_connection(request) as connection:
        brands = await active_import_brands(connection)
        if brand_id is None:
            brand_ids = []
            for row in rows:
                resolved, source, error = resolve_import_brand(
                    brands, row.get("brand_hint"), selected_id, cell=row.get("brand_cell") or "品牌",
                )
                brand_ids.append(resolved)
                if error:
                    row.setdefault("errors", []).append(error)
                else:
                    row.update(brand_id=resolved, brand_name=brands.labels[resolved], brand_source=source)
            findings, _ = await validate_import_groups(
                connection, items, brand_ids, brands, preview=rows, generate_qr=generate_qr, preview_session=session,
            )
            if len(set(brand_ids)) == 1 and not files and all(not row["errors"] for row in findings):
                data["brand_id"] = brand_ids[0]
        else:
            await read_brand_status(connection, brand_id, write=True)
            data["brand_id"] = brand_id
            if selected_id is not None:
                template = await read_product_template_source(connection, brand_id, template_id=selected_id)
                if template is None:
                    raise resource_not_found()
                attachments = await list_revision_refs(connection, brand_id, template["id"])
                rows = [
                    row if row.get("errors") else {**apply_import_template(row, template), "attachments": attachments}
                    for row in rows
                ]
                items = [parsed_item(row) for row in rows]
                data["template"] = {"id": selected_id, "name": template["template_name"], "version": template["revision_no"]}
            findings, _ = await validate_items(
                connection, brand_id, items, selected_id, preview=rows, names=brands.names,
                generate_qr=generate_qr, preview_session=session,
            )
    for row, issue, item in zip(rows, findings, items, strict=True):
        row.pop("brand_cell", None)
        row.pop("model_cell", None)
        row["errors"] = issue["errors"]
        row["planned_batch_count"] = 0 if row["errors"] else item.planned_batch_count
        if generate_qr is not None:
            row["planned_qr_count"] = int(generate_qr and not row["errors"])
    data["items"] = rows
    return success(request, data)


@router.post(f"{PATH}-validate")
async def post_model_import_validate(request: Request, brand_id: UUID, session: ModelImporter):
    body = await read_selection(request, ModelImportSelection)
    async with brand_connection(request) as connection:
        await read_brand_status(connection, brand_id, write=True)
        template = await selected_import_template(connection, brand_id, body)
        findings, _ = await validate_items(
            connection, brand_id, body.items, template["product_template_id"] if template else None,
            preview_session=session, generate_qr=body.generate_qr,
        )
    return success(request, {"items": findings})


async def create_import_variants_and_batches(
    connection, brand_id: UUID, model_id: UUID, item: ModelImportItem, session: StaffSession, request_id: str,
    validated: ValidImport, snapshot: dict | None,
) -> list[UUID]:
    batch_ids = []
    for match in validated.matches:
        variant_id = match.variant_id
        if variant_id is None:
            color = VariantCreate(color_name=match.name)
            variant_id = await insert_entry(connection, VARIANT, brand_id, model_id, color, session.user_id)
            await write_brand_audit(
                connection, request_id, session, brand_id, action="variant_create", object_kind=VARIANT.table,
                object_id=variant_id, changes={"after": color.model_dump(), "import_source": item.source()},
            )
        if not item.planned_batch_count:
            continue
        batch_source = validated.snapshots.get(match.variant_id, snapshot)
        batch = BatchCreate(
            variant_id=variant_id, batch_code=item.batch_number, manufacture_month=item.manufacture_month,
            owner_id=session.user_id, usage_class="production",
        )
        batch_id = await insert_entry(connection, BATCH, brand_id, None, batch, session.user_id, template_snapshot=batch_source)
        await write_brand_audit(
            connection, request_id, session, brand_id, action="batch_create", object_kind=BATCH.table,
            object_id=batch_id, changes={"after": batch.model_dump(), "import_source": item.source()},
        )
        batch_ids.append(batch_id)
    return batch_ids


async def save_import_item(
    connection, brand_id: UUID, item: ModelImportItem, validated: ValidImport, session: StaffSession,
    request_id: str, template: dict | None = None,
) -> dict:
    model, draft = validated.model, validated.draft
    snapshot = None
    if template is not None:
        snapshot = {**template, "source_data": apply_form(template["source_data"], draft), "source_locale": draft.locale}
    provenance = {**item.source(), "batch_number": item.batch_number, "manufacture_month": item.manufacture_month}
    model_id = item.existing_model_id
    if model_id is None:
        model_id = await insert_entry(
            connection, MODEL, brand_id, None, model, session.user_id, template_snapshot=snapshot,
            import_batch=None if item.planned_batch_count else (item.batch_number, item.manufacture_month),
        )
        row = await model_content_row(connection, brand_id, model_id, locked=True)
        revision_id = row["id"]
        if snapshot is None:
            revision_id, _ = await append_content(connection, brand_id, row, draft, session.user_id, adopted=True)
        await write_brand_audit(
            connection, request_id, session, brand_id, action="model_create",
            object_kind=MODEL.table, object_id=model_id,
            changes={"after": model.model_dump(), "import_source": provenance, "draft_revision_id": revision_id,
                     **({"template_revision_id": template["id"]} if template else {})},
        )
    batch_ids = await create_import_variants_and_batches(
        connection, brand_id, model_id, item, session, request_id,
        validated, snapshot if item.existing_model_id else None,
    )
    return {**provenance, "model_id": model_id, "factory_model": model.factory_model,
            "brand_model": model.brand_model, "batch_ids": batch_ids, "reused_model": item.existing_model_id is not None}


async def save_import_model(
    connection, brand_id: UUID, model_id: UUID | None, model: ModelCreate, source: dict, session: StaffSession,
    request_id: str, key: str, *, page: ContentEdit | None = None, template: dict | None = None,
    max_bytes: int | None = None,
) -> dict:
    record = {**source, "reused_model": model_id is not None, "batch_ids": []}
    if model_id is None:
        model_id = await insert_entry(connection, MODEL, brand_id, None, model, session.user_id)
        await write_brand_audit(
            connection, request_id, session, brand_id, action="model_create", object_kind=MODEL.table,
            object_id=model_id, changes={"after": model.model_dump(), "import_source": source},
        )
    record.update(model_id=model_id, brand_model=model.brand_model, factory_model=model.factory_model)
    if page is not None:
        qr_key = sha256(f"model-import-qr:{key}".encode()).hexdigest()
        qr, new = await create_qr(
            connection, brand_id, {"id": model_id}, session.user_id, qr_key, imported_page=page, template=template,
            max_bytes=max_bytes,
        )
        if new:
            await write_brand_audit(
                connection, request_id, session, brand_id, action="model_qr_create", object_kind="model_qr_codes",
                object_id=qr["id"], changes={"url": qr["url"], "import_source": source},
            )
        record.update(qr_id=qr["id"], qr_url=qr["url"], qr_token=qr["token"])
    return record


async def save_import_rows(
    connection, rows: Iterable[tuple[ModelImportItem, ValidImport]], session: StaffSession,
    request_id: str, key: str, generate_qr: bool | None,
    *, scoped_brand: UUID | None = None, template: dict | None = None,
    max_bytes: int | None = None,
) -> dict:
    created = []
    model_ids = {}
    created_qrs = 0
    for index, (item, validated) in enumerate(rows):
        brand_id = scoped_brand if scoped_brand is not None else item.brand_id
        if generate_qr is None:
            record = await save_import_item(connection, brand_id, item, validated, session, request_id, template)
        else:
            model_key = (brand_id, key_text(item.brand_model))
            model_id = validated.existing_model_id or model_ids.get(model_key)
            record = await save_import_model(
                connection, brand_id, model_id, validated.model, item.source(), session, request_id,
                f"{scoped_brand or 'global'}:{key}:{index}",
                page=validated.draft if generate_qr else None, template=template, max_bytes=max_bytes,
            )
            model_ids[model_key] = record["model_id"]
            created_qrs += int(generate_qr)
        if scoped_brand is None:
            record["brand_id"] = brand_id
        created.append(record)
    response = {"items": created, "total": len(created)}
    if generate_qr is not None:
        response["created_qrs"] = created_qrs
    return response


def require_valid_import(findings: list[dict]) -> None:
    if blocked := [item for item in findings if item["errors"]]:
        raise ApiError(409, "MODEL_IMPORT_INVALID", "所选型号有待修正的资料，请修正后重新导入。", details={"items": blocked})


def import_replay(existing: tuple | None, digest: bytes) -> dict | None:
    if existing is None:
        return None
    stored_digest, stored_response = existing
    if stored_digest != digest:
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此请求标识已用于另一笔操作。")
    return stored_response


@router.post("/models/import", status_code=201)
async def post_global_model_import(request: Request, session: ModelImporter):
    key = require_idempotency_key(request, "型号 Excel 导入")
    request_key = "model-import-global:" + sha256(key.encode()).hexdigest()
    body = await read_selection(request, GlobalModelImportSelection)
    digest = sha256(b"model-import-global\0" + body.model_dump_json().encode()).digest()
    proposed_ids = sorted({item.brand_id for item in body.items})
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.import")
        await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (
            f"catalog-create:{session.user_id}:{request_key}",
        ))
        existing = await connection.execute("""
            SELECT request_hash, response_data FROM public.catalog_create_requests
            WHERE actor_id = %s AND request_key = %s
        """, (session.user_id, request_key))
        if (replay := import_replay(await existing.fetchone(), digest)) is not None:
            return success(request, replay, status_code=201)

        await connection.execute("""
            SELECT id FROM public.brand_workspaces WHERE id = ANY(%s) ORDER BY id FOR UPDATE
        """, (proposed_ids,))
        brands = await active_import_brands(connection)
        resolved_ids = []
        brand_errors = []
        for item in body.items:
            brand_id, _, error = resolve_import_brand(brands, item.brand_hint, body.fallback_brand_id)
            if brand_id is not None and brand_id != item.brand_id:
                error = "品牌与预检查结果不一致，请重新预检查。"
            resolved_ids.append(None if error else brand_id)
            brand_errors.append(error)
        findings, validated = await validate_import_groups(
            connection, body.items, resolved_ids, brands, generate_qr=body.generate_qr,
        )
        for finding, error in zip(findings, brand_errors, strict=True):
            if error:
                finding["errors"].append(error)
        require_valid_import(findings)

        required = {
            code for index, item in enumerate(body.items)
            for code in validated[index].permissions(item, body.generate_qr)
        }
        await lock_permissions(connection, session, *sorted(required))
        response = await save_import_rows(
            connection, ((item, validated[index]) for index, item in enumerate(body.items)), session,
            request.state.request_id, key, body.generate_qr,
            max_bytes=request.app.state.settings.max_attachment_bytes,
        )
        await store_catalog_create_request(connection, session.user_id, proposed_ids[0], request_key, digest, response)
    return success(request, response, status_code=201)


@router.post(PATH, status_code=201)
async def post_model_import(request: Request, brand_id: UUID, session: ModelImporter):
    key = require_idempotency_key(request, "型号 Excel 导入")
    body = await read_selection(request, ModelImportSelection)
    digest = sha256(b"model-import\0" + body.model_dump_json().encode()).digest()
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.import")
        existing = await lock_catalog_create_request(connection, session.user_id, brand_id, key)
        if (replay := import_replay(existing, digest)) is not None:
            return success(request, replay, status_code=201)

        locked = await connection.execute("""
            SELECT status FROM public.brand_workspaces WHERE id = %s AND deleted_at IS NULL FOR UPDATE
        """, (brand_id,))
        brand = await locked.fetchone()
        if brand is None:
            raise brand_not_found()
        if brand[0] != "active":
            raise ApiError(409, "STATE_CONFLICT", "已归档的品牌资料只读。")
        template = await selected_import_template(connection, brand_id, body)
        findings, valid = await validate_items(
            connection, brand_id, body.items, template["product_template_id"] if template else None,
            generate_qr=body.generate_qr,
        )
        require_valid_import(findings)
        required = {
            code for item, validated in zip(body.items, valid, strict=True)
            for code in validated.permissions(item, body.generate_qr)
        }
        await lock_permissions(connection, session, *sorted(required))
        response = await save_import_rows(
            connection, zip(body.items, valid, strict=True), session, request.state.request_id, key, body.generate_qr,
            scoped_brand=brand_id, template=template, max_bytes=request.app.state.settings.max_attachment_bytes,
        )
        await store_catalog_create_request(connection, session.user_id, brand_id, key, digest, response)
    return success(request, response, status_code=201)
