from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse

from app.modules.auth.permissions import require_page, require_permission
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.brand_support import brand_connection, require_idempotency_key, version_response
from app.modules.files.library import (
    content_path, create_library_file, list_categories, list_files, list_versions, read_file, read_version,
)
from app.modules.files.schemas import CategoryQuery, CreateFile, FileQuery, FinishUpload, StartUpload, VersionQuery
from app.modules.files.uploads import create_upload, find_upload, queue_verification, receive_upload, upload_view
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["文件库"], dependencies=[Depends(require_page("page.files")), Depends(require_staff)])
Uploader = Annotated[StaffSession, Depends(require_permission("file.upload"))]
UPLOADS = "/file-upload-sessions"
UPLOAD = f"{UPLOADS}/{{upload_id}}"
FILES = "/files"
FILE = f"{FILES}/{{file_id}}"
VERSIONS = f"{FILE}/versions"
VERSION = f"{VERSIONS}/{{version_id}}"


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


@router.get(FILE)
async def get_file(request: Request, file_id: UUID):
    async with brand_connection(request) as connection:
        data = await read_file(connection, file_id)
    return version_response(request, data)


@router.get(VERSIONS)
async def get_versions(request: Request, file_id: UUID, query: Annotated[VersionQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_versions(connection, file_id, query)
    return success(request, data)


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
    path = await run_in_threadpool(content_path, request.app.state.settings.file_root, key, version["byte_size"])
    return FileResponse(
        path, media_type=version["media_type"], filename=version["original_filename"],
        content_disposition_type=disposition, headers={"Cache-Control": "private, no-store"},
    )


@router.get("/file-categories")
async def get_categories(request: Request, query: Annotated[CategoryQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_categories(connection, query)
    return success(request, data)
