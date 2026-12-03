from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, StringConstraints, field_validator

from app.modules.catalog.entry_schemas import EntryInput, EntryKey, MonthText, Page, UsageClass
from app.modules.catalog.identity import validate_identity_text


BULK_SCHEMA_VERSION = "v1"
MAX_FORM_ROWS = 100
MAX_ROW_NUMBER = 2_147_483_647
MAX_FORM_METADATA_SIZE = 200_000
MAX_FORM_METADATA_DEPTH = 8
BATCH_TEMPLATE_COLUMNS = (
    "model_key", "color_key", "manufacture_month", "batch_code", "usage_class", "owner_id",
)


def validate_batch_code(value: str) -> str:
    return validate_identity_text("batch_code", value)


BatchCode = Annotated[
    str, StringConstraints(strict=True, min_length=1, max_length=120), AfterValidator(validate_batch_code),
]


def bound_form_value(value: Any, remaining: int, depth: int = 0) -> int:
    if depth > MAX_FORM_METADATA_DEPTH:
        raise ValueError("录入表单的字段层级过深。")
    remaining -= 1
    if isinstance(value, str):
        remaining -= len(value)
    elif type(value) is int:
        remaining -= value.bit_length() // 3
    if remaining < 0:
        raise ValueError("录入表单的内容过长，请拆分后再校验。")

    if isinstance(value, list):
        for item in value:
            remaining = bound_form_value(item, remaining, depth + 1)
    elif isinstance(value, dict):
        for key, item in value.items():
            remaining = bound_form_value(key, remaining, depth + 1)
            remaining = bound_form_value(item, remaining, depth + 1)
    return remaining


class BulkImport(EntryInput):
    format: Literal["form"]
    dataset: Literal["batches"]
    mode: Literal["create_drafts"]
    schema_version: Literal["v1"]
    brand_id: UUID
    rows: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=MAX_FORM_ROWS)]

    @field_validator("rows", mode="before")
    @classmethod
    def limit_form_size(cls, rows: Any) -> Any:
        if isinstance(rows, list) and 1 <= len(rows) <= MAX_FORM_ROWS:
            bound_form_value(rows, MAX_FORM_METADATA_SIZE)
        return rows

    @field_validator("rows")
    @classmethod
    def require_distinct_row_numbers(cls, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        numbers: set[int] = set()
        for row in rows:
            number = row.get("row_no")
            if type(number) is not int or not 1 <= number <= MAX_ROW_NUMBER:
                raise ValueError("每行必须提供有效的正整数行号。")
            if number in numbers:
                raise ValueError("同一次录入的行号不能重复。")
            numbers.add(number)
        return rows


class BulkRowFields(EntryInput):
    model_id: UUID | None = None
    variant_id: UUID | None = None
    model_key: EntryKey | None = None
    color_key: EntryKey | None = None
    manufacture_month: MonthText
    batch_code: BatchCode
    usage_class: UsageClass
    owner_id: UUID | None = None


class BulkConfirm(EntryInput):
    validation_digest: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class BulkRowsQuery(EntryInput):
    page: Page = 1
    page_size: Annotated[int, Field(ge=1, le=MAX_FORM_ROWS)] = MAX_FORM_ROWS
