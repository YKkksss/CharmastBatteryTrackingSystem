from uuid import UUID, uuid4

from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from segno import DataOverflowError

from app.errors import ApiError
from app.modules.auth.permissions import is_admin
from app.modules.catalog.batch_attachments import BatchAttachment, attachment_fields, list_revision_refs, resolve_refs
from app.modules.catalog.brand_profiles import load_profile
from app.modules.catalog.entry_repository import add_search, page_result, resource_not_found
from app.modules.catalog.identity import production_host
from app.modules.catalog.product_content import apply_form, content_image_slots, file_section, form_from_document, visible_files
from app.modules.catalog.product_templates import ContentEdit, model_content_row, model_content_source
from app.modules.catalog.qr_images import QrDecodeError, verify_generated_qr
from app.modules.catalog.qr_links import MODEL_QR_PRECOMPUTE_JOB
from app.modules.catalog.scan_layout import initial_scan_document, page_layout
from app.modules.catalog.scan_templates import active_scan_template, scan_template_revision
from app.modules.catalog.scan_title_inheritance import effective_scan_layout, model_scan_layout


QR_PUBLIC_FIELDS = """
    q.id, q.qr_name, q.brand_id, q.model_id, q.url, q.token, q.created_at, q.published_at, q.published_version, q.template_revision_id,
    q.requested_quantity, q.po_number, q.sn_code, q.basic_version, q.created_by,
    p.version, j.state AS job_state, j.kind AS job_kind, j.last_error, w.code AS brand_code,
    CASE WHEN j.kind = 'model_qr.publish' AND j.state = 'failed'
        AND j.payload->>'qr_id' = q.id::text AND j.payload #>> '{approved,public_url}' = q.url
        AND j.payload->>'formal_review' = 'true' AND NOT (j.payload ? 'rollback')
        AND r.status = 'approved' AND r.page_version::text = j.payload->>'version'
        AND r.decided_by::text = j.payload->>'confirmed_by'
        AND (j.payload->>'review_id' = r.id::text OR (
            NOT (j.payload ? 'review_id') AND j.payload->'approved' = r.snapshot->'approved'
        ))
        THEN j.id END AS retryable_publication_job_id,
    w.internal_name AS brand_name, m.brand_model AS model_name,
    COALESCE(creator.display_name, creator.username) AS created_by_name,
    e.state AS export_status, q.last_verified_at, q.first_downloaded_at, q.generation_verification,
    r.id AS review_id, r.status AS review_status, r.participants, r.reason AS review_reason,
    r.submitted_by AS review_submitted_by,
    withdrawal.id AS withdrawal_review_id, withdrawal.status AS withdrawal_review_status,
    withdrawal.submitted_by AS withdrawal_submitted_by, withdrawal.reason AS withdrawal_review_reason
"""
QR_JOINS = """
    FROM public.model_qr_codes q
    JOIN public.model_qr_pages p ON p.qr_id = q.id
    JOIN public.brand_workspaces w ON w.id = q.brand_id AND w.deleted_at IS NULL
    JOIN public.product_models m ON m.brand_id = q.brand_id AND m.id = q.model_id AND m.deleted_at IS NULL
    LEFT JOIN public.app_users creator ON creator.id = q.created_by
    LEFT JOIN public.background_jobs j ON j.id = q.job_id
    LEFT JOIN public.background_jobs e ON e.id = q.export_job_id
    LEFT JOIN LATERAL (
        SELECT id, status, participants, reason, page_version, submitted_by, decided_by, snapshot FROM public.model_qr_reviews
        WHERE qr_id = q.id ORDER BY submitted_at DESC, id DESC LIMIT 1
    ) r ON true
    LEFT JOIN LATERAL (
        SELECT id, status, submitted_by, reason FROM public.model_qr_withdrawal_reviews
        WHERE qr_id = q.id ORDER BY submitted_at DESC, id DESC LIMIT 1
    ) withdrawal ON true
"""
QR_ROWS = f"""
    SELECT {QR_PUBLIC_FIELDS}, q.domain_id, q.host, q.path, q.deleted_at, q.job_id,
           q.published_release_id, p.source_data, p.source_locale, p.updated_by, p.layout
    {QR_JOINS}
    WHERE q.brand_id = %s AND q.model_id = %s AND q.deleted_at IS NULL
"""

