import csv
import json
from base64 import b64decode
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import partial
from io import BytesIO, StringIO
from uuid import uuid4
from zipfile import ZipFile

import httpx
import psycopg
import pytest

from app.main import create_app
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog import qr_tasks
from app.modules.catalog.qr_images import verify_qr
from app.modules.catalog.qr_links import QR_JOB
from app.worker import run_one
from test_batch_links import brand_row, canonical_url, verify_existing_domain
from test_batch_publication import block_codes, publication_batch, read_preview, submit
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_file_library import config
from test_qr_exports import EXPORTS, RUNS, assert_qr_workbook
from test_staff_authentication import ORIGIN, database_dsn, run


def preprint_request(batch_ids, host, delivery="package"):
    return {
        "purpose": "preprint", "delivery": delivery,
        "selection": {"batch_ids": batch_ids},
        "confirmed_hosts": dict.fromkeys(batch_ids, host),
    }


async def queue_export(client, body, key=None):
    return await client.post(EXPORTS, headers={"Idempotency-Key": key or uuid4().hex}, json=body)


async def accepted_export(client, body, key=None):
    response = await queue_export(client, body, key)
    assert response.status_code == 202, response.text
    return response.json()["data"]["resource_id"]


def process_export(database_dsn, directory, verify_port=443):
    handler = partial(qr_tasks.build_qr_export, root=directory, publication_root=directory,
                      verify_port=verify_port, verify_ca_file=None)
    with psycopg.connect(database_dsn, autocommit=True) as connection:
        assert run_one(connection, {QR_JOB: handler})


def mark_publication_verified(database_dsn, brand, batch, confirmation_id):
    with psycopg.connect(database_dsn) as connection:
        connection.execute("""
            INSERT INTO public.batch_publication_heads
                (brand_id, batch_id, confirmation_id, generation, manifest_sha256, activated_at, verified_at)
            VALUES (%s, %s, %s, 1, %s, now(), now())
        """, (brand["id"], batch["id"], confirmation_id, "a" * 64))
        connection.execute("UPDATE public.batch_routes SET ever_served = true WHERE batch_id = %s", (batch["id"],))
        connection.execute("""
            UPDATE public.background_jobs SET state = 'succeeded', finished_at = now()
            WHERE id = (SELECT publication_job_id FROM public.emergency_publication_confirmations WHERE id = %s)
        """, (confirmation_id,))


