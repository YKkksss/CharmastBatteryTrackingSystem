from fastapi import Request
from fastapi.encoders import jsonable_encoder
from starlette.responses import JSONResponse


def success(request: Request, data: object, *, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        {"code": 0, "data": jsonable_encoder(data), "request_id": request.state.request_id},
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )
