import csv
import json
from io import BytesIO, StringIO
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from defusedxml.common import DefusedXmlException
from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from app.errors import ApiError
from app.modules.catalog.model_import_parser import validate_archive


SCAN_CONTENT_EXCHANGE_MAX_BYTES = 16 * 1024 * 1024
CHUNK_SIZE = 16_000
MAX_ROWS = 1_050
HEADER = ("PBDMPS-SCAN-CONTENT-1", "顺序", "资料数据")
SHEET_NAME = "扫码页草稿"
DATA_PREFIX = "JSON:"
COMPONENTS = ("locale", "basic_info", "content", "layout", "attachments")


def exchange_error() -> ApiError:
    return ApiError(422, "SCAN_CONTENT_EXCHANGE_INVALID", "扫码页资料文件格式无效，请使用本系统导出的 CSV 或 Excel 文件。")


def export_scan_content(payload: dict, file_format: str) -> bytes:
    rows = [HEADER]
    for key in COMPONENTS:
        value = json.dumps(payload[key], ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        for index, start in enumerate(range(0, len(value), CHUNK_SIZE), start=1):
            rows.append((key, index, DATA_PREFIX + value[start:start + CHUNK_SIZE]))
    if len(rows) > MAX_ROWS:
        raise ApiError(413, "SCAN_CONTENT_EXCHANGE_TOO_LARGE", "扫码页资料超出单次导出的容量上限。")
    if file_format == "csv":
        output = StringIO(newline="")
        csv.writer(output).writerows(rows)
        data = output.getvalue().encode("utf-8-sig")
    elif file_format == "xlsx":
        output = BytesIO()
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = SHEET_NAME
        sheet.freeze_panes = "A2"
        for row in rows:
            sheet.append(row)
        workbook.save(output)
        workbook.close()
        data = output.getvalue()
    else:
        raise exchange_error()
    if len(data) > SCAN_CONTENT_EXCHANGE_MAX_BYTES:
        raise ApiError(413, "SCAN_CONTENT_EXCHANGE_TOO_LARGE", "扫码页资料超出单次导出的容量上限。")
    return data


def read_xlsx_rows(data: bytes) -> list[tuple]:
    validate_archive(data)
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
    try:
        if workbook.sheetnames != [SHEET_NAME]:
            raise ValueError
        sheet = workbook[SHEET_NAME]
        if sheet.max_column != len(HEADER) or sheet.max_row is None or sheet.max_row > MAX_ROWS:
            raise ValueError
        return list(sheet.iter_rows(min_row=1, max_row=sheet.max_row, max_col=len(HEADER), values_only=True))
    finally:
        workbook.close()


def unique_keys(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def reject_json_constant(_value: str) -> None:
    raise ValueError


def parse_exchange_rows(rows) -> dict:
    if tuple(next(rows, ())) != HEADER:
        raise ValueError
    chunks = {key: [] for key in COMPONENTS}
    for line_number, row in enumerate(rows, start=2):
        if line_number > MAX_ROWS or len(row) != 3:
            raise ValueError
        key, order, value = row
        if key not in chunks or str(order) != str(len(chunks[key]) + 1):
            raise ValueError
        if not isinstance(value, str) or not value.startswith(DATA_PREFIX) or len(value) > len(DATA_PREFIX) + CHUNK_SIZE:
            raise ValueError
        chunks[key].append(value[len(DATA_PREFIX):])
    return {key: json.loads("".join(parts), object_pairs_hook=unique_keys, parse_constant=reject_json_constant)
            for key, parts in chunks.items()}


def import_scan_content(data: bytes, file_format: str) -> dict:
    if not data or len(data) > SCAN_CONTENT_EXCHANGE_MAX_BYTES:
        raise exchange_error()
    try:
        if file_format == "csv":
            rows = csv.reader(StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        elif file_format == "xlsx":
            rows = iter(read_xlsx_rows(data))
        else:
            raise ValueError
        return parse_exchange_rows(rows)
    except (ValueError, TypeError, KeyError, OSError, RecursionError, csv.Error, BadZipFile, InvalidFileException,
            ParseError, DefusedXmlException) as exc:
        raise exchange_error() from exc
