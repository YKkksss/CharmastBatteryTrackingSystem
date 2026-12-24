import re
from dataclasses import dataclass
from datetime import date
from secrets import choice
from string import ascii_lowercase, digits
from unicodedata import category
from uuid import UUID


BRAND_CODE_PATTERN = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
MONTH_PATTERN = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])")
MANUFACTURE_DATE_PATTERN = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12][0-9]|3[01]))?")
ROUTE_SLUG_LENGTH = 12
ROUTE_SLUG_PATTERN = re.compile(r"[a-z0-9]{12}")
HOST_LABEL_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class IdentityInputError(ValueError):
    def __init__(self, field: str, code: str) -> None:
        self.field = field
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class BatchIdentity:
    brand_id: UUID
    model_id: UUID
    variant_id: UUID
    batch_id: UUID


@dataclass(frozen=True, slots=True)
class BrandDomainBinding:
    brand_id: UUID
    host: str
    verified: bool


@dataclass(frozen=True, slots=True)
class BatchRouteAddress:
    host: str
    path: str

    @property
    def url(self) -> str:
        return f"https://{self.host}{self.path}"

    @property
    def qr_url(self) -> str:
        return f"{self.url}?source=qr"


def validate_brand_code(value: str) -> str:
    if not isinstance(value, str) or len(value) > 64 or not BRAND_CODE_PATTERN.fullmatch(value):
        raise IdentityInputError("brand_code", "INVALID_BRAND_CODE")
    return value


def validate_identity_text(field: str, value: str) -> str:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise IdentityInputError(field, "IDENTITY_TEXT_REQUIRED")
    if any(category(character) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for character in value):
        raise IdentityInputError(field, "IDENTITY_TEXT_UNSAFE")
    return value


def parse_manufacture_month(value: str) -> date:
    if not isinstance(value, str) or not MONTH_PATTERN.fullmatch(value):
        raise IdentityInputError("manufacture_month", "YEAR_MONTH_REQUIRED")
    try:
        return date.fromisoformat(f"{value}-01")
    except ValueError:
        raise IdentityInputError("manufacture_month", "YEAR_MONTH_REQUIRED") from None


def parse_manufacture_date(value: str) -> date:
    if not isinstance(value, str) or not MANUFACTURE_DATE_PATTERN.fullmatch(value):
        raise IdentityInputError("manufacture_date", "INVALID_MANUFACTURE_DATE")
    try:
        return date.fromisoformat(value if len(value) == 10 else f"{value}-01")
    except ValueError:
        raise IdentityInputError("manufacture_date", "INVALID_MANUFACTURE_DATE") from None


def candidate_duplicate_key(
    brand_id: UUID,
    variant_id: UUID,
    manufacture_month: str,
    batch_code: str,
) -> tuple[UUID, UUID, date, str]:
    return (
        brand_id,
        variant_id,
        parse_manufacture_month(manufacture_month),
        validate_identity_text("batch_code", batch_code),
    )


def canonical_public_host(host: str) -> str:
    if not isinstance(host, str) or not host.isascii():
        raise IdentityInputError("host", "INVALID_PUBLIC_HOST")
    canonical = host.lower().removesuffix(".")
    labels = canonical.split(".")
    if (
        len(canonical) > 253
        or len(labels) < 2
        or labels[-1].isdigit()
        or any(not HOST_LABEL_PATTERN.fullmatch(label) for label in labels)
    ):
        raise IdentityInputError("host", "INVALID_PUBLIC_HOST")
    return canonical


def new_route_slug() -> str:
    return "".join(choice(ascii_lowercase + digits) for _ in range(ROUTE_SLUG_LENGTH))


def production_host(host: str) -> bool:
    return (
        host.rsplit(".", 1)[-1] not in {"test", "example", "invalid", "localhost", "local", "internal"}
        and not any(host == root or host.endswith("." + root) for root in ("example.com", "example.net", "example.org"))
    )


def short_batch_path(color_slug: str, batch_slug: str) -> str:
    if not ROUTE_SLUG_PATTERN.fullmatch(color_slug) or not ROUTE_SLUG_PATTERN.fullmatch(batch_slug):
        raise IdentityInputError("route_slug", "INVALID_BATCH_ROUTE_SLUG")
    return f"/battery-info/{color_slug}/{batch_slug}"


def propose_batch_route(
    identity: BatchIdentity, domain: BrandDomainBinding, color_slug: str, batch_slug: str,
) -> BatchRouteAddress:
    if domain.brand_id != identity.brand_id:
        raise IdentityInputError("domain", "BRAND_DOMAIN_MISMATCH")
    if not domain.verified:
        raise IdentityInputError("domain", "PUBLIC_DOMAIN_NOT_VERIFIED")
    host = canonical_public_host(domain.host)
    return BatchRouteAddress(host, short_batch_path(color_slug, batch_slug))
