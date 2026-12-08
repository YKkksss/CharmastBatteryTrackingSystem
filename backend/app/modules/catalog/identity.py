import re
from dataclasses import dataclass
from datetime import date
from secrets import choice
from string import ascii_lowercase, digits
from unicodedata import category
from urllib.parse import quote
from uuid import UUID


BRAND_CODE_PATTERN = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
MONTH_PATTERN = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])")
ROUTE_SLUG_LENGTH = 12
BATCH_PATH_SEGMENT = r"(?:[A-Za-z0-9._~-]|%[A-F0-9]{2})+"
BATCH_PUBLIC_PATH = re.compile(rf"/battery-info/({BATCH_PATH_SEGMENT})/({BATCH_PATH_SEGMENT})")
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
    variant_id: UUID | None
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


def batch_url_path(brand_model: str, batch_code: str) -> str:
    segments = []
    for field, value in (("brand_model", brand_model), ("batch_code", batch_code)):
        validate_identity_text(field, value)
        if any(part in {".", ".."} for part in re.split(r"[/\\]", value)):
            raise IdentityInputError(field, "INVALID_BATCH_ROUTE_IDENTITY")
        segments.append(quote(value, safe=""))
    path = "/battery-info/" + "/".join(segments)
    if len(path) > 2048:
        raise IdentityInputError("path", "BATCH_ROUTE_TOO_LONG")
    return path


def propose_batch_route(
    identity: BatchIdentity, domain: BrandDomainBinding, brand_model: str, batch_code: str,
) -> BatchRouteAddress:
    if domain.brand_id != identity.brand_id:
        raise IdentityInputError("domain", "BRAND_DOMAIN_MISMATCH")
    if not domain.verified:
        raise IdentityInputError("domain", "PUBLIC_DOMAIN_NOT_VERIFIED")
    host = canonical_public_host(domain.host)
    return BatchRouteAddress(host, batch_url_path(brand_model, batch_code))
