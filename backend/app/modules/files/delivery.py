import re
from urllib.parse import quote

from anyio import CancelScope
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.modules.files.storage import FILE_BUFFER, check_blob, open_blob
from app.modules.files.uploads import storage_unavailable


def requested_range(header: str, size: int) -> tuple[int, int] | None:
    match = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", header.strip())
    if not match or not any(match.groups()):
        return None
    try:
        start = int(match[1]) if match[1] else max(0, size - int(match[2]))
        end = min(size - 1, int(match[2])) if match[1] and match[2] else size - 1
    except ValueError:
        return None
    if start > end or start >= size:
        raise ValueError
    return start, end


class CosFileResponse(StreamingResponse):
    def __init__(self, stream_scope, *, media_type: str, headers: dict, status_code: int):
        super().__init__((), media_type=media_type, headers=headers, status_code=status_code)
        self.stream_scope = stream_scope

    async def __call__(self, scope, receive, send):
        try:
            source = await run_in_threadpool(self.stream_scope.__enter__)
        except OSError:
            raise storage_unavailable() from None

        async def file_chunks():
            remaining = int(self.headers["Content-Length"])
            while remaining:
                chunk = await run_in_threadpool(source.read, min(FILE_BUFFER, remaining))
                if not chunk:
                    raise OSError("COS 文件下载不完整。")
                remaining -= len(chunk)
                yield chunk

        self.body_iterator = file_chunks()
        try:
            await super().__call__(scope, receive, send)
        finally:
            with CancelScope(shield=True):
                await run_in_threadpool(self.stream_scope.__exit__, None, None, None)


async def blob_response(request, settings, key: str, version: dict, disposition: str):
    backend = version.get("storage_backend", "local")
    size = version["byte_size"]
    media_type = version["media_type"]
    filename = version["original_filename"]
    headers = {"Cache-Control": "private, no-store"}
    if backend == "local":
        try:
            path = await run_in_threadpool(check_blob, settings.file_root, key, size, backend=backend)
        except OSError:
            raise storage_unavailable() from None
        return FileResponse(path, media_type=media_type, filename=filename, content_disposition_type=disposition,
                            headers=headers)

    etag = f'"{key.rsplit("/", 1)[-1]}"'
    headers.update({"ETag": etag, "Accept-Ranges": "bytes", "Content-Length": str(size),
                    "Content-Disposition": f"{disposition}; filename*=utf-8''{quote(filename, safe='')}"})
    if request.method == "HEAD":
        try:
            await run_in_threadpool(check_blob, settings.file_root, key, size, backend=backend, cos=settings.cos)
        except OSError:
            raise storage_unavailable() from None
        return Response(media_type=media_type, headers=headers)
    range_header = request.headers.get("Range", "") if request.headers.get("If-Range", etag) == etag else ""
    try:
        selection = requested_range(range_header, size)
    except ValueError:
        headers.update({"Content-Length": "0", "Content-Range": f"bytes */{size}"})
        return Response(status_code=416, headers=headers)
    if selection is not None:
        start, end = selection
        headers.update({"Content-Length": str(end - start + 1), "Content-Range": f"bytes {start}-{end}/{size}"})
    stream = open_blob(settings.file_root, key, size, backend=backend, cos=settings.cos, byte_range=selection)
    return CosFileResponse(stream, media_type=media_type, headers=headers, status_code=206 if selection else 200)