TITLE_KEYS = ("h1", "title")


def qr_title_values(layout: dict) -> dict:
    return {key: layout[key] for key in TITLE_KEYS if layout.get(key)}


async def qr_title_settings(connection, brand_id: UUID, row: dict) -> tuple[dict, dict]:
    document = row["source_data"]
    if "scan_title_defaults" in document:
        return document["scan_title_defaults"], document["scan_title_overrides"]
    inherited = {}
    if row["template_revision_id"]:
        revision = await scan_template_revision(connection, brand_id, row["template_revision_id"])
        inherited = qr_title_values(revision["layout"])
    return inherited, qr_title_values(row["layout"])


async def resolve_qr_titles(
    connection, brand_id: UUID, row: dict, layout: dict | None, overrides: dict | None,
) -> tuple[dict, dict | None]:
    if layout is None and overrides is None:
        return row["layout"], None
    inherited, saved = await qr_title_settings(connection, brand_id, row)
    layout = row["layout"] if layout is None else layout
    if overrides is None:
        if qr_title_values(layout) == qr_title_values(row["layout"]):
            return layout, None
        overrides = {
            key: layout[key] for key in TITLE_KEYS
            if layout.get(key) and (key in saved or layout.get(key) != row["layout"].get(key))
        }
    settings = {"scan_title_defaults": inherited, "scan_title_overrides": qr_title_values(overrides)}
    titles = {**inherited, **settings["scan_title_overrides"]}
    return {**{key: value for key, value in layout.items() if key not in TITLE_KEYS}, **titles}, settings


def qr_protection_reasons(row: dict) -> list[str]:
    return [reason for reason, timestamp in (
        ("published", row["published_at"]),
        ("exported", row["last_verified_at"]),
        ("downloaded", row["first_downloaded_at"]),
    ) if timestamp is not None]


def check_withdrawal_idle(row: dict) -> None:
    if row["withdrawal_review_status"] == "pending" or (
        row["job_kind"] == "model_qr.withdraw" and row["job_state"] in {"queued", "running"}
    ):
        raise ApiError(409, "MODEL_QR_WITHDRAWAL_IN_PROGRESS", "当前二维码正在审核撤下或执行撤下。")


def can_cancel_review(row: dict, session) -> bool:
    return row["review_status"] == "pending" and (
        is_admin(session.role) or (
            session.user_id == row["review_submitted_by"] and "model.qr.submit" in session.permissions
        )
    )


def qr_view(row: dict, session, review_required: bool) -> dict:
    administrator = is_admin(session.role)
    reviewer = administrator and "page.reviews" in session.pages
    pending = row["job_state"] in {"queued", "running"}
    withdrawal_status = row["job_state"] if row["job_kind"] == "model_qr.withdraw" else None
    withdrawal_required = bool(qr_protection_reasons(row))
    return {
        **{key: row[key] for key in (
            "id", "url", "token", "version", "created_at", "published_at", "brand_id", "model_id",
            "brand_code", "brand_name", "model_name", "export_status", "last_verified_at", "template_revision_id",
            "created_by", "created_by_name",
            "generation_verification", "qr_name", "requested_quantity", "po_number", "sn_code", "basic_version",
            "withdrawal_review_id", "withdrawal_review_status", "withdrawal_review_reason",
        )},
        "status": "publishing" if pending else (
            "failed" if row["job_state"] == "failed" else "published" if row["published_at"] else "draft"
        ),
        "unpublished_changes": row["version"] != row["published_version"],
        "error": row["last_error"] if row["job_state"] == "failed" else None,
        "review_required": review_required, "review_id": row["review_id"], "review_status": row["review_status"],
        "review_reason": row["review_reason"],
        "can_cancel_review": can_cancel_review(row, session),
        "withdrawal_required": withdrawal_required,
        "withdrawal_can_request": (
            (withdrawal_required or not administrator) and not pending
            and row["review_status"] != "pending" and row["withdrawal_review_status"] != "pending"
            and row["export_status"] not in {"queued", "running"}
        ),
        "withdrawal_can_decide": (
            reviewer and row["withdrawal_review_status"] == "pending"
            and session.user_id != row["withdrawal_submitted_by"]
        ),
        "withdrawal_job_status": withdrawal_status,
        "withdrawal_job_error": row["last_error"] if withdrawal_status == "failed" else None,
        "retry_publication_job_id": (row["retryable_publication_job_id"]
                                     if administrator and row.get("withdrawal_review_status") != "pending" else None),
        "can_decide": (review_required and reviewer and row["review_status"] == "pending"
                       and str(session.user_id) not in {str(user_id) for user_id in row["participants"]}),
    }


