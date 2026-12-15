from app.modules.files.management import change_trash_state
from app.errors import ApiError
from app.modules.catalog.batch_deletion import DeleteTestBatch, delete_test_batch, preview_test_batch_deletion
from app.modules.catalog.brand_domain_routes import (
    DomainCreate, DomainPatch, check_editable_domain, create_binding, lock_active_brand, read_domain, update_binding,
)
from app.modules.catalog.brand_support import match_version
from app.modules.catalog.brands import find_brand
from app.modules.catalog.model_deletion import delete_model


def brand_values(brand):
    return {key: brand[key] for key in ("code", "internal_name", "description", "status")}


async def active_domain(connection, brand_id):
    cursor = await connection.execute("""
        SELECT host FROM public.brand_domains WHERE brand_id = %s AND active_for_new_routes
    """, (brand_id,))
    row = await cursor.fetchone()
    return row[0] if row else None


async def snapshot(connection, brand_id, kind, target_id):
    if kind in ("file", "file_version"):
        cursor = await connection.execute("""
            SELECT f.id, f.display_name, f.owner_brand_id, f.lock_version, v.version_no
            FROM public.library_files f LEFT JOIN public.file_versions v ON v.file_id = f.id AND v.id = %s
            WHERE f.trashed_at IS NULL AND ((%s AND f.id = %s) OR
                (NOT %s AND v.id IS NOT NULL AND v.trashed_at IS NULL AND v.purged_at IS NULL))
        """, (target_id, kind == "file", target_id, kind == "file"))
        row = await cursor.fetchone()
        if not row or row[2] != brand_id:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "文件或版本已不可用。")
        return row[3], {"display_name": row[1], "file_id": str(row[0]), "version_no": row[4]}
    if kind == "domain_update":
        site = await read_domain(connection, target_id, brand_id)
        current = {key: site[key] for key in ("host", "official_site_url", "platform", "active_for_new_routes")}
        current["active_host"] = await active_domain(connection, brand_id)
        return site["version"], current
    if kind == "model":
        cursor = await connection.execute("""
            SELECT lock_version, brand_model, factory_model FROM public.product_models
            WHERE id = %s AND brand_id = %s AND deleted_at IS NULL
        """, (target_id, brand_id))
        row = await cursor.fetchone()
        if not row:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "型号不存在。")
        return row[0], {"brand_model": row[1], "factory_model": row[2]}
    if kind == "batch":
        result = await preview_test_batch_deletion(connection, brand_id, target_id)
        return result["version"], result["batch"]
    brand = await find_brand(connection, brand_id)
    return brand["version"], brand_values(brand)


async def prepare_target(connection, body, brand):
    kind = getattr(body, "target_kind", None)
    target_id = getattr(body, "target_id", None)
    if body.request_type == "brand_create":
        return ("new-brand:" + body.brand.code.lower(), body.brand.internal_name, None, {}, body.brand.model_dump())
    if kind == "domain_create":
        return ("new-domain:" + body.binding.host, body.binding.host, brand["version"], {},
                body.binding.model_dump())
    if kind:
        version, current = await snapshot(connection, body.brand_id, kind, target_id)
        match_version(body.target_version, version)
        if kind == "domain_update":
            check_editable_domain(await read_domain(connection, target_id, body.brand_id), version)
            return (f"domain:{target_id}", current["host"], version, current,
                    body.binding.model_dump(exclude_unset=True))
        if kind in ("file", "file_version"):
            return "file:" + current["file_id"], current["display_name"][:200], version, current, {"status": "trashed"}
        label = current.get("batch_code") or current["brand_model"]
        return f"{kind}:{target_id}", label, version, current, {"status": "deleted"}
    if body.request_type in ("brand_update", "brand_delete"):
        if body.target_version is not None:
            match_version(body.target_version, brand["version"])
        changes = body.changes.model_dump(exclude_unset=True) if body.request_type == "brand_update" else {"status": "archived"}
        return f"brand:{body.brand_id}", brand["internal_name"], brand["version"], brand_values(brand), changes
    current = {"description": body.current_description} if body.current_description else {}
    name = body.target_label.strip().lower()
    return (f"{body.request_type}:{body.brand_id or ''}:{name}", body.target_label,
            brand["version"] if brand else None, current, {"description": body.proposed_description})


async def apply_target(connection, record, session, request_id):
    kind = record["target_kind"]
    brand = record["brand_id"]
    target = record["target_id"]
    expected = record["target_version"]
    data = record["proposed_values"]
    if brand:
        await lock_active_brand(connection, brand)
    version, current = await snapshot(connection, brand, kind, target)
    match_version(expected, version)
    if kind == "domain_create":
        await create_binding(connection, brand, DomainCreate(**data), session, request_id)
    elif kind == "domain_update":
        if "active_for_new_routes" in data and current["active_host"] != record["current_values"]["active_host"]:
            raise ApiError(409, "DOMAIN_SWITCH_CONFLICT", "新发码域名已变更，请按最新状态重新申请。")
        await update_binding(connection, brand, target, DomainPatch(**data), expected, session, request_id)
    elif kind in ("file", "file_version"):
        await change_trash_state(connection, current["file_id"], expected, session, request_id,
                                 restore=False, version_id=target if kind == "file_version" else None)
    elif kind == "model":
        blocker = await delete_model(connection, brand, target, expected, session, request_id)
        if blocker:
            raise blocker
    elif kind == "batch":
        body = DeleteTestBatch(confirm_delete=True, reason=record["reason"])
        blocker = await delete_test_batch(connection, brand, target, body, expected, str(record["id"]), session, request_id)
        if blocker:
            raise blocker
    else:
        raise ApiError(409, "STATE_CONFLICT", "无法执行该类型的操作。")
    return brand
