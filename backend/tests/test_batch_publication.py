from asyncio import gather
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import psycopg
import pytest

from app.config import ConfigurationError, read_publication_languages
from app.main import create_app
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.files.storage import storage_key
from test_batch_attachments import attachment, put_attachments, upload_file
from test_batch_delete_and_audit import reserve_address
from test_batch_links import audit_count, brand_row, verify_existing_domain
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_file_library import config, pdf_bytes, png_bytes
from test_staff_authentication import ORIGIN, database_dsn, run


async def publication_batch(client, brand, variant, code, *, usage="production", basic=None):
    prefix = f"{BRANDS}/{brand['id']}"
    batch = await create(
        client, f"{prefix}/batches", variant_id=variant["id"], batch_code=code,
        manufacture_month="2026-12", usage_class=usage, basic_info=basic,
    )
    return batch, f"{prefix}/batches/{batch['id']}"


async def read_preview(client, path):
    response = await client.get(f"{path}/publication-preview")
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()["data"]


async def submit(client, path, preview, *, key=None, reason="已核对出货资料", attested=True):
    return await client.post(f"{path}/confirm-publish", headers={
        "Idempotency-Key": key or uuid4().hex, "If-Match": f'"{preview["draft_version"]}"',
    }, json={"preview_digest": preview["preview_digest"], "reason": reason, "materials_confirmed": attested})


def block_codes(preview):
    return {item["code"] for item in preview["blockers"]}


def test_launch_language_configuration_is_explicit_and_uses_supported_locales():
    assert read_publication_languages("") == {}
    assert read_publication_languages('{"charmast":["en"],"next-brand":["zh-CN","de"]}') == {
        "charmast": ("en",), "next-brand": ("zh-CN", "de"),
    }
    for invalid in ("[]", '{"unknown":[]}', '{"A":["en"]}', '{"a":["EN"]}', '{"a":["en","en"]}',
                    '{"a":["en"],"a":["de"]}', '{"a":["ja"]}', '{"a":[{"en":true}]}'):
        with pytest.raises(ConfigurationError):
            read_publication_languages(invalid)


def test_publish_confirmation_binds_reviewed_revision_and_replays_without_activating(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), publication_review_required=False, emergency_publication_languages={"charmast": ("en",)})
        async with brand_client(database_dsn, settings=settings) as (client, actor):
            brand = await brand_row(client, "charmast")
            _, _, variant = await sample(client, f"{BRANDS}/{brand['id']}")
            batch, path = await publication_batch(client, brand, variant, "CONFIRM-QA", basic={"rated_voltage": "3.7 V"})
            assert block_codes(await read_preview(client, path)) == {"ROUTE_REQUIRED"}
            verify_existing_domain(database_dsn, brand["id"])
            route, _ = await reserve_address(client, brand, batch)
            original = await read_preview(client, path)
            assert original["blockers"] == []
            assert original["locale"] == "en" and original["required_languages"] == ["en"]
            assert original["identity"]["brand_name"] == "charmast"
            assert original["public_url"] == route["canonical_url"]

            brand_path = f"{BRANDS}/{brand['id']}/profile-draft"
            profile = await client.get(brand_path)
            updated_profile = await client.patch(brand_path, headers={"If-Match": profile.headers["ETag"]}, json={
                "primary_color": "#2466AA",
            })
            assert updated_profile.status_code == 200, updated_profile.text
            stale = await submit(client, path, original)
            assert (stale.status_code, stale.json()["code"]) == (412, "PUBLICATION_PREVIEW_CHANGED")

            current = await read_preview(client, path)
            assert current["draft_version"] == original["draft_version"]
            missing_attestation = await submit(client, path, current, attested=False)
            assert missing_attestation.status_code == 422
            key = uuid4().hex
            competing = await gather(submit(client, path, current, key=key), submit(client, path, current, key=key))
            assert sorted(item.status_code for item in competing) == [200, 201], [item.text for item in competing]
            recorded = competing[0].json()["data"]
            assert recorded == competing[1].json()["data"]
            duplicate = await submit(client, path, current)
            assert (duplicate.status_code, duplicate.json()["code"]) == (409, "PUBLICATION_ALREADY_CONFIRMED")
            assert (await submit(client, path, current, key=key, reason="不同的原因")).status_code == 409
            assert (await read_preview(client, path))["confirmation"]["matches_preview"] is True
            assert audit_count(database_dsn, brand["id"], "batch_publication_confirm") == 1

            batch_detail = await client.get(path)
            changed = await client.patch(path, headers={"If-Match": batch_detail.headers["ETag"]}, json={
                "basic_info": {"rated_voltage": "3.8 V"},
            })
            assert changed.status_code == 200
            assert (await read_preview(client, path))["confirmation"]["matches_preview"] is False
            assert (await submit(client, path, current, key=key)).json()["data"] == recorded
            assert (await submit(client, path, current)).json()["code"] == "VERSION_MISMATCH"
            with psycopg.connect(database_dsn) as connection:
                saved = connection.execute("""
                    SELECT confirmed_by, review_data, draft_revision_id FROM public.emergency_publication_confirmations
                    WHERE id = %s
                """, (recorded["id"],)).fetchone()
                assert saved[0] == actor and str(saved[2]) == current["draft_revision_id"]
                assert saved[1]["basic_info"] == [{"key": "rated_voltage", "value": "3.7 V"}]
                assert saved[1]["required_languages"] == ["en"]
                assert saved[1]["brand_theme"]["primary_color"] == "#2466AA"
                assert connection.execute("SELECT state, issued_at FROM public.batch_routes WHERE id = %s", (
                    route["route_id"],
                )).fetchone() == ("reserved", None)
                assert connection.execute("SELECT kind, state, payload FROM public.background_jobs").fetchall() == [
                    ("publication.activate", "queued", {"confirmation_id": recorded["id"]}),
                ]
                assert connection.execute("SELECT count(*) FROM public.batch_publication_heads").fetchone()[0] == 0
                assert "publication" not in saved[1]
            assert (await client.get(path)).json()["data"]["published_state"] == "publishing"

    run(check())