async def one_qr(connection, brand_id: UUID, model_id: UUID, qr_id: UUID, *, locked: bool = False) -> dict:
    if locked:
        result = await connection.execute("""
            SELECT id FROM public.model_qr_codes
            WHERE brand_id = %s AND model_id = %s AND id = %s AND deleted_at IS NULL FOR UPDATE
        """, (brand_id, model_id, qr_id))
        if await result.fetchone() is None:
            raise resource_not_found()
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"{QR_ROWS} AND q.id = %s", (brand_id, model_id, qr_id))
        row = await cursor.fetchone()
    if row is None:
        raise resource_not_found()
    return row


async def qr_list(
    connection, query, session, review_required: bool, brand_id: UUID | None = None, model_id: UUID | None = None,
) -> dict:
    filters = ["q.deleted_at IS NULL"]
    params = []
    for column, value in (("q.brand_id", brand_id), ("q.model_id", model_id)):
        if value is not None:
            filters.append(f"{column} = %s")
            params.append(value)
    add_search(filters, params, ("w.internal_name", "m.brand_model", "q.qr_name", "q.po_number", "q.sn_code", "q.url", "q.token"), query.q)
    selection = f"SELECT {QR_PUBLIC_FIELDS}, m.factory_model {QR_JOINS} WHERE {' AND '.join(filters)}"
    page = await page_result(connection, selection, "created_at DESC, id", params, query)
    items = [
        {**qr_view(row, session, review_required), "factory_model": row["factory_model"]}
        for row in page["items"]
    ]
    return {**page, "items": items}


async def qr_model_options(connection, query, brand_id=None) -> dict:
    filters = ["m.deleted_at IS NULL", "w.deleted_at IS NULL", "w.status = 'active'"]
    params = []
    if brand_id is not None:
        filters.append("m.brand_id = %s")
        params.append(brand_id)
    add_search(filters, params, ("w.internal_name", "m.brand_model"), query.q)
    selection = """
        SELECT m.id, m.brand_id, m.brand_model, m.factory_model, w.code AS brand_code, w.internal_name AS brand_name
        FROM public.product_models m
        JOIN public.brand_workspaces w ON w.id = m.brand_id
        WHERE """ + " AND ".join(filters)
    return await page_result(connection, selection, "brand_name, brand_model, id", params, query)


async def read_qr_domain(connection, brand_id: UUID, *, locked: bool = False) -> tuple | None:
    lock = " FOR SHARE" if locked else ""
    result = await connection.execute(f"""
        SELECT id, host FROM public.brand_domains
        WHERE brand_id = %s
          AND (state = 'pending' OR
               (state = 'verified' AND tls_expires_at > clock_timestamp()))
        ORDER BY active_for_new_routes DESC, created_at, id LIMIT 1{lock}
    """, (brand_id,))
    return await result.fetchone()


def missing_template_files(defaults, existing):
    slots = {str(item["slot_key"]) for item in existing}
    versions = {(file_section(item), str(item.get("file_version_id"))) for item in existing}
    has_declaration = any(item.get("role") == "declaration" for item in existing)
    return [BatchAttachment.model_validate(attachment_fields(item)) for item in defaults
            if str(item["slot_key"]) not in slots
            and (file_section(item), str(item["file_version_id"])) not in versions
            and not (item["role"] == "declaration" and has_declaration)]


