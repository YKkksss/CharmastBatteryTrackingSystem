from contextlib import asynccontextmanager
from dataclasses import replace
from functools import partial
from uuid import uuid4

import httpx
import psycopg

from login_helpers import password_login
from app.config import read_settings
from app.main import create_app
from app.modules.auth.bootstrap import bootstrap_administrator
from app.modules.auth.super_admin import assign_super_admin
from app.modules.catalog import qr_tasks
from app.modules.catalog.qr_links import QR_JOB
from app.worker import run_one
from test_batch_delete_and_audit import reserve_address
from test_batch_links import brand_row, verify_existing_domain
from test_batch_publication import publication_batch, read_preview, submit
from test_brand_configuration import BRANDS
from test_catalog_entries import sample
from test_file_library import config
from test_model_import import confirmed, preview_product
from test_qr_exports import EXPORTS, RUNS
from test_staff_authentication import ORIGIN, TEST_DATABASE, database_dsn, run


async def csrf_headers(client):
    response = await client.get("/api/v1/auth/csrf")
    assert response.status_code == 200, response.text
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["data"]["csrf_token"]}


async def login(client, name, password):
    result = await password_login(client, headers=await csrf_headers(client), json={
        "username": name, "password": password,
    })
    assert result.status_code == 200, result.text
    client.headers.update(await csrf_headers(client))


@asynccontextmanager
async def catalog_users(dsn, settings=None, *, super_admin=False):
    admin_password = "local-" + uuid4().hex[:24]
    editor_password = "local-" + uuid4().hex[:24]
    bootstrap_administrator(dsn, "catalog-admin", "目录管理员", admin_password)
    if super_admin:
        assign_super_admin(dsn, "catalog-admin")
    app = create_app(replace(settings or read_settings({"DATABASE_URL": TEST_DATABASE}), database_url=dsn))
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url=ORIGIN) as admin,
        httpx.AsyncClient(transport=transport, base_url=ORIGIN) as editor,
    ):
        await login(admin, "catalog-admin", admin_password)
        created = await admin.post("/api/v1/team/users", json={"username": "catalog-editor", "password": editor_password})
        assert created.status_code == 201, created.text
        await login(editor, "catalog-editor", editor_password)
        yield admin, editor, created.json()["data"]["id"]


async def grant(admin, user_id, *codes):
    path = f"/api/v1/team/users/{user_id}/permissions"
    current = (await admin.get(path)).json()["data"]
    response = await admin.put(path, json={"version": current["version"], "permissions": list(codes)})
    assert response.status_code == 200, response.text


def test_import_checks_each_model_color_and_batch_write_before_mutation(database_dsn):
    async def check():
        async with catalog_users(database_dsn) as (admin, editor, user_id):
            brand = await brand_row(admin, "charmast")
            prefix = f"{BRANDS}/{brand['id']}"
            models = f"{prefix}/models"
            required = ("model.import", "model.create", "model.content.edit")
            await grant(admin, user_id, *required)
            row = await preview_product(editor, models, "黑色")
            assert any("新增颜色" in issue and "建档批次" in issue for issue in row["errors"])
            rejected = await editor.post(
                f"{models}/import", json={"items": [confirmed(row)]}, headers={"Idempotency-Key": uuid4().hex},
            )
            assert rejected.status_code == 403, rejected.text
            assert set(rejected.json()["details"]["missing_permissions"]) == {"variant.create", "batch.create"}
            model_with_color = await editor.post(
                models, json={"brand_model": "手工创建", "color_names": ["银色"]}, headers={"Idempotency-Key": uuid4().hex},
            )
            assert model_with_color.status_code == 403, model_with_color.text
            assert (await editor.get(models)).json()["data"]["total"] == 0
            assert (await editor.get(f"{prefix}/batches")).json()["data"]["total"] == 0

            await grant(admin, user_id, *required, "variant.create", "batch.create")
            row = await preview_product(editor, models, "黑色")
            assert not row["errors"] and row["planned_batch_count"] == 1
            await grant(admin, user_id, *required, "variant.create")
            denied = await editor.post(
                f"{models}/import", json={"items": [confirmed(row)]}, headers={"Idempotency-Key": uuid4().hex},
            )
            assert denied.status_code == 403 and denied.json()["details"]["missing_permissions"] == ["batch.create"]
            assert (await editor.get(models)).json()["data"]["total"] == 0

            row = await preview_product(editor, models, "")
            result = await editor.post(
                f"{models}/import", json={"items": [confirmed(row)]}, headers={"Idempotency-Key": uuid4().hex},
            )
            assert result.status_code == 201, result.text
            assert (await editor.get(f"{prefix}/batches")).json()["data"]["total"] == 0

    run(check())


