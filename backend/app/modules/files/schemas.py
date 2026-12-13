from typing import Annotated, ClassVar, Literal
from uuid import UUID

from pydantic import BeforeValidator, Field, StringConstraints, model_validator

from app.modules.catalog.brand_support import validate_display_text
from app.modules.catalog.entry_schemas import EntryInput, EntryPatch, PageQuery, PaginationQuery


FileFormat = Literal["pdf", "jpeg", "png", "webp", "gif"]


def clean_text(value: object) -> object:
    return validate_display_text(value) if isinstance(value, str) else value


def clean_filename(value: object) -> object:
    if isinstance(value, str):
        if value != validate_display_text(value) or value.endswith(".") or any(ch in value for ch in '/\\<>:"|?*'):
            raise ValueError("原文件名需为不含路径或保留字符的单个文件名。")
    return value


class StartUpload(EntryInput):
    purpose: Literal["library"]
    original_filename: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=255), BeforeValidator(clean_filename)]
    media_type: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=100)]
    byte_size: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-fA-F]{64}$", to_lower=True)] | None = None


class FinishUpload(EntryInput):
    pass


FILE_DISPLAY_NAME_LIMIT = 160
FileName = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=FILE_DISPLAY_NAME_LIMIT), BeforeValidator(clean_text)]
VersionLabel = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=80), BeforeValidator(clean_text)]
ModelIds = Annotated[list[UUID], Field(max_length=100)]
CategoryName = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=120), BeforeValidator(clean_text)]
SortOrder = Annotated[int, Field(strict=True, ge=0, le=2_147_483_647)]


class CreateFile(EntryInput):
    upload_id: UUID
    owner_brand_id: UUID | None = None
    category_id: UUID | None = None
    display_name: FileName | None = None
    version_label: VersionLabel | None = None
    model_ids: ModelIds = Field(default_factory=list)
    duplicate_action: Literal["return_existing", "create_distinct"] = "return_existing"
    reuse_file_version_id: UUID | None = None

    @model_validator(mode="after")
    def check_duplicate_choice(self):
        if self.duplicate_action == "create_distinct" and self.reuse_file_version_id is not None:
            raise ValueError("新建独立条目时不能指定复用版本。")
        return self


class FileQuery(PageQuery):
    owner_brand_id: UUID | None = None
    use_brand_id: UUID | None = None
    category_id: UUID | None = None
    format: FileFormat | None = None
    model_id: UUID | None = None
    trashed: bool = False


class CategoryQuery(PaginationQuery):
    is_active: bool | None = None


class VersionQuery(PaginationQuery):
    use_brand_id: UUID | None = None
    trashed: bool = False


class UpdateFile(EntryPatch):
    nullable_fields: ClassVar[frozenset[str]] = frozenset({"owner_brand_id", "category_id"})
    display_name: FileName | None = None
    owner_brand_id: UUID | None = None
    category_id: UUID | None = None
    model_ids: ModelIds | None = None


class CreateVersion(EntryInput):
    upload_id: UUID
    version_label: VersionLabel | None = None


class CreateCategory(EntryInput):
    display_name: CategoryName
    sort_order: SortOrder = 0


class UpdateCategory(EntryPatch):
    display_name: CategoryName | None = None
    sort_order: SortOrder | None = None
    is_active: bool | None = None


class ReferenceQuery(PaginationQuery):
    version_id: UUID | None = None


class GrantBrand(EntryInput):
    brand_id: UUID
    reason: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=500), BeforeValidator(clean_text)]
