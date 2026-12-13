import csv
import json
from datetime import date
from io import BytesIO, StringIO
from xml.etree.ElementTree import ParseError
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from defusedxml.common import DefusedXmlException
from fastapi.encoders import jsonable_encoder
from openpyxl import Workbook, load_workbook
from openpyxl.utils.cell import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

from app.errors import ApiError
from app.modules.catalog.model_import_parser import WorkbookImportError, cell_text, validate_archive
from app.modules.catalog.scan_content_exchange import reject_json_constant, unique_keys


MAX_EXCHANGE_BYTES = 32 * 1024 * 1024
MAX_EXPANDED_BYTES = 128 * 1024 * 1024
MAX_EXCHANGE_ROWS = 5_000
MAX_PAYLOAD_ROWS = 80_000
PAYLOAD_CHARS = 16_000
PAYLOAD_REFERENCE = "PAYLOAD:"
PAYLOAD_CHUNK = "TEXT:"
MODEL_COLUMNS = ("brand", "brand_model", "factory_model", "model_key", "generate_qr")
BATCH_COLUMNS = (
    "brand", "model_key", "color_key", "manufacture_month", "batch_code", "usage_class", "owner_id",
)
RECORD_VERSION_COLUMNS = ("id", "version", "status")
SIMPLE_SCHEMAS = {
    "products": {"models": (*MODEL_COLUMNS, *RECORD_VERSION_COLUMNS)},
    "batches": {"batches": (*BATCH_COLUMNS, *RECORD_VERSION_COLUMNS, "color_keys")},
}
FULL_COLUMNS = {
    "models": (*SIMPLE_SCHEMAS["products"]["models"], "content"),
    "variants": ("brand", "model_key", "color_key", "color_name", *RECORD_VERSION_COLUMNS, "content"),
    "batches": (*SIMPLE_SCHEMAS["batches"]["batches"], "content"),
    "qr_pages": ("brand", "model_key", *RECORD_VERSION_COLUMNS, "url", "content"),
}
LINK_COLUMNS = ("brand", "model_key", "brand_model", "color_key", "batch_code", "id", "url", "status")
BUNDLE_MANIFEST = {"schema": "pbdmps.bulk-exchange", "version": "1"}
PAYLOAD_COLUMNS = ("key", "part", "text")
TABLE_SCHEMAS = {
    **SIMPLE_SCHEMAS,
    "full": FULL_COLUMNS,
    "links": {"links": LINK_COLUMNS},
}
MINIMUM_COLUMNS = {
    "models": {"brand_model"},
    "variants": {"model_key", "color_key"},
    "batches": {"model_key"},
    "qr_pages": {"model_key"},
    "links": {"url"},
}
JSON_COLUMNS = {"color_keys", "content"}
COLUMN_ALIASES = {
    "品牌": "brand", "品牌型号": "brand_model", "工厂型号": "factory_model", "型号键": "model_key",
    "颜色键": "color_key", "颜色名称": "color_name", "生产年月": "manufacture_month",
    "制造年月": "manufacture_month", "实际批号": "batch_code", "用途": "usage_class",
    "负责人": "owner_id", "是否生成二维码": "generate_qr",
}
EXAMPLES = {
    "models": [{"brand": "charmast", "brand_model": "样例型号", "factory_model": "0005",
                "model_key": "example", "generate_qr": "no"}],
    "variants": [{"brand": "charmast", "model_key": "example", "color_key": "black", "color_name": "黑色"}],
    "batches": [{"brand": "charmast", "model_key": "example", "color_key": "black",
                 "manufacture_month": "2026-01", "batch_code": "0001", "usage_class": "test"}],
    "qr_pages": [{"brand": "charmast", "model_key": "example", "content": {
        "locale": "zh-CN", "basic_info": {"product_name": "样例电池"}, "content": {}, "attachments": [],
    }}],
}
FORMULA_STARTS = ("=", "+", "-", "@")


def invalid_exchange(message: str = "无法读取资料文件，请核对文件格式和模板。") -> ApiError:
    return ApiError(422, "BULK_EXCHANGE_INVALID", message)


def exchange_artifact(dataset: str, file_format: str) -> tuple[str, str]:
    if file_format == "xlsx":
        return f"{dataset}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if dataset == "full":
        return "full.zip", "application/zip"
    return f"{dataset}.csv", "text/csv; charset=utf-8"


def json_value(value: str):
    return json.loads(value, object_pairs_hook=unique_keys, parse_constant=reject_json_constant)


def csv_cell(value: str) -> str:
    if value.startswith(("'", "\r", "\n", "\t")) or value.lstrip().startswith(FORMULA_STARTS):
        return "'" + value
    return value