async def inherit_template_files(connection, brand_id, layout, existing, max_bytes=None):
    defaults = layout.get("default_attachments") or []
    if not defaults:
        return existing
    selected = missing_template_files(defaults, existing)
    if len(existing) + len(selected) > 100:
        raise ApiError(422, "ATTACHMENT_LIMIT", "合并品牌模板后附件超过 100 个，请减少附件。")
    if existing and max_bytes is not None:
        hydrated = await page_files(connection, brand_id, {"attachments": existing})
        max_bytes -= sum(item.get("byte_size", 0) for item in hydrated)
    resolved = await resolve_refs(connection, brand_id, selected, [], max_bytes=max_bytes)
    for index, item in enumerate(resolved, len(existing)):
        item["sort_order"] = index
    return [*existing, *resolved]


async def allocate_name(connection, model_id, name=None, exclude=None):
    await connection.execute("SELECT id FROM public.product_models WHERE id = %s FOR UPDATE", (model_id,))
    if name:
        result = await connection.execute("""
            SELECT 1 FROM public.model_qr_codes WHERE model_id = %s AND deleted_at IS NULL
                AND lower(qr_name) = lower(%s) AND id IS DISTINCT FROM %s
        """, (model_id, name, exclude))
        if await result.fetchone():
            raise ApiError(409, "MODEL_QR_NAME_EXISTS", "该型号下已有相同的二维码标识，请更换。")
        return name
    result = await connection.execute("""
        SELECT qr_name FROM public.model_qr_codes WHERE model_id = %s AND deleted_at IS NULL
    """, (model_id,))
    names = {row[0] for row in await result.fetchall()}
    return next(f"二维码 {i}" for i in range(1, len(names) + 2) if f"二维码 {i}" not in names)


async def initial_qr_page(connection, brand_id, model, imported_page, template, max_bytes, brand_only):
    model_id = model["id"]
    template_revision_id, scan_layout = await active_scan_template(connection, brand_id)
    if not brand_only:
        model_draft = await model_content_row(connection, brand_id, model_id)
        scan_layout = effective_scan_layout(scan_layout, model_scan_layout(model_draft["source_data"]))
    if brand_only:
        brand = await load_profile(connection, brand_id)
        source = {**brand, "id": brand["revision_id"]}
    elif imported_page is None:
        source, kind = await model_content_source(connection, brand_id, model, model_draft)
        if kind == "model" and not any(source["source_data"].get(key) for key in ("blocks", "fields", "attachments", "product_content")):
            brand = await load_profile(connection, brand_id)
            source = {**brand, "id": brand["revision_id"]}
    elif template is not None:
        source = template
    else:
        brand = await load_profile(connection, brand_id)
        source = {**brand, "id": brand["revision_id"]}
    page = source["source_data"]
    locale = source["source_locale"]
    if imported_page is not None and (
        imported_page.basic_info.values_for_draft() or imported_page.content.sections or imported_page.content.custom_sections
    ):
        page = apply_form(page, imported_page)
        locale = imported_page.locale
    attachments = await list_revision_refs(connection, brand_id, source["id"])
    attachments = await inherit_template_files(connection, brand_id, scan_layout, attachments, max_bytes)
    document = {
        **initial_scan_document(page, scan_layout, locale), "attachments": jsonable_encoder(attachments),
        "scan_title_defaults": qr_title_values(scan_layout), "scan_title_overrides": {},
    }
    return template_revision_id, document, locale, page_layout(scan_layout)


async def existing_qr(connection, brand_id: UUID, model_id: UUID, user_id: UUID, key: str, request_hash: bytes | None):
    result = await connection.execute("""
        SELECT id, deleted_at, request_hash FROM public.model_qr_codes
        WHERE brand_id = %s AND model_id = %s AND created_by = %s AND request_key = %s
    """, (brand_id, model_id, user_id, key))
    if old := await result.fetchone():
        if old[1] is not None:
            raise ApiError(409, "MODEL_QR_DELETED", "该请求对应的二维码已删除，请重新新建。")
        if old[2] is not None and old[2] != request_hash:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此幂等键已用于另一笔二维码创建请求。")
        return await one_qr(connection, brand_id, model_id, old[0])
    return None


