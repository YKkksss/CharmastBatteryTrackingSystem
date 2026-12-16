from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app.errors import ApiError
from app.modules.files.quota import capacity
from app.modules.auth.permissions import require_page, require_permission
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.brand_support import (
    brand_connection, require_brand_admin, require_idempotency_key, require_version, version_response,
)
from app.modules.files.delivery import blob_response
from app.modules.files.library import (
    create_library_file, create_library_version, list_categories, list_files, list_versions, read_file, read_version,
)
from app.modules.files.management import (
    add_purge_date, authorize_brand, change_trash_state, create_category, get_grants, purge_file,
    revoke_brand, update_category, update_file,
)
from app.modules.files.references import find_references
from app.modules.files.schemas import (
    CategoryQuery, CreateCategory, CreateFile, CreateVersion, FileQuery, FinishUpload, GrantBrand,
    ReferenceQuery, StartUpload, UpdateCategory, UpdateFile, VersionQuery,
)
from app.modules.files.thumbnails import image_thumbnail
from app.modules.files.uploads import (
    create_upload, find_upload, library_size, queue_verification, receive_upload, storage_unavailable, upload_view,
)
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["文件库"], dependencies=[Depends(require_page("page.files")), Depends(require_staff)])
Uploader = Annotated[StaffSession, Depends(require_permission("file.upload"))]
Admin = Annotated[StaffSession, Depends(require_brand_admin)]
UPLOADS = "/file-upload-sessions"
UPLOAD = f"{UPLOADS}/{{upload_id}}"
FILES = "/files"
FILE = f"{FILES}/{{file_id}}"
VERSIONS = f"{FILE}/versions"
VERSION = f"{VERSIONS}/{{version_id}}"
CATEGORIES = "/file-categories"


@router.post(UPLOADS, status_code=201)
async def post_upload(request: Request, body: StartUpload, session: Uploader):
    key = require_idempotency_key(request, "创建上传会话")
    async with brand_connection(request) as connection, connection.transaction():
        data, created = await create_upload(connection, body, key, session, request.app.state.settings)
    response = success(request, data, status_code=201 if created else 200)
    if created:
        response.headers["Location"] = f'{request.url.path}/{data["id"]}'
    return response


@router.put(f"{UPLOAD}/content", status_code=204)
async def put_upload(request: Request, upload_id: UUID, session: Uploader):
    await receive_upload(request, upload_id, session, request.app.state.settings.file_root)
    return Response(status_code=204)


@router.post(f"{UPLOAD}/complete", status_code=202)
async def post_complete(request: Request, upload_id: UUID, _body: FinishUpload, session: Uploader):
    key = require_idempotency_key(request, "确认文件传输")
    async with brand_connection(request) as connection, connection.transaction():
        data = await queue_verification(connection, upload_id, key, session)
    response = success(request, data, status_code=202)
    response.headers["Location"] = request.url.path.removesuffix("/complete")
    return response


@router.get(UPLOAD)
async def get_upload(request: Request, upload_id: UUID, session: Uploader):
    async with brand_connection(request) as connection:
        row = await find_upload(connection, session.user_id, upload_id)
    return success(request, upload_view(row))


