from functools import partial
from hashlib import sha256
from os import name
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import psycopg
import pytest

from app.modules.catalog import publication_verification, publication_worker
from app.modules.catalog.publication_store import ReleaseRoute, current_release
from app.worker import run_one
from test_batch_attachments import attachment, put_attachments, upload_file
from test_batch_delete_and_audit import reserve_address
from test_batch_links import brand_row, verify_existing_domain
from test_batch_publication import publication_batch, read_preview, submit
from test_brand_configuration import BRANDS
from test_catalog_entries import sample
from test_catalog_operation_permissions import catalog_users
from test_file_library import config, pdf_bytes
from test_staff_authentication import database_dsn, run


@pytest.mark.skipif(name != "posix", reason="发布进程使用 Linux Compose 发布卷")
def test_rollback_verifies_frozen_artifacts_before_switch_and_keeps_the_fixed_link(database_dsn, tmp_path, monkeypatch):
    root = tmp_path / "published"
    root.mkdir()
    file_root = tmp_path / "files"
    settings = config(file_root, publication_review_required=False, emergency_publication_languages={"charmast": ("en",)})
    handler = partial(publication_worker.build_publication, file_root=file_root, publication_root=root)
    active_before_rollback = None
    fail_stage = False
    observations = []

    def verify_bytes(route, path, resource, media_type, size, expected_hash, **options):
        pointer = current_release(root, route)
        if token := options.get("probe_token"):
            assert pointer == active_before_rollback
            pointer = route.active(root / "verification" / token).resolve(strict=True)
            observations.append(resource["kind"])
            if fail_stage:
                raise publication_verification.OnlineVerificationError("PUBLICATION_ONLINE_UNREACHABLE", resource)
        source = {
            "page": pointer / "index.html",
            "language": pointer / "en.html",
            "attachment": pointer / "files" / Path(path).name,
        }[resource["kind"]]
        data = source.read_bytes()
        assert len(data) == size and sha256(data).hexdigest() == expected_hash

    monkeypatch.setattr(publication_verification, "verify_response", verify_bytes)

    def work():
        with psycopg.connect(database_dsn, autocommit=True) as connection:
            assert run_one(connection, {publication_worker.PUBLICATION_JOB: handler})

    async def publish(client, path):
        response = await submit(client, path, await read_preview(client, path))
        assert response.status_code == 201, response.text
        work()
        return response.json()["data"]["id"]

    async def history(client, path):
        response = await client.get(f"{path}/publication-history")
        assert response.status_code == 200, response.text
        return response.json()["data"]

    async def set_attachments(client, path, items):
        endpoint = f"{path}/draft/attachments"
        draft = await client.get(endpoint)
        assert draft.status_code == 200, draft.text
        return await put_attachments(client, endpoint, draft.json()["data"]["version"], items)

    async def check():
        nonlocal active_before_rollback, fail_stage
        async with catalog_users(database_dsn, settings=settings) as (admin, editor, _):
            brand = await brand_row(admin, "charmast")
            _, _, variant = await sample(admin, f"{BRANDS}/{brand['id']}")
            batch, path = await publication_batch(admin, brand, variant, "ROLLBACK-CASE", basic={"rated_voltage": "3.7 V"})
            verify_existing_domain(database_dsn, brand["id"])
            fixed, _ = await reserve_address(admin, brand, batch)
            address = urlsplit(fixed["canonical_url"])
            route = ReleaseRoute(address.netloc, address.path)
            report = await upload_file(admin, database_dsn, file_root, brand["id"], "first.pdf", "application/pdf", pdf_bytes())
            await set_attachments(admin, path, [attachment(report, "First report")])

            first = await publish(admin, path)
            first_release = current_release(root, route)
            first_html = (first_release / "index.html").read_bytes()
            first_files = {p.name: p.read_bytes() for p in (first_release / "files").iterdir()}
            assert b"3.7 V" in first_html and len(first_files) == 1
            details = await admin.get(f"{path}/publication-history/{first}")
            assert details.status_code == 200, details.text
            assert details.json()["data"]["snapshot"]["basic_info"] == [{"key": "rated_voltage", "value": "3.7 V"}]

            await set_attachments(admin, path, [])
            batch_view = await admin.get(path)
            update = await admin.patch(path, headers={"If-Match": batch_view.headers["ETag"]}, json={
                "basic_info": {"rated_voltage": "3.9 V"},
            })
            assert update.status_code == 200, update.text
            second = await publish(admin, path)
            active_before_rollback = current_release(root, route)
            assert active_before_rollback.name == UUID(second).hex
            assert (await history(editor, path))["active_generation"] == 2
            current = (await history(admin, path))["items"]
            assert [(item["id"], item["active"]) for item in current] == [(second, True), (first, False)]

            rollback_path = f"{path}/publication-history/{first}/rollback"
            payload = {"reason": "恢复已核对的电压和证书", "expected_generation": 2}
            key = uuid4().hex
            headers = {"Idempotency-Key": key}
            forbidden = await editor.post(rollback_path, json=payload, headers=headers)
            assert forbidden.status_code == 403
            stale = await admin.post(rollback_path, json={**payload, "expected_generation": 1}, headers=headers)
            assert stale.status_code == 409 and stale.json()["code"] == "PUBLICATION_GENERATION_CONFLICT"
            response = await admin.post(rollback_path, json=payload, headers=headers)
            assert response.status_code == 202, response.text
            queued = response.json()["data"]
            repeat = await admin.post(rollback_path, json=payload, headers=headers)
            assert repeat.status_code == 202 and repeat.json()["data"]["job_id"] == queued["job_id"]
            conflict = await admin.post(rollback_path, json={**payload, "reason": "其他原因"}, headers=headers)
            assert conflict.status_code == 409 and conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"
            assert current_release(root, route) == active_before_rollback

            fail_stage = True
            work()
            failed = await history(admin, path)
            assert failed["job"]["state"] == "failed" and failed["total"] == 2
            assert current_release(root, route) == active_before_rollback
            fail_stage = False
            retried = await admin.post(f"{path}/publication-confirmations/{queued['confirmation_id']}/retry")
            assert retried.status_code == 202, retried.text
            work()
            restored = current_release(root, route)
            assert restored.name == UUID(queued["confirmation_id"]).hex
            assert (restored / "index.html").read_bytes() == first_html
            assert {p.name: p.read_bytes() for p in (restored / "files").iterdir()} == first_files
            assert observations == ["page", "page", "language", "attachment"]
            assert (first_release / "index.html").read_bytes() == first_html
            latest = await history(admin, path)
            assert (latest["active_generation"], latest["total"], latest["public_url"]) == (3, 3, fixed["canonical_url"])
            assert latest["items"][0]["rollback_source_id"] == first
            assert latest["items"][0]["reason"] == payload["reason"]
            assert latest["items"][0]["kind"] == "rollback"
            draft = await read_preview(admin, path)
            assert draft["basic_info"] == [{"key": "rated_voltage", "value": "3.9 V"}]
            with psycopg.connect(database_dsn) as connection:
                audited = connection.execute("""
                    SELECT reason, changes->'before', changes->'after'
                    FROM public.audit_events WHERE action = 'batch_publication_rollback_request'
                """).fetchall()
            assert audited == [(payload["reason"], {"confirmation_id": second, "generation": 2},
                                {"confirmation_id": queued["confirmation_id"], "generation": 3})]

    run(check())
