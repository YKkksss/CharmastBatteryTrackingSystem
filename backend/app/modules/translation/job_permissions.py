from uuid import UUID

from app.errors import ApiError
from app.modules.auth.permissions import effective_permissions
from app.modules.translation.engine import active_job, source_digest


TRANSLATION_OPERATIONS = {"qr": "model.qr.edit", "template": "brand.draft.edit"}


class TranslationJobRejected(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class TranslationJobObsolete(RuntimeError):
    pass


async def require_actor(connection, actor_id: UUID, permission: str, *, lock: bool) -> None:
    lock_clause = "FOR SHARE" if lock else ""
    cursor = await connection.execute(f"""
        SELECT role, operation_permissions, page_permissions FROM public.app_users
        WHERE id = %s AND status = 'active' {lock_clause}
    """, (actor_id,))
    account = await cursor.fetchone()
    if account is None:
        raise TranslationJobRejected("translation_permission_revoked")
    if permission not in effective_permissions(*account):
        raise TranslationJobRejected("translation_permission_revoked")


async def qr_source(connection, subject_id: UUID, *, lock: bool) -> tuple[str, dict[str, str]]:
    from app.modules.catalog.entry_repository import MODEL, fetch_entry, read_brand_status
    from app.modules.catalog.model_qr_repository import check_withdrawal_idle, one_qr
    from app.modules.catalog.model_qr_routes import check_not_pending, qr_translation_page
    from app.modules.catalog.scan_translation import source_units

    cursor = await connection.execute("""
        SELECT brand_id, model_id FROM public.model_qr_codes WHERE id = %s AND deleted_at IS NULL
    """, (subject_id,))
    target = await cursor.fetchone()
    if target is None:
        raise TranslationJobRejected("translation_target_unavailable")
    brand_id, model_id = target
    if await read_brand_status(connection, brand_id, write=lock) != "active":
        raise TranslationJobRejected("translation_target_unavailable")
    model = await fetch_entry(connection, MODEL, brand_id, model_id, locked=lock)
    if model["status"] != "active":
        raise TranslationJobRejected("translation_target_unavailable")
    row = await one_qr(connection, brand_id, model_id, subject_id, locked=lock)
    check_not_pending(row)
    check_withdrawal_idle(row)
    page = await qr_translation_page(connection, brand_id, model, row)
    return page["locale"], source_units(page)


async def template_source(connection, subject_id: UUID, *, lock: bool) -> tuple[str, dict[str, str]]:
    from app.modules.catalog.named_scan_templates import ensure_review_not_pending, lock_brand_templates, named_template
    from app.modules.catalog.scan_template_routes import template_source as project_source

    cursor = await connection.execute("""
        SELECT brand_id FROM public.named_brand_scan_templates WHERE id = %s AND archived_at IS NULL LIMIT 2
    """, (subject_id,))
    targets = await cursor.fetchall()
    if len(targets) != 1:
        raise TranslationJobRejected("translation_target_unavailable")
    brand_id = targets[0][0]
    if lock:
        await lock_brand_templates(connection, brand_id)
    row = await named_template(connection, brand_id, subject_id)
    ensure_review_not_pending(row)
    if row["brand_status"] != "active" or row["is_archived"] or row["draft"] is None:
        raise TranslationJobRejected("translation_target_unavailable")
    return project_source(row)


async def validate_translation_job(connection, scope: str, subject_id: UUID, locale: str, digest: str, job_id: UUID,
                                   actor_id: UUID, *, lock: bool = False) -> None:
    from app.modules.catalog.scan_translation import unit_options

    if not await active_job(connection, scope, subject_id, locale, digest, job_id):
        raise TranslationJobObsolete()
    permission = TRANSLATION_OPERATIONS.get(scope)
    if permission is None:
        raise TranslationJobRejected("translation_target_unavailable")
    await require_actor(connection, actor_id, permission, lock=lock)
    read_source = qr_source if scope == "qr" else template_source
    try:
        source_locale, units = await read_source(connection, subject_id, lock=lock)
    except ApiError as error:
        if error.status_code in {404, 409}:
            raise TranslationJobRejected("translation_target_unavailable") from error
        raise
    if source_digest(source_locale, units, **unit_options(source_locale, units)) != digest:
        raise TranslationJobObsolete()
    if lock and not await active_job(connection, scope, subject_id, locale, digest, job_id, lock=True):
        raise TranslationJobObsolete()
