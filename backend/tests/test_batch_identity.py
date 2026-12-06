from dataclasses import replace
from datetime import date
from uuid import UUID

import pytest

from app.modules.catalog.identity import (
    BatchIdentity,
    BrandDomainBinding,
    IdentityInputError,
    candidate_duplicate_key,
    parse_manufacture_month,
    propose_batch_route,
    validate_brand_code,
    validate_identity_text,
)


BRAND_A = UUID("2801ac22-f675-4cb3-b70b-7f449f218de1")
BRAND_B = UUID("d84105fa-dd89-4e37-8d67-c10340761313")
MODEL_A = UUID("2be5d8c7-9abc-42d0-a2e7-da77d459dfa2")
MODEL_B = UUID("c5f63128-1ca3-4d1d-8232-c3e8a7137d0a")
BLACK_A = UUID("a5a5892e-a070-4fbc-b98d-771dbf363ea5")
WHITE_A = UUID("63c36e50-6031-4ac6-abed-34beb3d4f283")
BLACK_B = UUID("a6d9e44a-7621-435e-a556-f067f91b1fd5")
BATCH_A = UUID("3d8b51a0-2ea4-4ef9-b504-fa4a9732a862")
BATCH_B = UUID("c6c311e8-5bfb-4805-b30c-49352a214ed3")
BATCH_C = UUID("01b3905b-263b-4419-aac6-de00c528ae84")
BATCH_RECREATED = UUID("dcdec50a-e76c-4989-a24a-ae77d6100a75")
BLACK_SLUG = "k9x2m4q7d5tw"
WHITE_SLUG = "p3t8n5w2r7xm"
BATCH_SLUG = "a8c3f6h2w9kp"
IDENTITY_A = BatchIdentity(BRAND_A, MODEL_A, BLACK_A, BATCH_A)
DOMAIN_A = BrandDomainBinding(BRAND_A, "service.alpha.example", True)
DOMAIN_B = BrandDomainBinding(BRAND_B, "service.beta.example", True)


def test_brand_codes_and_visible_identity_fields():
    assert validate_brand_code("charmast") == "charmast"
    assert validate_identity_text("factory_model", "0009/A 型") == "0009/A 型"
    assert validate_identity_text("color_name", "雅黑 Pearl") == "雅黑 Pearl"
    with pytest.raises(IdentityInputError) as error:
        validate_brand_code("Charmast")
    assert error.value.code == "INVALID_BRAND_CODE"


def test_provisional_duplicate_key_distinguishes_brand_color_month_and_batch_code():
    original = candidate_duplicate_key(BRAND_A, BLACK_A, "2026-11", "0001-A")
    assert original == (BRAND_A, BLACK_A, date(2026, 11, 1), "0001-A")
    assert candidate_duplicate_key(BRAND_A, BLACK_A, "2026-11", "0001-A") == original
    variants = [
        candidate_duplicate_key(BRAND_B, BLACK_B, "2026-11", "0001-A"),
        candidate_duplicate_key(BRAND_A, WHITE_A, "2026-11", "0001-A"),
        candidate_duplicate_key(BRAND_A, BLACK_A, "2026-12", "0001-A"),
        candidate_duplicate_key(BRAND_A, BLACK_A, "2026-11", "0002-A"),
        candidate_duplicate_key(BRAND_A, BLACK_A, "2026-11", "0001-a"),
        candidate_duplicate_key(BRAND_A, BLACK_A, "2026-11", "1-A"),
    ]
    assert len(set([original, *variants])) == 7


@pytest.mark.parametrize("value", ["2026-1", "2026-00", "2026-13", "0000-11", "2026-11-01", " 2026-11", None])
def test_invalid_manufacture_month_returns_specific_field_error(value):
    with pytest.raises(IdentityInputError) as error:
        parse_manufacture_month(value)
    assert (error.value.field, error.value.code) == ("manufacture_month", "YEAR_MONTH_REQUIRED")


@pytest.mark.parametrize("value", ["", " 0001", "0001 ", "0001\nA", "0001\u200b", 1])
def test_invalid_batch_code_is_rejected_without_rewriting_it(value):
    with pytest.raises(IdentityInputError) as error:
        candidate_duplicate_key(BRAND_A, BLACK_A, "2026-11", value)
    assert error.value.field == "batch_code"


def test_address_for_same_persisted_identity_is_stable():
    route = propose_batch_route(IDENTITY_A, DOMAIN_A, BLACK_SLUG, BATCH_SLUG)
    assert route.url == (
        "https://service.alpha.example/battery-info/"
        "k9x2m4q7d5tw/a8c3f6h2w9kp"
    )
    assert route.qr_url == route.url + "?source=qr"
    assert propose_batch_route(IDENTITY_A, replace(DOMAIN_A, host="Service.Alpha.Example."), BLACK_SLUG, BATCH_SLUG) == route


def test_color_batches_cross_brand_batches_and_recreated_batches_have_separate_addresses():
    original = propose_batch_route(IDENTITY_A, DOMAIN_A, BLACK_SLUG, BATCH_SLUG)
    other_color = propose_batch_route(
        replace(IDENTITY_A, variant_id=WHITE_A, batch_id=BATCH_B), DOMAIN_A, WHITE_SLUG, "b7d4g9k3m6xr",
    )
    other_brand = propose_batch_route(
        BatchIdentity(BRAND_B, MODEL_B, BLACK_B, BATCH_C), DOMAIN_B, "u3nw9mpq8rs4", "h5r1w9v2k4m7",
    )
    recreated = propose_batch_route(
        replace(IDENTITY_A, batch_id=BATCH_RECREATED), DOMAIN_A, BLACK_SLUG, "y6r7d2nmw5f0",
    )
    assert original.host == other_color.host == recreated.host
    assert other_brand.host == DOMAIN_B.host
    assert len({route.url for route in [original, other_color, other_brand, recreated]}) == 4


def test_route_rejects_unverified_or_foreign_domain():
    with pytest.raises(IdentityInputError, match="PUBLIC_DOMAIN_NOT_VERIFIED"):
        propose_batch_route(IDENTITY_A, replace(DOMAIN_A, verified=False), BLACK_SLUG, BATCH_SLUG)
    with pytest.raises(IdentityInputError, match="BRAND_DOMAIN_MISMATCH"):
        propose_batch_route(IDENTITY_A, DOMAIN_B, BLACK_SLUG, BATCH_SLUG)


@pytest.mark.parametrize(
    "host",
    [
        "https://service.alpha.example",
        "service.alpha.example:443",
        "service.alpha.example@other.example",
        "service.alpha.example/report",
        "service.alpha.example?brand=beta",
        "service..example",
        "*.alpha.example",
        "127.0.0.1",
        "localhost",
        "中文.example",
    ],
)
def test_route_rejects_hosts_that_are_not_canonical_public_dns_names(host):
    with pytest.raises(IdentityInputError, match="INVALID_PUBLIC_HOST"):
        propose_batch_route(IDENTITY_A, replace(DOMAIN_A, host=host), BLACK_SLUG, BATCH_SLUG)


@pytest.mark.parametrize("slug", ["a" * 11, "a" * 13, "A" * 12, "a" * 11 + "/"])
def test_route_rejects_invalid_short_codes(slug):
    with pytest.raises(IdentityInputError, match="INVALID_BATCH_ROUTE_SLUG"):
        propose_batch_route(IDENTITY_A, DOMAIN_A, BLACK_SLUG, slug)
    with pytest.raises(IdentityInputError, match="INVALID_BATCH_ROUTE_SLUG"):
        propose_batch_route(IDENTITY_A, DOMAIN_A, slug, BATCH_SLUG)
