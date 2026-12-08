import json
from collections import defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
from unicodedata import category
from uuid import UUID

from pydantic import ValidationError

from app.modules.catalog.bulk_schemas import BULK_SCHEMA_VERSION, BulkRowFields
from app.modules.catalog.entry_content import adopted_source
from app.modules.catalog.entry_schemas import BatchCreate


FIELD_MESSAGES = {
    "model_id": "请选择有效的型号。",
    "variant_id": "请选择有效的型号颜色。",
    "model_key": "型号标识须为 1–120 位英文、数字、点、下划线或连字符，并以英文或数字开头。",
    "color_key": "颜色标识须为 1–120 位英文、数字、点、下划线或连字符，并以英文或数字开头。",
    "manufacture_month": "制造月份须为有效的 YYYY-MM 格式。",
    "batch_code": "批号须为 1–120 字符的文本，且首尾无空格、不含控制字符。",
    "usage_class": "批次用途请选择测试或生产。",
    "owner_id": "请选择有效的负责人，或将负责人留空。",
}


def calculate_digest(payload) -> str:
    canonical = json.dumps(payload, ensure_ascii=True, allow_nan=True, sort_keys=True, separators=(",", ":"))
    return sha256(canonical.encode("ascii")).hexdigest()


@dataclass(slots=True)
class CheckedRow:
    source_row: int
    batch_code: str | None = None
    model_name: str | None = None
    color_name: str | None = None
    model_id: UUID | None = None
    variant_id: UUID | None = None
    model_version: int | None = None
    variant_version: int | None = None
    source_revision_id: UUID | None = None
    existing_batch_id: UUID | None = None
    outcome: str = "valid"
    payload: dict = field(default_factory=dict)
    issues: list[dict] = field(default_factory=list)
    create_body: BatchCreate | None = None
    identity: tuple | None = None

    def record_issue(self, field_name: str, code: str, message: str, *, outcome: str = "invalid") -> None:
        self.outcome = outcome
        self.issues.append({"field": field_name, "code": code, "message": message})

    def evidence(self) -> dict:
        return {
            "source_row": self.source_row,
            "payload": self.payload,
            "model_id": str(self.model_id),
            "model_version": self.model_version,
            "variant_id": str(self.variant_id) if self.variant_id is not None else None,
            "variant_version": self.variant_version,
            "source_revision_id": str(self.source_revision_id),
            "existing_batch_id": str(self.existing_batch_id),
            "outcome": self.outcome,
            "issues": self.issues,
        }


def visible_batch_code(value) -> str | None:
    if not isinstance(value, str):
        return None
    return "".join(character for character in value[:120] if category(character) not in {"Cc", "Cs"})


async def resolve_model_and_color(connection, brand_id: UUID, fields: BulkRowFields, *, locked: bool):
    if fields.variant_id is not None:
        lock = "FOR SHARE OF v, m" if locked else ""
        result = await connection.execute(f"""
            SELECT m.id, m.model_key, m.brand_model, m.status, m.lock_version,
                   v.id, v.color_key, v.color_name, v.status, v.lock_version
            FROM public.model_variants AS v
            JOIN public.product_models AS m ON m.brand_id = v.brand_id AND m.id = v.model_id
            WHERE v.brand_id = %s AND v.id = %s AND m.deleted_at IS NULL
            {lock}
        """, (brand_id, fields.variant_id))
        return await result.fetchone()

    selection = "m.id = %s" if fields.model_id is not None else "m.model_key = %s"
    identifier = fields.model_id if fields.model_id is not None else fields.model_key
    model_lock = "FOR SHARE OF m" if locked else ""
    color_lock = "FOR SHARE" if locked else ""
    result = await connection.execute(f"""
        SELECT m.id, m.model_key, m.brand_model, m.status, m.lock_version,
               v.id, v.color_key, v.color_name, v.status, v.lock_version
        FROM public.product_models AS m
        LEFT JOIN LATERAL (
            SELECT id, color_key, color_name, status, lock_version FROM public.model_variants
            WHERE brand_id = m.brand_id AND model_id = m.id AND color_key = %s
            {color_lock}
        ) AS v ON TRUE
        WHERE m.brand_id = %s AND {selection} AND m.deleted_at IS NULL
        {model_lock}
    """, (fields.color_key, brand_id, identifier))
    return await result.fetchone()