async def create_qr(
    connection, brand_id: UUID, model: dict, user_id: UUID, key: str, *,
    imported_page: ContentEdit | None = None, template: dict | None = None, max_bytes: int | None = None,
    name: str | None = None, copied_page: tuple | None = None, request_hash: bytes | None = None,
    requested_quantity: int | None = None, po_number: str | None = None, sn_code: str | None = None,
) -> tuple[dict, bool]:
    model_id = UUID(str(model["id"]))
    if old := await existing_qr(connection, brand_id, model_id, user_id, key, request_hash):
        return old, False
    domain = await read_qr_domain(connection, brand_id, locked=True)
    if domain is None or not production_host(domain[1]):
        raise ApiError(409, "PUBLIC_DOMAIN_REQUIRED", "请先为品牌登记正式扫码子域名。")
    domain_id, host = domain
    token = uuid4().hex
    path = f"/battery-info/utopia/m-{model_id.hex}"
    url = f"https://{host}{path}?qr={token}"
    try:
        verification = await run_in_threadpool(verify_generated_qr, url)
    except DataOverflowError:
        raise ApiError(422, "QR_CAPACITY_EXCEEDED", "完整扫码地址超过二维码容量，请核对品牌子域名。") from None
    except QrDecodeError as error:
        raise ApiError(503, "QR_DECODE_FAILED", "二维码图片未通过独立解码，请重新生成。",
                       details={"format": error.file_format}) from None

    qr_name = await allocate_name(connection, model_id, name)
    template_revision_id, document, locale, layout = copied_page or await initial_qr_page(
        connection, brand_id, model, imported_page, template, max_bytes, name is not None,
    )
    result = await connection.execute("""
        INSERT INTO public.model_qr_codes (brand_id, model_id, domain_id, host, path, token, url, created_by,
            request_key, template_revision_id, qr_name, generation_verification,
            request_hash, requested_quantity, po_number, sn_code)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                jsonb_build_object('verified_at', clock_timestamp()) || %s, %s, %s, %s, %s) RETURNING id
    """, (brand_id, model_id, domain_id, host, path, token, url, user_id, key, template_revision_id, qr_name,
          Jsonb(verification), request_hash, requested_quantity, po_number, sn_code))
    qr_id = (await result.fetchone())[0]
    await connection.execute("""
        INSERT INTO public.model_qr_pages (qr_id, source_data, source_locale, updated_by, layout)
        VALUES (%s, %s, %s, %s, %s)
    """, (qr_id, Jsonb(document), locale, user_id, Jsonb(layout)))
    await connection.execute("""
        INSERT INTO public.background_jobs (kind, payload, idempotency_key)
        VALUES (%s, %s, %s)
    """, (MODEL_QR_PRECOMPUTE_JOB, Jsonb({"qr_id": str(qr_id), "url": url}), f"model-qr-precompute:{qr_id}"))
    await connection.execute("NOTIFY pbdmps_jobs")
    return await one_qr(connection, brand_id, model_id, qr_id), True