@pytest.mark.parametrize("test_only", [False, True])
def test_preprint_downloads_fixed_codes_before_dns_or_publication(database_dsn, tmp_path, monkeypatch, test_only):
    online_checks = []
    verify_port = 4443 if test_only else 443
    settings = config(tmp_path, publication_verify_port=verify_port,
                      emergency_publication_languages={"charmast": ("en",)})

    def verify_online(row, pin, **options):
        online_checks.append(pin["url"])

    monkeypatch.setattr(qr_tasks, "verify_online", verify_online)

    async def check():
        async with brand_client(database_dsn, settings=settings) as (client, _):
            brand = await brand_row(client, "charmast")
            host = brand["planned_domain"]
            assert brand["domain_state"] == "pending"
            prefix = f"{BRANDS}/{brand['id']}"
            _, model, variant = await sample(client, prefix)
            first = await create(
                client, f"{prefix}/batches", model_id=model["id"], batch_code="0001",
                manufacture_month="2026-12", usage_class="production", basic_info={"rated_voltage": "3.7 V"},
            )
            first_path = f"{prefix}/batches/{first['id']}"
            targets = [(first, first_path)]
            targets.append(await publication_batch(client, brand, variant, "0002"))
            ids = [batch["id"] for batch, _ in targets]
            first_link_path = f"/api/v1/batch-links/{first['id']}"
            original = (await client.get(first_link_path)).json()["data"]["link"]
            assert original["blocked_reason"] == "route_required" and original["color_label"] is None
            scoped = {"brand_id": brand["id"], "model_id": model["id"]}
            link_url = "/api/v1/batch-links"
            generates = (await client.get(link_url, params={**scoped, "qr_action": "generate"})).json()["data"]
            assert {item["batch_id"] for item in generates["items"]} == set(ids)
            assert (await client.get(link_url, params={**scoped, "qr_action": "export"})).json()["data"]["total"] == 0
            assert original["preprint_host"] == host and original["preprint_blocked_reason"] is None
            assert (await client.put(f"{first_path}/route", json={})).status_code == 409

            package_body = preprint_request(ids, host)
            key = uuid4().hex
            job = await accepted_export(client, package_body, key)
            assert await accepted_export(client, package_body, key) == job
            normal_body = {"delivery": "package", "selection": {"batch_ids": ids}}
            conflict = await queue_export(client, normal_body, key)
            assert (conflict.status_code, conflict.json()["code"]) == (409, "IDEMPOTENCY_CONFLICT")
            blocked = await queue_export(client, normal_body)
            assert (blocked.status_code, blocked.json()["code"]) == (409, "QR_NOT_READY")
            route = (await client.get(f"{first_path}/route")).json()["data"]
            assert route["qr_url"] == canonical_url(database_dsn, host, first["id"]) + "?source=qr"
            assert route["state"] == "reserved" and route["issued_at"] is None
            assert (await client.get(f"{RUNS}/{job}/qr-artifacts/qr-export.zip")).status_code == 404
            preview_filters = {"brand_id": brand["id"], "include_preview": True}
            before_export = await client.get("/api/v1/batch-links", params=preview_filters)
            assert before_export.status_code == 200
            assert all(item["preview_png"] is None for item in before_export.json()["data"]["items"])

            process_export(database_dsn, tmp_path, verify_port)
            progress = (await client.get(f"{EXPORTS}/{job}")).json()["data"]
            assert (progress["state"], progress["purpose"], progress["processed"]) == ("succeeded", "preprint", 2), progress
            assert progress["test_only"] is test_only
            remaining = (await client.get(link_url, params={**scoped, "qr_action": "generate"})).json()["data"]
            ready = (await client.get(link_url, params={**scoped, "qr_action": "export"})).json()["data"]
            assert remaining["total"] == (2 if test_only else 0)
            assert ready["total"] == (0 if test_only else 2)
            after_export = await client.get("/api/v1/batch-links", params=preview_filters)
            assert after_export.status_code == 200
            assert {item["batch_id"] for item in after_export.json()["data"]["items"]} == set(ids)
            for item in after_export.json()["data"]["items"]:
                if test_only:
                    assert item["preview_png"] is None
                else:
                    prefix, image = item["preview_png"].split(",", 1)
                    assert prefix == "data:image/png;base64"
                    verify_qr("png", b64decode(image, validate=True), item["qr_url"])
            items = await client.get(f"{RUNS}/{job}/qr-items", params={"sample_status": "pending_publication"})
            assert items.status_code == 200 and items.json()["data"]["total"] == 2
            exported = await client.get(f"{RUNS}/{job}/qr-artifacts/qr-export.zip")
            assert exported.status_code == 200, exported.text[:200]
            assert "PREPRINT-" in exported.headers["content-disposition"]
            assert ("TEST-" in exported.headers["content-disposition"]) is test_only
            with ZipFile(BytesIO(exported.content)) as archive:
                manifest = json.loads(archive.read("verification.json"))
                csv_items = list(csv.DictReader(StringIO(archive.read("manifest.csv").decode("utf-8-sig"))))
                assert len(csv_items) == len(manifest) == 2
                assert {item["batch_code"]: item["color"] for item in manifest} == {"0001": None, "0002": "深灰"}
                code_files = set()
                for item, csv_item in zip(manifest, csv_items, strict=True):
                    assert item["purpose"] == csv_item["purpose"] == "preprint"
                    assert item["sample_status"] == csv_item["sample_status"] == "pending_publication"
                    assert item["publication_id"] is None
                    assert item["batch_code"] == csv_item["batch_code"] and item["url"] == csv_item["url"]
                    assert item["url"] == canonical_url(database_dsn, host, item["batch_id"]) + "?source=qr"
                    for kind in ("png", "svg"):
                        filename = item[f"{kind}_file"]
                        assert "/" not in filename and "PREPRINT-" in filename
                        code_files.add(filename)
                        verify_qr(kind, archive.read(filename), item["url"])
                assert len(code_files) == 4
                assert set(archive.namelist()) == code_files | {"manifest.csv", "verification.json", "manifest.xlsx"}
                assert_qr_workbook(archive, manifest)

            single = await accepted_export(client, preprint_request(ids[:1], host, "single"))
            process_export(database_dsn, tmp_path, verify_port)
            detail = (await client.get(first_link_path)).json()["data"]
            assert detail["preprint_run_id"] == single and detail["single_run_id"] is None
            assert detail["link"]["qr_url"] == route["qr_url"]
            assert detail["link"]["blocked_reason"] == "domain_unverified"
            assert (detail["link"]["preprinted_at"] is None) is test_only
            progress = (await client.get(f"{EXPORTS}/{single}")).json()["data"]
            assert {item["id"] for item in progress["artifacts"]} == {"batch.png", "batch.svg"}
            for kind in ("png", "svg"):
                image = await client.get(f"{RUNS}/{single}/qr-artifacts/batch.{kind}")
                assert image.status_code == 200
                verify_qr(kind, image.content, route["qr_url"])
            assert not online_checks
            with psycopg.connect(database_dsn) as connection:
                stored = connection.execute("""
                    SELECT r.state, r.issued_at, r.qr_verified_at, r.ever_served, r.preprinted_at,
                           d.state, d.active_for_new_routes
                    FROM public.batch_routes r JOIN public.brand_domains d ON d.id = r.domain_id WHERE r.id = %s
                """, (route["route_id"],)).fetchone()
                assert stored[:4] == ("reserved", None, None, False) and stored[5:] == ("pending", False)
                assert (stored[4] is None) is test_only
                assert connection.execute("SELECT count(*) FROM public.batch_publication_heads").fetchone()[0] == 0
            assert block_codes(await read_preview(client, first_path))

            verify_existing_domain(database_dsn, brand["id"])
            same = await client.put(f"{first_path}/route", json={})
            assert same.status_code == 200 and same.json()["data"]["route_id"] == route["route_id"]
            preview = await read_preview(client, first_path)
            assert preview["public_url"] == route["canonical_url"] and not preview["blockers"]
            confirmation = await submit(client, first_path, preview)
            assert confirmation.status_code == 201, confirmation.text
            mark_publication_verified(database_dsn, brand, first, confirmation.json()["data"]["id"])
            normal = await accepted_export(client, {"delivery": "single", "selection": {"batch_ids": ids[:1]}})
            process_export(database_dsn, tmp_path, verify_port)
            final = (await client.get(f"{first_path}/route")).json()["data"]
            assert final["route_id"] == route["route_id"] and final["qr_url"] == route["qr_url"]
            assert (final["issued_at"] is None) is test_only
            assert online_checks == [route["qr_url"]]
            assert (await client.get(f"{EXPORTS}/{normal}")).json()["data"]["purpose"] == "publication"

    run(check())



