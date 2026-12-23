from contextlib import AsyncExitStack
from uuid import uuid4

import psycopg

from test_batch_attachments import attachment, upload_file
from test_batch_links import brand_row
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS, brand_client
from test_brand_scan_templates import create_code, version
from test_catalog_entries import create
from test_file_library import FILES, config, pdf_bytes, png_bytes
from test_staff_authentication import database_dsn, run


def test_template_file_inheritance(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path), super_admin=True) as (client, _), AsyncExitStack() as stack:
            reviewer = await other_admin(client, client._transport, stack, "template-file-reviewer")
            brand = (await brand_row(client, "charmast"))["id"]
            base = f"{BRANDS}/{brand}"
            template = f"{base}/scan-template"
            model = await create(client, f"{base}/models", brand_model="Template-File-01")
            codes = f"{base}/models/{model['id']}/qr-codes"

            def snapshot(qr):
                with psycopg.connect(database_dsn) as conn:
                    row = conn.execute("""
                        SELECT to_jsonb(m), to_jsonb(q), to_jsonb(p)
                        FROM product_models m JOIN model_qr_codes q ON q.model_id=m.id
                        JOIN model_qr_pages p ON p.qr_id=q.id
                        WHERE m.id=%s AND q.id=%s
                    """, (model["id"], qr["id"])).fetchone()
                    assert row and row[1]["url"] == qr["url"]
                    return row

            old = await create_code(client, codes)
            before = snapshot(old)
            pdf = await upload_file(client, database_dsn, tmp_path, brand, "report.pdf", "application/pdf", pdf_bytes())
            photo = await upload_file(client, database_dsn, tmp_path, brand, "photo.png", "image/png", png_bytes("navy"))
            report = {**attachment(pdf, "Default document"), "role": "report"}
            image = {**attachment(photo, "Default photo"), "role": "product_image"}
            layout = {"default_attachments": [report, image]}

            async def save(items):
                return await client.put(template, headers=version(await client.get(template)),
                                        json={"layout": {"default_attachments": items}})

            async def files(qr):
                page = await client.get(f"{codes}/{qr['id']}/content")
                assert page.status_code == 200, page.text
                data = page.json()["data"]
                assert "default_attachments" not in data["layout"]
                return data["attachments"]

            assert (await save([{**report, "grant_id": str(uuid4())}])).status_code == 409
            assert (await save([{**image, "role": "declaration"}])).status_code == 422
            assert (await save([report, report])).status_code == 422
            preview = await client.post(f"{template}/preview", json={"layout": layout})
            assert preview.status_code == 200, preview.text
            assert "Default document" in preview.json()["data"]["html"]
            draft = await save([report, image])
            assert draft.status_code == 200, draft.text
            refs = await client.get(f"{FILES}/{pdf['file']['id']}/references")
            assert refs.json()["data"]["counts"]["draft"] == 1, refs.text
            path = f"{FILES}/{pdf['file']['id']}"
            denied = await client.delete(path, headers=version(await client.get(path)))
            assert denied.status_code == 409 and "FILE_IN_USE" in denied.text, denied.text
            pending = await client.post(f"{template}/reviews", headers=version(draft))
            assert pending.status_code == 201, pending.text
            assert snapshot(old) == before
            assert not await files(await create_code(client, codes))
            approved = await reviewer.post(f"{template}/reviews/decision", headers=version(pending), json={"decision": "approve"})
            assert approved.status_code == 200, approved.text
            new = await create_code(client, codes)
            assert snapshot(old) == before
            with_files = snapshot(new)
            assert not await files(old)
            inherited = await files(new)
            assert [f["file_version_id"] for f in inherited] == [report["file_version_id"], image["file_version_id"]]
            assert all(f["available"] for f in inherited)
            assert (await save([])).status_code == 200
            assert await files(new) == inherited
            assert await files(await create_code(client, codes)) == inherited
            updated = await client.get(template)
            pending = await client.post(f"{template}/reviews", headers=version(updated))
            approved = await reviewer.post(f"{template}/reviews/decision", headers=version(pending), json={"decision": "approve"})
            assert approved.status_code == 200, approved.text
            assert not await files(await create_code(client, codes))
            assert await files(new) == inherited
            assert snapshot(old) == before
            assert snapshot(new) == with_files

    run(check())