async def validate_row(connection, brand_id: UUID, raw: dict, *, locked: bool) -> CheckedRow:
    row = CheckedRow(raw["row_no"], batch_code=visible_batch_code(raw.get("batch_code")))
    values = {key: value for key, value in raw.items() if key in BulkRowFields.model_fields}
    if len(values) != len(raw) - 1:
        row.record_issue("row", "UNEXPECTED_FIELD", "该行包含模板以外的字段。")
    try:
        fields = BulkRowFields.model_validate(values)
    except ValidationError as exc:
        for issue in exc.errors(include_url=False, include_context=False, include_input=False):
            field_name = issue["loc"][0]
            row.record_issue(field_name, "INVALID_FIELD", FIELD_MESSAGES[field_name])
        return row
    if row.issues:
        return row

    row.payload = fields.model_dump(mode="json", exclude_none=True)
    if fields.variant_id is None and fields.model_id is None and fields.model_key is None:
        row.record_issue("model_id", "MODEL_REQUIRED", "请选择型号或提供型号标识。")
        return row

    related = await resolve_model_and_color(connection, brand_id, fields, locked=locked)
    if related is None:
        if fields.variant_id is not None:
            row.record_issue("variant_id", "VARIANT_NOT_FOUND", "当前品牌下没有对应的型号颜色。")
        else:
            issue_field = "model_id" if fields.model_id is not None else "model_key"
            row.record_issue(issue_field, "MODEL_NOT_FOUND", "当前品牌下没有对应的型号。")
        return row

    model_id, model_key, model_name, model_status, model_version, variant_id, color_key, color_name, variant_status, variant_version = related
    row.model_id, row.model_name, row.model_version = model_id, model_name, model_version
    row.variant_id, row.color_name, row.variant_version = variant_id, color_name, variant_version
    if fields.model_id not in {None, model_id}:
        row.record_issue("model_id", "MODEL_MISMATCH", "所选颜色不属于指定的型号。")
    if fields.model_key not in {None, model_key}:
        row.record_issue("model_key", "MODEL_MISMATCH", "所选颜色不属于指定的型号标识。")
    if fields.color_key is not None and variant_id is None:
        row.record_issue("color_key", "VARIANT_NOT_FOUND", "该型号下没有对应的颜色。")
    elif fields.color_key not in {None, color_key}:
        row.record_issue("color_key", "VARIANT_MISMATCH", "所选颜色和颜色标识不匹配。")
    if model_status != "active" or (variant_id is not None and variant_status != "active"):
        row.record_issue("variant_id", "VARIANT_NOT_ACTIVE", "已归档的型号或颜色不能建立新批次。")
    if fields.owner_id is not None:
        lock = "FOR SHARE" if locked else ""
        owner = await connection.execute(
            f"SELECT id FROM public.app_users WHERE id = %s AND status = 'active' {lock}", (fields.owner_id,),
        )
        if await owner.fetchone() is None:
            row.record_issue("owner_id", "OWNER_NOT_ACTIVE", "负责人必须是有效员工。")
    if row.issues:
        return row

    identity = (brand_id, model_id, fields.batch_code)
    row.identity = identity
    existing = await connection.execute("""
        SELECT id FROM public.production_batches
        WHERE brand_id = %s AND model_id = %s AND normalized_batch_code = %s AND status <> 'deleted_test'
        ORDER BY id LIMIT 1
    """, identity)
    duplicate = await existing.fetchone()
    if duplicate is not None:
        row.existing_batch_id = duplicate[0]
        row.record_issue("batch_code", "BATCH_DUPLICATE", "该型号已登记相同批号。", outcome="duplicate")
        return row

    if locked:
        await connection.execute("""
            SELECT id FROM public.content_subjects
            WHERE brand_id = %s AND (model_id = %s OR variant_id = %s)
            ORDER BY id FOR SHARE
        """, (brand_id, model_id, variant_id))
    source = await adopted_source(connection, brand_id, model_id, variant_id)
    row.source_revision_id = source["id"] if source else None
    row.create_body = BatchCreate(
        model_id=model_id, variant_id=variant_id, manufacture_month=fields.manufacture_month, batch_code=fields.batch_code,
        usage_class=fields.usage_class, owner_id=fields.owner_id, expected_source_revision_id=row.source_revision_id,
    )
    return row


async def check_rows(connection, brand_id: UUID, raw_rows: list[dict], *, locked: bool = False):
    lock = "FOR SHARE" if locked else ""
    template = await connection.execute(f"""
        SELECT effective_revision_id FROM public.content_subjects
        WHERE brand_id = %s AND subject_kind = 'brand_template' {lock}
    """, (brand_id,))
    template_revision = await template.fetchone()
    rows = []
    collisions = defaultdict(list)
    for raw in sorted(raw_rows, key=lambda item: item["row_no"]):
        row = await validate_row(connection, brand_id, raw, locked=locked)
        rows.append(row)
        if row.identity is not None:
            collisions[row.identity].append(row)

    for group in collisions.values():
        if len(group) > 1:
            for row in group:
                row.record_issue("batch_code", "DUPLICATE_IN_FORM", "这次录入中有相同的型号和批号。", outcome="duplicate")

    digest = calculate_digest({
        "brand_id": str(brand_id), "schema_version": BULK_SCHEMA_VERSION,
        "template_revision": str(template_revision and template_revision[0]),
        "rows": [row.evidence() for row in rows],
    })
    return rows, digest