def test_preprint_locks_brand_model_and_batch_code(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, _):
            brand = await brand_row(client, "charmast")
            prefix = f"{BRANDS}/{brand['id']}"
            model_path, model, variant = await sample(client, prefix)
            batch = await create(
                client, f"{prefix}/batches", model_id=model["id"], batch_code="0007/AB",
                manufacture_month="2026-12", usage_class="production",
            )
            batch_path = f"{prefix}/batches/{batch['id']}"
            other_batch, other_path = await publication_batch(client, brand, variant, "0008")
            assert model["qr_identity_locked"] is False
            assert batch["qr_identity_locked"] is False

            host = brand["planned_domain"]
            job = await accepted_export(client, preprint_request([batch["id"]], host, "single"))
            queued = await client.get(batch_path)
            assert queued.json()["data"]["qr_identity_locked"] is False
            process_export(database_dsn, tmp_path)
            progress = await client.get(f"{EXPORTS}/{job}")
            assert progress.json()["data"]["state"] == "succeeded", progress.text

            route = (await client.get(f"{batch_path}/route")).json()["data"]
            assert route["qr_url"] == canonical_url(database_dsn, host, batch["id"]) + "?source=qr"
            for path, values in (
                (model_path, {"brand_model": "新型号"}),
                (batch_path, {"batch_code": "0009"}),
            ):
                current = await client.get(path)
                assert current.json()["data"]["qr_identity_locked"] is True
                rejected = await client.patch(path, headers={"If-Match": current.headers["etag"]}, json=values)
                assert (rejected.status_code, rejected.json()["code"]) == (409, "QR_IDENTITY_LOCKED")

            model_content = await client.get(f"{model_path}/draft/content")
            assert model_content.json()["data"]["model"]["qr_identity_locked"] is True
            model_response = await client.get(model_path)
            model_edit = await client.patch(model_path, headers={"If-Match": model_response.headers["etag"]},
                                            json={"factory_model": "F-REVISED"})
            assert model_edit.status_code == 200, model_edit.text
            assert model_edit.json()["data"]["factory_model"] == "F-REVISED"

            batch_response = await client.get(batch_path)
            batch_edit = await client.patch(batch_path, headers={"If-Match": batch_response.headers["etag"]},
                                            json={"basic_info": {"rated_voltage": "4.2 V"}})
            assert batch_edit.status_code == 200, batch_edit.text
            assert batch_edit.json()["data"]["basic_info"]["rated_voltage"] == "4.2 V"
            assert (await client.get(f"{batch_path}/route")).json()["data"]["qr_url"] == route["qr_url"]

            other = await client.get(other_path)
            assert other.json()["data"]["qr_identity_locked"] is False
            other_edit = await client.patch(other_path, headers={"If-Match": other.headers["etag"]},
                                            json={"batch_code": "0008B"})
            assert other_edit.status_code == 200, other_edit.text
            assert other_edit.json()["data"]["id"] == other_batch["id"]
            assert other_edit.json()["data"]["batch_code"] == "0008B"

    run(check())


