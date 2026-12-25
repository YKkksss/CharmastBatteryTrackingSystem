from io import BytesIO
from hashlib import sha256
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import ValidationError

from app.errors import ApiError
from app.modules.catalog.model_qr_copy import NamedQr, QrSource, copy_options, copy_translations, read_source
from app.modules.catalog.model_qr_repository import create_qr


BATCH_HEADERS = ("二维码标识", "申请数量", "PO号", "S/N码", "扫码页数据来源", "备注说明")
BATCH_MAX_ROWS = 500
BATCH_MAX_BYTES = 10 * 1024 * 1024
BATCH_NOTE = (
    "扫码页数据来源留空时使用品牌默认模板；填写当前型号下已有的二维码标识时，"
    "会复用该二维码的扫码页数据。填写的标识必须属于当前型号；本列仅作说明，不参与创建。"
)


def template_bytes() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "二维码批量创建"
    sheet.freeze_panes = "A2"
    widths = (24, 16, 20, 20, 28, 72)
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[chr(64 + index)].width = width
    for index, title in enumerate(BATCH_HEADERS, 1):
        cell = sheet.cell(1, index, title)
        cell.font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="166866")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    sheet.row_dimensions[1].height = 30
    for index, value in enumerate(("", "", "", "", "", BATCH_NOTE), 1):
        cell = sheet.cell(2, index, value)
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        cell.fill = PatternFill("solid", fgColor="F3F7FA")
    sheet.row_dimensions[2].height = 54
    sheet.auto_filter.ref = "A1:F2"
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _quantity(value: Any) -> int | None:
    if value is None or _text(value) == "":
        return None
    text = _text(value)
    if text.isdigit() and 0 < int(text) <= 2_147_483_647:
        return int(text)
    raise ValueError("申请数量必须是 1 至 2147483647 的整数。")


def parse_rows(data: bytes) -> list[dict[str, Any]]:
    try:
        book = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except (InvalidFileException, ValueError, OSError):
        raise ApiError(422, "INVALID_MODEL_QR_BATCH_FILE", "Excel 文件无法读取，请上传有效的 .xlsx 文件。") from None
    try:
        sheet = book.active
        rows = sheet.iter_rows(values_only=True)
        header = tuple(_text(value) for value in next(rows, ()))
        if header[: len(BATCH_HEADERS)] != BATCH_HEADERS or len(header) < len(BATCH_HEADERS):
            raise ApiError(422, "INVALID_MODEL_QR_BATCH_HEADER", "Excel 表头必须依次为：二维码标识、申请数量、PO 号、S/N 码、扫码页数据来源、备注说明。")
        parsed: list[dict[str, Any]] = []
        for row_number, row in enumerate(rows, 2):
            values = list(row[: len(BATCH_HEADERS)]) + [None] * len(BATCH_HEADERS)
            values = values[: len(BATCH_HEADERS)]
            if not any(_text(value) for value in values[:5]):
                continue
            name = _text(values[0])
            if not name:
                raise ApiError(422, "INVALID_MODEL_QR_BATCH_ROW", f"第 {row_number} 行缺少二维码标识。")
            try:
                item = NamedQr(
                    qr_name=name,
                    requested_quantity=_quantity(values[1]),
                    po_number=_text(values[2]) or None,
                    sn_code=_text(values[3]) or None,
                )
            except (ValidationError, ValueError) as error:
                message = error.errors()[0]["msg"] if isinstance(error, ValidationError) else str(error)
                raise ApiError(422, "INVALID_MODEL_QR_BATCH_ROW", f"第 {row_number} 行：{message}") from None
            parsed.append({
                "row_number": row_number,
                "body": item,
                "source_name": _text(values[4]) or None,
            })
        if not parsed:
            raise ApiError(422, "INVALID_MODEL_QR_BATCH_EMPTY", "Excel 中没有可创建的二维码数据。")
        if len(parsed) > BATCH_MAX_ROWS:
            raise ApiError(413, "MODEL_QR_BATCH_LIMIT_EXCEEDED", f"单次最多创建 {BATCH_MAX_ROWS} 个二维码。")
        return parsed
    finally:
        book.close()


async def create_rows(connection, *, brand_id, model, user_id, request_key, rows, max_bytes, audit, page_builder):
    names = [item["body"].qr_name for item in rows]
    if len(names) != len(set(names)):
        raise ApiError(422, "DUPLICATE_MODEL_QR_NAME", "Excel 内存在重复的二维码标识，请先修改后再上传。")
    existing = await connection.execute(
        "SELECT qr_name FROM public.model_qr_codes WHERE model_id = %s AND deleted_at IS NULL AND qr_name = ANY(%s)",
        (model["id"], names),
    )
    if (duplicate := await existing.fetchone()) is not None:
        raise ApiError(409, "DUPLICATE_MODEL_QR_NAME", f"当前型号下已存在二维码标识“{duplicate[0]}”。")
    source_options = {}
    for option in await copy_options(connection, brand_id, model["id"]):
        version = option["draft_version"] or option["published_version"]
        if version:
            source_options[option["qr_name"]] = QrSource(
                qr_id=option["qr_id"], version=version,
                release_id=None if option["draft_version"] else option["release_id"],
            )
    created = []
    limit = max_bytes
    for index, item in enumerate(rows, 1):
        source_name = item["source_name"]
        source = source_options.get(source_name) if source_name else None
        if source_name and source is None:
            raise ApiError(422, "INVALID_MODEL_QR_SOURCE", f"第 {item['row_number']} 行的扫码页数据来源不属于当前型号，或没有可复用的扫码页数据。")
        copied = translations = None
        if source:
            copied, translations = await read_source(connection, brand_id, model["id"], source, limit)
        body = item["body"]
        request_hash = sha256(body.model_dump_json().encode()).digest()
        row, was_created = await create_qr(
            connection, brand_id, model, user_id, f"{request_key}:{index}", max_bytes=limit,
            name=body.qr_name, copied_page=copied, request_hash=request_hash,
            requested_quantity=body.requested_quantity, po_number=body.po_number, sn_code=body.sn_code,
        )
        if was_created:
            if source:
                page = await page_builder(connection, brand_id, model, row)
                await copy_translations(connection, source.qr_id, row["id"], page, translations)
            await audit(row, source_name)
        created.append(row)
    return created