def test_qr_editor_is_limited_to_issued_routes_and_worker_rechecks_grant(database_dsn, tmp_path, monkeypatch):
    settings = replace(config(tmp_path), publication_review_required=False, emergency_publication_languages={"charmast": ("en",)})
    monkeypatch.setattr(qr_tasks, "verify_online", lambda *args, **kwargs: {"sample_http_status": 200})

    def work():
        handler = partial(
            qr_tasks.build_qr_export, root=tmp_path, publication_root=tmp_path, verify_port=443, verify_ca_file=None,
        )
        with psycopg.connect(database_dsn, autocommit=True) as connection:
            assert run_one(connection, {QR_JOB: handler})

    async def queue(client, body):
        return await client.post(EXPORTS, json=body, headers={"Idempotency-Key": uuid4().hex})

    async def check():
        async with catalog_users(database_dsn, settings) as (admin, editor, user_id):
            brand = await brand_row(admin, "charmast")
            verify_existing_domain(database_dsn, brand["id"])
            _, _, variant = await sample(admin, f"{BRANDS}/{brand['id']}")
            batch, path = await publication_batch(admin, brand, variant, "0020", basic={"rated_voltage": "3.7 V"})
            fixed, _ = await reserve_address(admin, brand, batch)
            confirmation = await submit(admin, path, await read_preview(admin, path))
            assert confirmation.status_code == 201, confirmation.text
            head = confirmation.json()["data"]["id"]
            with psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    INSERT INTO public.batch_publication_heads
                        (brand_id, batch_id, confirmation_id, generation, manifest_sha256, activated_at, verified_at)
                    VALUES (%s, %s, %s, 1, %s, now(), now())
                """, (brand["id"], batch["id"], head, "a" * 64))
                connection.execute("UPDATE public.batch_routes SET ever_served = true WHERE batch_id = %s", (batch["id"],))
                connection.execute("""
                    UPDATE public.background_jobs SET state = 'succeeded', finished_at = now()
                    WHERE id = (SELECT publication_job_id FROM public.emergency_publication_confirmations WHERE id = %s)
                """, (head,))

            await grant(admin, user_id, "qr.export.single")
            body = {"delivery": "single", "selection": {"batch_ids": [batch["id"]]}}
            assert (await editor.get(f"/api/v1/batch-links/{batch['id']}")).status_code == 200
            blocked = await queue(editor, body)
            assert blocked.status_code == 409 and blocked.json()["code"] == "QR_NOT_READY"
            blocked = await queue(editor, {**body, "delivery": "package"})
            assert blocked.status_code == 403 and blocked.json()["details"]["missing_permissions"] == ["qr.export.bulk"]
            blocked = await queue(editor, {
                **body, "purpose": "preprint", "confirmed_hosts": {batch["id"]: fixed["qr_url"].split("/")[2]},
            })
            assert blocked.status_code == 403 and blocked.json()["code"] == "ACCESS_DENIED"

            issued = await queue(admin, body)
            assert issued.status_code == 202, issued.text
            work()
            issued_run = issued.json()["data"]["resource_id"]
            assert (await admin.get(f"{EXPORTS}/{issued_run}")).json()["data"]["state"] == "succeeded"
            assert (await editor.get(f"{EXPORTS}/{issued_run}")).status_code == 404
            queued = await queue(editor, body)
            assert queued.status_code == 202, queued.text
            employee_run = queued.json()["data"]["resource_id"]
            await grant(admin, user_id)
            work()
            assert (await editor.get(f"{EXPORTS}/{employee_run}")).status_code == 403
            assert (await editor.get(f"{RUNS}/{employee_run}/qr-artifacts/batch.png")).status_code == 403
            with psycopg.connect(database_dsn) as connection:
                failure = connection.execute(
                    "SELECT state, last_error FROM public.background_jobs WHERE id = %s", (employee_run,),
                ).fetchone()
                assert failure == ("failed", "QR_ACCESS_CHANGED")

    run(check())