def test_preflight_reports_missing_language_and_unavailable_visible_files(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), publication_review_required=False, emergency_publication_languages={"charmast": ("en", "de")})
        async with brand_client(database_dsn, settings=settings) as (client, _):
            brand = await brand_row(client, "charmast")
            _, _, variant = await sample(client, f"{BRANDS}/{brand['id']}")
            _, trial = await publication_batch(client, brand, variant, "TEST-PREVIEW", usage="test")
            trial_preview = await read_preview(client, trial)
            assert block_codes(trial_preview) == {
                "ROUTE_REQUIRED", "BASIC_INFO_REQUIRED", "TEST_BATCH", "LANGUAGE_CONTENT_MISSING",
            }
            rejected = await submit(client, trial, trial_preview)
            assert (rejected.status_code, rejected.json()["code"]) == (409, "PUBLICATION_PRECONDITION_FAILED")

            batch, path = await publication_batch(client, brand, variant, "WITH-FILE", basic={"chemistry": "Li-ion"})
            verify_existing_domain(database_dsn, brand["id"])
            _, _ = await reserve_address(client, brand, batch)
            report = await upload_file(client, database_dsn, tmp_path, brand["id"], "guide.pdf", "application/pdf", pdf_bytes())
            image = await upload_file(client, database_dsn, tmp_path, brand["id"], "battery.png", "image/png", png_bytes("green"))
            visible = attachment(report, "Report")
            hidden = {**attachment(image, "Unpublished illustration"), "visible": False}
            await put_attachments(client, f"{path}/draft/attachments", 1, [visible, hidden])
            (tmp_path / storage_key(bytes.fromhex(image["version"]["sha256"]))).unlink()
            prepared = await read_preview(client, path)
            assert block_codes(prepared) == {"LANGUAGE_CONTENT_MISSING"}
            assert len(prepared["attachments"]) == 1 and prepared["attachments"][0]["available"]
            assert "storage_key" not in prepared["attachments"][0]
            (tmp_path / storage_key(bytes.fromhex(report["version"]["sha256"]))).unlink()
            missing_report = await read_preview(client, path)
            assert block_codes(missing_report) == {"LANGUAGE_CONTENT_MISSING", "ATTACHMENT_UNAVAILABLE"}
            assert missing_report["blockers"][-1]["slot_key"] == visible["slot_key"]
            with psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    UPDATE public.brand_domains SET tls_expires_at = CURRENT_TIMESTAMP - INTERVAL '1 minute'
                    WHERE brand_id = %s
                """, (brand["id"],))
            expired = await read_preview(client, path)
            assert "DOMAIN_NOT_VERIFIED" in block_codes(expired)
            assert audit_count(database_dsn, brand["id"], "batch_publication_confirm") == 0

            now = datetime.now(timezone.utc)
            editor = StaffSession(
                id=uuid4(), user_id=uuid4(), username="editor", display_name="资料员", role="editor",
                status="active", auth_version=1, created_at=now, last_seen_at=now,
                expires_at=now + timedelta(hours=1), mfa_verified_at=None,
            )
            app = create_app(replace(settings, database_url=database_dsn))
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as employee:
                    assert (await employee.get(f"{path}/publication-preview")).status_code == 401
                    app.dependency_overrides[require_staff] = lambda: editor
                    assert (await employee.get(f"{path}/publication-preview")).status_code == 200
                    assert (await submit(employee, path, expired)).status_code == 403

    run(check())