def read_csv_cell(value: str) -> str:
    return value[1:] if value.startswith("'") and csv_cell(value[1:]) == value else value


def csv_bytes(rows: list[tuple[str, ...]]) -> bytes:
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerows(tuple(csv_cell(value) for value in row) for row in rows)
    return output.getvalue().encode("utf-8-sig")


def csv_rows(data: bytes):
    reader = csv.reader(StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    while True:
        source_row = reader.line_num + 1
        row = next(reader, None)
        if row is None:
            return
        yield source_row, tuple(read_csv_cell(value) for value in row), set()


def xlsx_rows(sheet, width: int, max_rows: int):
    if sheet.max_row and sheet.max_row > max_rows + 1:
        raise invalid_exchange(f"工作表「{sheet.title}」超过 {max_rows} 条记录。")
    if sheet.max_column and sheet.max_column > width:
        raise invalid_exchange(f"工作表「{sheet.title}」的列数超过模板上限。")
    for line, cells in enumerate(sheet.iter_rows(max_col=width), 1):
        issues = {index for index, cell in enumerate(cells) if cell.data_type in {"f", "e"}}
        values = tuple(
            cell.value if isinstance(cell.value, str)
            else cell.value.isoformat() if isinstance(cell.value, date)
            else cell_text(cell)
            for cell in cells
        )
        yield line, values, issues


def read_headers(rows, columns: tuple[str, ...], required: set[str], table: str) -> tuple[str, ...]:
    _, raw, issues = next(rows, (1, (), set()))
    names = tuple(COLUMN_ALIASES.get(value.strip(), value.strip().casefold()) for value in raw)
    while names and names[-1] == "":
        names = names[:-1]
    if (issues or not names or len(names) > len(columns) or set(names) - set(columns)
            or not required.issubset(names) or len(set(names)) != len(names)):
        raise invalid_exchange(f"工作表「{table}」的表头不符合模板，请检查缺失或重复的列。")
    return names


def read_table(rows, table: str, columns: tuple[str, ...], required: set[str], max_rows: int) -> list[dict]:
    headers = read_headers(rows, columns, required, table)
    records = []
    for line, values, invalid_cells in rows:
        if not any(values) and not invalid_cells:
            continue
        if len(records) == max_rows:
            raise invalid_exchange(f"工作表「{table}」超过 {max_rows} 条记录。")
        issues = [
            {"field": headers[index] if index < len(headers) else "", "code": "INVALID_CELL",
             "message": "请将公式或错误单元格替换为文本值。"}
            for index in sorted(invalid_cells)
        ]
        if any(values[len(headers):]):
            issues.append({"field": "", "code": "UNEXPECTED_COLUMNS", "message": "表头之外还有填写的数据。"})
        record = {key: values[index] if index < len(values) else "" for index, key in enumerate(headers)}
        if len(record.get("manufacture_month", "")) == 10:
            month = record["manufacture_month"]
            if month[4:5] == "-" and month[7:8] == "-":
                try:
                    record["manufacture_month"] = date.fromisoformat(month).isoformat()[:7]
                except ValueError:
                    pass
        record["source_row"] = line
        if issues:
            record["source_issues"] = issues
        records.append(record)
    return records


def decode_payloads(rows: list[dict]) -> dict[str, str]:
    parts = {}
    for row in rows:
        key, part, chunk = (row[column] for column in PAYLOAD_COLUMNS)
        sequence = parts.setdefault(key, [])
        if (row.get("source_issues") or not key or len(key) > 80 or part != str(len(sequence) + 1)
                or not chunk.startswith(PAYLOAD_CHUNK) or len(chunk) > PAYLOAD_CHARS + len(PAYLOAD_CHUNK)):
            raise invalid_exchange(f"资料分片表第 {row['source_row']} 行无效。")
        sequence.append(chunk[len(PAYLOAD_CHUNK):])
    return {key: "".join(sequence) for key, sequence in parts.items()}


def decode_json_columns(tables: dict[str, list[dict]], payloads: dict[str, str]) -> None:
    used_parts = set()
    for records in tables.values():
        for row in records:
            for key in JSON_COLUMNS.intersection(row):
                value = row.pop(key)
                if not value:
                    continue
                try:
                    if value.startswith(PAYLOAD_REFERENCE):
                        reference = value[len(PAYLOAD_REFERENCE):]
                        value = payloads[reference]
                        used_parts.add(reference)
                    row[key] = json_value(value)
                except (KeyError, ValueError, RecursionError):
                    row.setdefault("source_issues", []).append({
                        "field": key, "code": "INVALID_JSON", "message": "资料内容格式有误或缺少对应分片。",
                    })
    if set(payloads) - used_parts:
        raise invalid_exchange("完整资料文件含有未关联的资料分片。")


def read_workbook(data: bytes, dataset: str, schemas: dict[str, tuple[str, ...]]) -> dict[str, list[dict]]:
    special = {"manifest", "payloads"} if dataset == "full" else set()
    validate_archive(
        data, max_workbook_bytes=MAX_EXCHANGE_BYTES, max_expanded_bytes=MAX_EXPANDED_BYTES,
        bulk_sheet_limits=(MAX_PAYLOAD_ROWS + 1 if special else MAX_EXCHANGE_ROWS + 1, 30),
    )
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
    try:
        if dataset != "full" and len(workbook.sheetnames) == 1:
            table, columns = next(iter(schemas.items()))
            sheet = workbook[workbook.sheetnames[0]]
            tables = {table: read_table(xlsx_rows(sheet, len(columns), MAX_EXCHANGE_ROWS),
                                        table, columns, MINIMUM_COLUMNS[table], MAX_EXCHANGE_ROWS)}
            decode_json_columns(tables, {})
            return tables
        expected = set(schemas) | special
        if len(workbook.sheetnames) != len(expected) or set(workbook.sheetnames) != expected:
            raise invalid_exchange("工作簿的工作表与所选模板不一致。")
        manifest = read_table(xlsx_rows(workbook["manifest"], 2, 2), "manifest", ("key", "value"), {"key", "value"}, 2)
        if any(row.get("source_issues") for row in manifest) or {row["key"]: row["value"] for row in manifest} != BUNDLE_MANIFEST:
            raise invalid_exchange("完整资料文件的格式版本不受支持。")
        tables = {
            table: read_table(xlsx_rows(workbook[table], len(columns), MAX_EXCHANGE_ROWS),
                              table, columns, MINIMUM_COLUMNS[table], MAX_EXCHANGE_ROWS)
            for table, columns in schemas.items()
        }
        payloads = read_table(xlsx_rows(workbook["payloads"], len(PAYLOAD_COLUMNS), MAX_PAYLOAD_ROWS),
                              "payloads", PAYLOAD_COLUMNS, set(PAYLOAD_COLUMNS), MAX_PAYLOAD_ROWS)
        decode_json_columns(tables, decode_payloads(payloads))
        return tables
    finally:
        workbook.close()


def read_bundle(data: bytes, schemas: dict[str, tuple[str, ...]]) -> dict[str, list[dict]]:
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        expected = {"manifest.json", "payloads.csv", *(f"{table}.csv" for table in schemas)}
        if (set(names) != expected or len(names) != len(expected)
                or sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES
                or any(entry.flag_bits & 1 or entry.compress_type not in {ZIP_DEFLATED, ZIP_STORED} for entry in entries)):
            raise invalid_exchange("完整 CSV 文件的压缩包内容与模板不一致或解压后过大。")
        manifest = archive.getinfo("manifest.json")
        if manifest.file_size > 512 or json_value(archive.read(manifest).decode("utf-8-sig")) != BUNDLE_MANIFEST:
            raise invalid_exchange("完整资料文件的格式版本不受支持。")
        tables = {
            table: read_table(csv_rows(archive.read(f"{table}.csv")), table, columns,
                              MINIMUM_COLUMNS[table], MAX_EXCHANGE_ROWS)
            for table, columns in schemas.items()
        }
        payloads = read_table(csv_rows(archive.read("payloads.csv")),
                              "payloads", PAYLOAD_COLUMNS, set(PAYLOAD_COLUMNS), MAX_PAYLOAD_ROWS)
        decode_json_columns(tables, decode_payloads(payloads))
        return tables


def read_exchange(data: bytes, dataset: str, file_format: str) -> dict[str, list[dict]]:
    if not data or len(data) > MAX_EXCHANGE_BYTES:
        raise ApiError(413, "BULK_EXCHANGE_TOO_LARGE", "文件为空或超过 32 MiB。")
    try:
        schemas = TABLE_SCHEMAS[dataset]
        if file_format == "xlsx":
            return read_workbook(data, dataset, schemas)
        if file_format == "csv":
            if dataset == "full":
                return read_bundle(data, schemas)
            table, columns = next(iter(schemas.items()))
            tables = {table: read_table(csv_rows(data), table, columns, MINIMUM_COLUMNS[table], MAX_EXCHANGE_ROWS)}
            decode_json_columns(tables, {})
            return tables
        raise invalid_exchange()
    except WorkbookImportError as exc:
        raise invalid_exchange(str(exc)) from exc
    except (BadZipFile, InvalidFileException, DefusedXmlException, ParseError, UnicodeError, csv.Error,
            KeyError, ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise invalid_exchange() from exc


def encoded_rows(tables: dict[str, list[dict]], dataset: str, *, template: bool) -> dict[str, list[tuple[str, ...]]]:
    payloads = []
    worksheets = {}
    for table, columns in TABLE_SCHEMAS[dataset].items():
        if template and dataset in SIMPLE_SCHEMAS:
            columns = MODEL_COLUMNS if table == "models" else BATCH_COLUMNS
        records = tables.get(table, [])
        if len(records) > MAX_EXCHANGE_ROWS:
            raise ApiError(413, "BULK_EXCHANGE_TOO_MANY_ROWS", f"工作表「{table}」超过 {MAX_EXCHANGE_ROWS} 条记录。")
        rows = [columns]
        for index, record in enumerate(records, 2):
            row = []
            for column in columns:
                value = record.get(column)
                if column in JSON_COLUMNS and column in record:
                    value = json.dumps(jsonable_encoder(value), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                    if len(value) > PAYLOAD_CHARS:
                        if dataset != "full":
                            raise ApiError(413, "BULK_EXCHANGE_CELL_TOO_LARGE", f"工作表「{table}」第 {index} 行的单元格过长。")
                        key = f"{table}/{index}/{column}"
                        for part, start in enumerate(range(0, len(value), PAYLOAD_CHARS), 1):
                            payloads.append((key, str(part), PAYLOAD_CHUNK + value[start:start + PAYLOAD_CHARS]))
                        value = PAYLOAD_REFERENCE + key
                elif isinstance(value, bool):
                    value = "yes" if value else "no"
                row.append("" if value is None else str(value))
            rows.append(tuple(row))
        worksheets[table] = rows
    if dataset == "full":
        if len(payloads) > MAX_PAYLOAD_ROWS:
            raise ApiError(413, "BULK_EXCHANGE_TOO_MANY_ROWS", "完整资料超出文件容量，请缩小导出范围。")
        worksheets["payloads"] = [PAYLOAD_COLUMNS, *payloads]
    return worksheets


def xlsx_bytes(worksheets: dict[str, list[tuple[str, ...]]]) -> bytes:
    output = BytesIO()
    workbook = Workbook()
    try:
        workbook.remove(workbook.active)
        for table, rows in worksheets.items():
            sheet = workbook.create_sheet(table)
            sheet.freeze_panes = "A2"
            for column_number, header in enumerate(rows[0], 1):
                column = sheet.column_dimensions[get_column_letter(column_number)]
                column.width = max(14, len(header) + 2)
                column.number_format = "@"
            for row_number, row in enumerate(rows, 1):
                for column_number, value in enumerate(row, 1):
                    if len(value) > 32_767:
                        raise ApiError(413, "BULK_EXCHANGE_CELL_TOO_LARGE", f"工作表「{table}」第 {row_number} 行的单元格过长。")
                    if value:
                        cell = sheet.cell(row_number, column_number, value)
                        cell.data_type = "s"
                        cell.number_format = "@"
        workbook.save(output)
        return output.getvalue()
    finally:
        workbook.close()


def write_exchange(tables: dict[str, list[dict]], dataset: str, file_format: str, *, template: bool = False) -> bytes:
    if dataset not in TABLE_SCHEMAS or file_format not in {"csv", "xlsx"}:
        raise invalid_exchange()
    worksheets = encoded_rows(tables, dataset, template=template)
    if file_format == "xlsx":
        if dataset == "full":
            worksheets["manifest"] = [("key", "value"), *BUNDLE_MANIFEST.items()]
        result = xlsx_bytes(worksheets)
    elif dataset == "full":
        output = BytesIO()
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(BUNDLE_MANIFEST))
            for table, rows in worksheets.items():
                archive.writestr(f"{table}.csv", csv_bytes(rows))
        result = output.getvalue()
    else:
        result = csv_bytes(next(iter(worksheets.values())))
    if len(result) > MAX_EXCHANGE_BYTES:
        raise ApiError(413, "BULK_EXCHANGE_TOO_LARGE", "导出文件超出 32 MiB，请缩小导出范围。")
    if file_format == "xlsx" or dataset == "full":
        with ZipFile(BytesIO(result)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > MAX_EXPANDED_BYTES:
                raise ApiError(413, "BULK_EXCHANGE_TOO_LARGE", "导出文件解压后超出 128 MiB，请缩小导出范围。")
    return result


def exchange_template(dataset: str, file_format: str, example: bool = False) -> bytes:
    return write_exchange(EXAMPLES if example else {}, dataset, file_format, template=True)