def test_preprint_rejects_staff_and_unconfirmed_domains_without_reserving_routes(database_dsn, tmp_path):
    async def check():
        settings = config(tmp_path)
        async with brand_client(database_dsn, settings=settings) as (client, user_id):
            brand = await brand_row(client, "charmast")
            host = brand["planned_domain"]
            _, _, variant = await sample(client, f"{BRANDS}/{brand['id']}")
            production, path = await publication_batch(client, brand, variant, "0001")
            trial, trial_path = await publication_batch(client, brand, variant, "0002", usage="test")
            valid = preprint_request([production["id"]], host, "single")
            mixed = preprint_request([production["id"], trial["id"]], host)
            wrong_host = preprint_request([production["id"]], "service.orfeika.com", "single")
            assert (await queue_export(client, mixed)).status_code == 409
            assert (await queue_export(client, wrong_host)).status_code == 409
            assert (await queue_export(client, {**valid, "confirmed_hosts": {}})).status_code == 422

            now = datetime.now(timezone.utc)
            editor = StaffSession(uuid4(), user_id, "editor", "普通员工", "editor", "active", 1,
                                  now, now, now + timedelta(hours=1), None)
            app = create_app(replace(settings, database_url=database_dsn))
            app.dependency_overrides[require_staff] = lambda: editor
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as editor_client:
                assert (await queue_export(editor_client, valid)).status_code == 403
            for batch_path in (path, trial_path):
                response = await client.get(f"{batch_path}/route")
                assert response.json()["data"]["route_id"] is None
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute("SELECT count(*) FROM public.background_jobs WHERE kind = %s", (QR_JOB,)).fetchone() == (0,)

    run(check())