@router.get(FILES)
async def get_files(request: Request, query: Annotated[FileQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_files(connection, query)
    if query.trashed:
        for item in data["items"]:
            add_purge_date(item, request.app.state.settings.file_trash_retention_days)
    return success(request, data)


@router.post(FILES, status_code=201)
async def post_file(request: Request, body: CreateFile, session: Uploader):
    key = require_idempotency_key(request, "文件入库")
    async with brand_connection(request) as connection, connection.transaction():
        data, created = await create_library_file(
            connection, body, key, session, request.app.state.settings, request.state.request_id,
        )
    response = success(request, data, status_code=201 if created else 200)
    if created:
        response.headers["Location"] = f'{request.url.path}/{data["file"]["id"]}'
    return response


@router.get(f"{FILES}/quota")
async def get_file_quota(request: Request):
    settings = request.app.state.settings
    async with brand_connection(request) as connection:
        used = await library_size(connection)
        limit = await capacity(connection, settings)
        reserved = await connection.execute("""
            SELECT COALESCE(sum(declared_byte_size), 0)::bigint FROM public.file_upload_sessions
            WHERE expires_at > CURRENT_TIMESTAMP AND status IN ('pending', 'uploaded', 'verifying', 'ready')
        """)
        reserved_bytes = (await reserved.fetchone())[0]
    return success(request, {
        "max_file_bytes": settings.max_file_bytes, "max_batch_bytes": settings.max_attachment_bytes,
        "capacity_bytes": limit, "used_bytes": used, "reserved_bytes": reserved_bytes,
    })


@router.get(FILE)
async def get_file(request: Request, file_id: UUID):
    async with brand_connection(request) as connection:
        data = await read_file(connection, file_id, include_trash=True)
    return version_response(request, add_purge_date(data, request.app.state.settings.file_trash_retention_days))


@router.patch(FILE)
async def patch_file(request: Request, file_id: UUID, body: UpdateFile, session: Admin):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        data = await update_file(connection, file_id, body, expected, session, request.state.request_id)
    return version_response(request, data)


@router.get(f"{FILE}/references")
async def get_references(request: Request, file_id: UUID, query: Annotated[ReferenceQuery, Query()]):
    async with brand_connection(request) as connection:
        await read_file(connection, file_id, include_trash=True)
        data = await find_references(connection, file_id, query)
    return success(request, data)


@router.get(VERSIONS)
async def get_versions(request: Request, file_id: UUID, query: Annotated[VersionQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_versions(connection, file_id, query)
    if query.trashed:
        for item in data["items"]:
            add_purge_date(item, request.app.state.settings.file_trash_retention_days)
    return success(request, data)


@router.post(VERSIONS, status_code=201)
async def post_version(request: Request, file_id: UUID, body: CreateVersion, session: Admin):
    key = require_idempotency_key(request, "上传新版本")
    async with brand_connection(request) as connection, connection.transaction():
        data, created = await create_library_version(
            connection, file_id, body, key, session, request.app.state.settings, request.state.request_id,
        )
    response = success(request, data, status_code=201 if created else 200)
    if created:
        response.headers["Location"] = f'{request.url.path}/{data["version"]["id"]}'
    return response


@router.get(VERSION)
async def get_version(request: Request, file_id: UUID, version_id: UUID):
    async with brand_connection(request) as connection:
        data, _ = await read_version(connection, file_id, version_id)
    return version_response(request, {**data, "version": data["version_no"]})


@router.api_route(f"{VERSION}/content", methods=["GET", "HEAD"])
async def get_content(
    request: Request, file_id: UUID, version_id: UUID, disposition: Literal["inline", "attachment"] = "inline",
):
    async with brand_connection(request) as connection:
        version, key = await read_version(connection, file_id, version_id)
    return await blob_response(request, request.app.state.settings, key, version, disposition)


@router.get(f"{VERSION}/thumbnail")
async def get_thumbnail(request: Request, file_id: UUID, version_id: UUID):
    async with brand_connection(request) as connection:
        version, key = await read_version(connection, file_id, version_id)
    if not version["media_type"].startswith("image/"):
        raise ApiError(415, "FILE_THUMBNAIL_UNAVAILABLE", "只有图片文件提供缩略图。")
    etag = f'"thumb-160-v1-{version["sha256"]}"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    settings = request.app.state.settings
    try:
        thumbnail = await run_in_threadpool(image_thumbnail, settings.file_root, key, version["byte_size"],
                                            backend=version["storage_backend"], cos=settings.cos)
    except (OSError, ValueError, SyntaxError):
        raise storage_unavailable() from None
    return Response(content=thumbnail, media_type="image/png", headers=headers)


async def trash_action(request: Request, file_id: UUID, session: StaffSession, restore: bool, version_id: UUID | None = None):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        data = await change_trash_state(connection, file_id, expected, session, request.state.request_id,
                                        restore=restore, version_id=version_id)
    return version_response(request, add_purge_date(data, request.app.state.settings.file_trash_retention_days))


@router.delete(FILE)
async def delete_file(request: Request, file_id: UUID, session: Admin):
    return await trash_action(request, file_id, session, False)


@router.post(f"{FILE}/restore")
async def restore_file(request: Request, file_id: UUID, session: Admin):
    return await trash_action(request, file_id, session, True)


@router.delete(VERSION)
async def delete_version(request: Request, file_id: UUID, version_id: UUID, session: Admin):
    return await trash_action(request, file_id, session, False, version_id)


@router.post(f"{VERSION}/restore")
async def restore_version(request: Request, file_id: UUID, version_id: UUID, session: Admin):
    return await trash_action(request, file_id, session, True, version_id)


async def purge_action(request: Request, file_id: UUID, session: StaffSession, version_id: UUID | None = None):
    expected = require_version(request)
    retention_days = request.app.state.settings.file_trash_retention_days
    async with brand_connection(request) as connection, connection.transaction():
        await purge_file(connection, file_id, expected, retention_days, session, request.state.request_id, version_id=version_id)
    return Response(status_code=204)


@router.post(f"{FILE}/purge", status_code=204)
async def post_file_purge(request: Request, file_id: UUID, session: Admin):
    return await purge_action(request, file_id, session)


@router.post(f"{VERSION}/purge", status_code=204)
async def post_version_purge(request: Request, file_id: UUID, version_id: UUID, session: Admin):
    return await purge_action(request, file_id, session, version_id)


@router.get(f"{VERSION}/grants")
async def get_version_grants(request: Request, file_id: UUID, version_id: UUID):
    async with brand_connection(request) as connection:
        data = await get_grants(connection, file_id, version_id)
    return success(request, data)


@router.post(f"{VERSION}/grants")
async def post_version_grant(request: Request, file_id: UUID, version_id: UUID, body: GrantBrand, session: Admin):
    async with brand_connection(request) as connection, connection.transaction():
        data = await authorize_brand(connection, file_id, version_id, body, session, request.state.request_id)
    return success(request, data)


@router.delete(f"{VERSION}/grants/{{grant_id}}")
async def delete_version_grant(request: Request, file_id: UUID, version_id: UUID, grant_id: UUID, session: Admin):
    async with brand_connection(request) as connection, connection.transaction():
        data = await revoke_brand(connection, file_id, version_id, grant_id, session, request.state.request_id)
    return success(request, data)


@router.get(CATEGORIES)
async def get_categories(request: Request, query: Annotated[CategoryQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_categories(connection, query)
    return success(request, data)


@router.post(CATEGORIES, status_code=201)
async def post_category(request: Request, body: CreateCategory, session: Admin):
    async with brand_connection(request) as connection, connection.transaction():
        data = await create_category(connection, body, session, request.state.request_id)
    return success(request, data, status_code=201)


@router.patch(f"{CATEGORIES}/{{category_id}}")
async def patch_category(request: Request, category_id: UUID, body: UpdateCategory, session: Admin):
    async with brand_connection(request) as connection, connection.transaction():
        data = await update_category(connection, category_id, body, session, request.state.request_id)
    return success(request, data)
