from typing import Annotated, ClassVar, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.modules.catalog.brand_support import validate_display_text
from app.modules.catalog.identity import parse_manufacture_month, validate_identity_text


EntryStatus = Literal["active", "archived"]
UsageClass = Literal["test", "production"]
PublishedState = Literal["unpublished", "publishing", "effective", "failed", "withdrawn"]
NamedSort = Literal["updated_at", "-updated_at", "name", "-name"]
BatchSort = Literal["updated_at", "-updated_at", "manufacture_month", "-manufacture_month"]
Page = Annotated[int, Field(ge=1, le=2_147_483_647)]
EntryKey = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")]


def identity_text(value: str) -> str:
    return validate_identity_text("code", value)


def optional_identity_text(value: str) -> str:
    return identity_text(value) if value else value


def month_text(value: str) -> str:
    parse_manufacture_month(value)
    return value


EntryText = Annotated[str, StringConstraints(min_length=1, max_length=120), AfterValidator(identity_text)]
FactoryModel = Annotated[str, StringConstraints(max_length=120), AfterValidator(optional_identity_text)]
MonthText = Annotated[str, StringConstraints(min_length=7, max_length=7), AfterValidator(month_text)]
SearchText = Annotated[str, StringConstraints(max_length=120), AfterValidator(validate_display_text)]
BasicText = Annotated[str, StringConstraints(max_length=300), AfterValidator(validate_display_text)]


class EntryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EntryPatch(EntryInput):
    nullable_fields: ClassVar[frozenset[str]] = frozenset({"owner_id"})

    @model_validator(mode="after")
    def require_values(self):
        if not self.model_fields_set:
            raise ValueError("请提供至少一个要修改的字段。")
        if any(getattr(self, field) is None for field in self.model_fields_set - self.nullable_fields):
            raise ValueError("提交的字段不能为空。")
        return self


class BasicInfo(EntryInput):
    product_name: BasicText | None = None
    battery_category: BasicText | None = None
    chemistry: BasicText | None = None
    rated_voltage: BasicText | None = None
    rated_capacity: BasicText | None = None
    nominal_energy: BasicText | None = None
    approximate_weight: BasicText | None = None
    manufacture_location: BasicText | None = None
    country_of_origin: BasicText | None = None

    def values_for_draft(self) -> dict[str, str]:
        return {key: value for key, value in self.model_dump(exclude_none=True).items() if value}

    def overrides_for_draft(self) -> dict[str, str | None]:
        return {key: value or None for key, value in self.model_dump(exclude_unset=True).items()}


class ModelDefaultsPatch(EntryInput):
    basic_info: BasicInfo


class ModelCreate(EntryInput):
    factory_model: FactoryModel = ""
    brand_model: EntryText
    model_key: EntryKey | None = None
    product_template_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    color_names: list[EntryText] = Field(default_factory=list, max_length=100, exclude_if=lambda value: not value)

    @field_validator("color_names")
    @classmethod
    def validate_colors(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("初始颜色名称不能重复。")
        return value


class ModelPatch(EntryPatch):
    factory_model: FactoryModel | None = None
    brand_model: EntryText | None = None
    status: EntryStatus | None = None


class VariantCreate(EntryInput):
    color_name: EntryText
    color_key: EntryKey | None = None


class VariantPatch(EntryPatch):
    color_name: EntryText | None = None
    status: EntryStatus | None = None


class BatchCreate(EntryInput):
    variant_id: UUID | None = None
    batch_code: EntryText | None = None
    manufacture_month: MonthText | None = None
    usage_class: UsageClass
    owner_id: UUID | None = None
    basic_info: BasicInfo | None = None
    expected_source_revision_id: UUID | None = None
    model_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    variant_ids: list[UUID] = Field(default_factory=list, max_length=100, exclude_if=lambda value: not value)
    new_color_names: list[EntryText] = Field(default_factory=list, max_length=100, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def require_model(self):
        if self.model_id is None and self.variant_id is None:
            raise ValueError("请选择品牌型号。")
        return self


class BatchPatch(EntryPatch):
    nullable_fields = EntryPatch.nullable_fields | {"batch_code", "manufacture_month"}

    batch_code: EntryText | None = None
    manufacture_month: MonthText | None = None
    usage_class: UsageClass | None = None
    owner_id: UUID | None = None
    status: EntryStatus | None = None
    basic_info: BasicInfo | None = None
    variant_ids: list[UUID] = Field(default_factory=list, max_length=100)
    new_color_names: list[EntryText] = Field(default_factory=list, max_length=100)


class ModelBatchCreateRow(EntryInput):
    batch_code: EntryText | None = None
    manufacture_month: MonthText | None = None
    usage_class: UsageClass
    owner_id: UUID | None = None
    variant_ids: list[UUID] = Field(default_factory=list, max_length=100)
    new_color_names: list[EntryText] = Field(default_factory=list, max_length=100)


class ModelBatchCreate(EntryInput):
    batches: list[ModelBatchCreateRow] = Field(min_length=1, max_length=100)


class PaginationQuery(EntryInput):
    page: Page = 1
    page_size: Annotated[int, Field(ge=1, le=100)] = 20

    @field_validator("page_size")
    @classmethod
    def validate_page_size(cls, value: int) -> int:
        if value not in {10, 20, 50, 100}:
            raise ValueError("每页数量只支持 10、20、50、100。")
        return value


class PageQuery(PaginationQuery):
    q: SearchText = ""


class NamedQuery(PageQuery):
    status: EntryStatus | None = None
    sort: NamedSort = "-updated_at"


class BatchQuery(PageQuery):
    model_id: UUID | None = None
    variant_id: UUID | None = None
    month_from: MonthText | None = None
    month_to: MonthText | None = None
    owner_id: UUID | None = None
    unassigned: bool = False
    usage_class: UsageClass | None = None
    status: EntryStatus | None = None
    published_state: PublishedState | None = None
    publication_job_state: Literal["failed", "publishing"] | None = None
    draft_state: Literal["draft", "pending_review", "returned"] | None = None
    sort: BatchSort = "-updated_at"

    @model_validator(mode="after")
    def check_filters(self):
        if self.month_from and self.month_to and self.month_from > self.month_to:
            raise ValueError("起始月份不能晚于结束月份。")
        if self.unassigned and self.owner_id is not None:
            raise ValueError("指定负责人和未分配条件不能同时使用。")
        return self