async def page_files(connection, brand_id: UUID, document: dict) -> list[dict]:
    current = document.get("attachments", [])
    if not current:
        return []
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT g.id AS grant_id, v.id AS file_version_id, v.file_id, v.version_no, v.original_filename,
                   b.media_type, b.byte_size, b.storage_key, encode(b.sha256, 'hex') AS sha256,
                   c.id AS category_id, c.display_name AS category_name,
                   (g.revoked_at IS NULL AND g.revocation_requested_at IS NULL AND v.trashed_at IS NULL
                    AND f.trashed_at IS NULL AND b.state = 'ready') AS available
            FROM public.file_brand_grants g JOIN public.file_versions v ON v.id = g.file_version_id
            JOIN public.library_files f ON f.id = v.file_id JOIN public.file_blobs b ON b.id = v.blob_id
            LEFT JOIN public.file_categories c ON c.id = f.category_id
            WHERE g.brand_id = %s AND g.id = ANY(%s::uuid[]) FOR SHARE OF g, v, f, b
        """, (brand_id, [item["grant_id"] for item in current]))
        available = {(str(row["grant_id"]), str(row["file_version_id"])): row for row in await cursor.fetchall()}
    return [
        {**item, "available": True} if item.get("external_url") else
        {**item, **available.get((str(item["grant_id"]), str(item["file_version_id"])), {"available": False})}
        for item in current
    ]


async def page_view(connection, brand_id: UUID, model: dict, row: dict) -> dict:
    files = await page_files(connection, brand_id, row["source_data"])
    inherited, overrides = await qr_title_settings(connection, brand_id, row)
    return {
        **form_from_document(row["source_data"], row["source_locale"]),
        "revision_id": row["id"], "version": row["version"], "model": model,
        "layout": row["layout"], "template_revision_id": row["template_revision_id"],
        "inherited_layout": inherited, "title_overrides": overrides,
        "attachments": [{key: value for key, value in item.items() if key not in {"storage_key", "sha256", "byte_size"}}
                        for item in files],
    }


async def prepare_page_update(
    connection, brand_id: UUID, row: dict, body: ContentEdit, *,
    max_bytes: int | None = None, layout: dict | None = None, title_overrides: dict | None = None,
    title_defaults: dict | None = None, translations: dict | None = None,
) -> tuple[dict, dict]:
    previous = row["source_data"]
    document = apply_form(previous, body)
    image_slots = content_image_slots(document)
    removed_slots = content_image_slots(previous) - image_slots
    selected = [item for item in body.attachments if str(item.slot_key) not in removed_slots]
    if removed := set(body.content.removed_sections):
        selected = [item for item in selected if str(item.slot_key) in image_slots or file_section({"role": item.role}) not in removed]
    image_refs = {str(item.slot_key) for item in selected if item.role in {"product_image", "symbol"}}
    if image_slots - image_refs:
        raise ApiError(422, "SCAN_IMAGE_REFERENCE_INVALID", "请为扫码页图片选择文件库中的有效图片版本。")
    files = await resolve_refs(connection, brand_id, selected, [], max_bytes=max_bytes)
    if title_defaults is None:
        layout, titles = await resolve_qr_titles(connection, brand_id, row, layout, title_overrides)
    else:
        _, existing_titles = await qr_title_settings(connection, brand_id, row)
        overrides = existing_titles if title_overrides is None else qr_title_values(title_overrides)
        titles = {"scan_title_defaults": title_defaults, "scan_title_overrides": overrides}
        titles_in_use = {**title_defaults, **overrides}
        layout = {**{key: value for key, value in (row["layout"] if layout is None else layout).items()
                     if key not in TITLE_KEYS}, **titles_in_use}
    if translations is not None:
        document["translations"] = translations
    return {**document, "attachments": jsonable_encoder(files), **(titles or {})}, layout


async def update_page(
    connection, brand_id: UUID, row: dict, body: ContentEdit, user_id: UUID, *,
    max_bytes: int | None = None, layout: dict | None = None, title_overrides: dict | None = None,
    title_defaults: dict | None = None, translations: dict | None = None,
) -> bool:
    value, layout = await prepare_page_update(
        connection, brand_id, row, body, max_bytes=max_bytes, layout=layout, title_overrides=title_overrides,
        title_defaults=title_defaults, translations=translations,
    )
    if value == row["source_data"] and body.locale == row["source_locale"] and layout == row["layout"]:
        return False
    await persist_page_update(connection, row["id"], user_id, value, body.locale, layout)
    return True


async def persist_page_update(connection, qr_id: UUID, user_id: UUID, document: dict, locale: str, layout: dict) -> None:
    await connection.execute("""
        UPDATE public.model_qr_pages SET source_data = %s, source_locale = %s, updated_by = %s, layout = %s,
            version = version + 1, updated_at = now() WHERE qr_id = %s
    """, (Jsonb(document), locale, user_id, Jsonb(layout), qr_id))


def page_identity(model: dict) -> dict:
    return {"model": model["brand_model"], "factory_model": model["factory_model"]}


def model_document(document: dict) -> dict:
    content = document.get("product_content") or {}
    return {**document, "product_content": {
        **content, "basic_hidden": list(dict.fromkeys([*content.get("basic_hidden", []), "color", "batch_code", "manufacture_month"])),
    }}


async def queue_model_qr_job(connection, kind: str, payload: dict, *, idempotency_key: str | None = None) -> UUID:
    result = await connection.execute("""
        INSERT INTO public.background_jobs (kind, payload, idempotency_key) VALUES (%s, %s, %s) RETURNING id
    """, (kind, Jsonb(jsonable_encoder(payload)), idempotency_key))
    job_id = (await result.fetchone())[0]
    await connection.execute("NOTIFY pbdmps_jobs")
    return job_id
