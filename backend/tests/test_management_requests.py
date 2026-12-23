from asyncio import gather
from contextlib import AsyncExitStack
from uuid import uuid4

import httpx
import psycopg

from app.config import read_settings
from test_batch_links import brand_row, verify_existing_domain
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS
from test_catalog_operation_permissions import catalog_users
from test_staff_authentication import ORIGIN, TEST_DATABASE, database_dsn, run


REQUESTS = "/api/v1/admin-change-requests"


async def submit(client, request_type, key=None, **fields):
    return await client.post(
        REQUESTS,
        headers={"Idempotency-Key": key or uuid4().hex},
        json={"request_type": request_type, "reason": "测试业务理由", **fields},
    )


async def process(client, row, decision, note=None):
    path = "apply" if decision == "apply" else "decision"
    body = {"note": note}
    if path == "decision":
        body["decision"] = decision
    return await client.post(f"{REQUESTS}/{row['id']}/{path}", headers={"If-Match": f'"{row["version"]}"'}, json=body)


def test_management_request_brand_approval_privacy_and_atomicity(database_dsn):
    async def check():
        async with catalog_users(database_dsn, super_admin=True) as (admin, editor, _), AsyncExitStack() as stack:
            transport = editor._transport
            reviewer = await other_admin(admin, transport, stack, "management-reviewer")
            anonymous = await stack.enter_async_context(httpx.AsyncClient(transport=transport, base_url=ORIGIN))
            assert (await anonymous.get(REQUESTS)).status_code == 401
            code = f"change-{uuid4().hex[:12]}"
            brand = {"code": code, "internal_name": "审批后建档"}
            key = uuid4().hex
            sent = await submit(editor, "brand_create", key, brand=brand)
            assert sent.status_code == 201, sent.text
            row = sent.json()["data"]
            assert row["state"] == "pending"
            assert sent.headers["ETag"] == '"1"'
            assert (await submit(editor, "brand_create", key, brand=brand)).json()["data"]["id"] == row["id"]
            assert (await submit(editor, "brand_create", key, brand={**brand, "internal_name": "另外一项"})).status_code == 409
            assert (await admin.get(BRANDS, params={"q": code})).json()["data"]["total"] == 0
            assert (await process(editor, row, "approve")).status_code == 403

            outcomes = await gather(process(admin, row, "approve"), process(reviewer, row, "approve"))
            assert sorted(result.status_code for result in outcomes) == [200, 412]
            applied = next(result.json()["data"] for result in outcomes if result.status_code == 200)
            assert applied["state"] == "applied"
            assert applied["implemented_at"]
            assert (await admin.get(BRANDS, params={"q": code})).json()["data"]["total"] == 1
            assert (await editor.get(f"{REQUESTS}/{row['id']}")).json()["data"]["state"] == "applied"
            assert (await editor.get(REQUESTS)).json()["data"]["total"] == 1

            own = (await submit(admin, "brand_create", brand={**brand, "code": code + "-owned"})).json()["data"]
            assert (await editor.get(f"{REQUESTS}/{own['id']}")).status_code == 404
            assert (await editor.get(REQUESTS)).json()["data"]["total"] == 1
            assert (await process(admin, own, "approve")).status_code == 403
            assert (await process(reviewer, own, "reject", " ")).status_code == 422
            rejected = await process(reviewer, own, "reject", "退回补充说明")
            assert rejected.json()["data"]["state"] == "rejected"
            assert (await admin.get(BRANDS, params={"q": code + "-owned"})).json()["data"]["total"] == 0

            target = await admin.get(f"{BRANDS}/{applied['result_brand_id']}")
            path = f"{BRANDS}/{applied['result_brand_id']}"
            update = await submit(editor, "brand_update", brand_id=applied["result_brand_id"], changes={"internal_name": "需要收尾"})
            assert update.status_code == 201, update.text
            assert (await admin.patch(path, headers={"If-Match": target.headers["ETag"]}, json={
                "internal_name": "已有最新内容",
            })).status_code == 200
            conflict = await process(admin, update.json()["data"], "approve")
            assert conflict.status_code == 200 and conflict.json()["data"]["state"] == "conflict"
            assert (await admin.get(path)).json()["data"]["internal_name"] == "已有最新内容"

            latest = (
                await submit(editor, "brand_update", brand_id=applied["result_brand_id"], changes={"internal_name": "已确认修改"})
            ).json()["data"]
            assert (await process(admin, latest, "approve")).json()["data"]["state"] == "applied"
            assert (await admin.get(path)).json()["data"]["internal_name"] == "已确认修改"
            removal = (await submit(editor, "brand_delete", brand_id=applied["result_brand_id"])).json()["data"]
            assert (await admin.get(path)).status_code == 200
            assert (await process(admin, removal, "approve")).json()["data"]["state"] == "applied"
            assert (await admin.get(path)).status_code == 404

            protected_brand = await brand_row(admin, "charmast")
            verify_existing_domain(database_dsn, protected_brand["id"])
            denied = await submit(editor, "brand_delete", brand_id=protected_brand["id"])
            assert denied.status_code == 201, denied.text
            denial = await process(admin, denied.json()["data"], "approve")
            assert denial.json()["data"]["state"] == "conflict"
            assert (await admin.get(f"{BRANDS}/{protected_brand['id']}")).status_code == 200

            with psycopg.connect(database_dsn) as connection:
                audit = connection.execute("""
                    SELECT action, changes::text, reason FROM public.audit_events
                    WHERE object_kind = 'management_request' AND object_id = %s
                    ORDER BY occurred_at, id
                """, (row["id"],)).fetchall()
                assert {event[0] for event in audit} == {
                    "management_request_submit", "management_request_approve", "management_request_apply",
                }
                assert all("测试业务理由" not in event[1] and event[2] is None for event in audit)

    run(check())


def test_two_devices_same_employee_one_pending_request(database_dsn):
    from test_catalog_operation_permissions import login

    async def check():
        async with catalog_users(database_dsn) as (admin, _, _), AsyncExitStack() as stack:
            password = "local-" + uuid4().hex[:24]
            member = await admin.post("/api/v1/team/users", json={"username": "request-editor", "password": password})
            assert member.status_code == 201
            devices = []
            for _ in range(2):
                client = await stack.enter_async_context(httpx.AsyncClient(transport=admin._transport, base_url=ORIGIN))
                await login(client, "request-editor", password)
                devices.append(client)
            brand = await brand_row(admin, "charmast")
            requests = await gather(*(submit(device, "brand_update", brand_id=brand["id"],
                                             target_version=brand["version"], changes={"description": "同一调整"})
                                      for device in devices))
            assert sorted(item.status_code for item in requests) == [201, 409]
            for client in devices:
                rows = (await client.get(REQUESTS, params={"mine": True})).json()["data"]
                assert rows["total"] == 1
            independent = await brand_row(admin, "veger")
            assert (await submit(devices[0], "brand_update", brand_id=independent["id"],
                                 changes={"description": "不同对象"})).status_code == 201
    run(check())


def test_requested_deletions_keep_business_guards(database_dsn, tmp_path):
    from test_batch_attachments import upload_file
    from test_batch_delete_and_audit import make_batch, delete_preview
    from test_catalog_entries import sample
    from test_file_library import config, png_bytes

    async def check():
        async with catalog_users(database_dsn, config(tmp_path)) as (admin, editor, _):
            brand = (await brand_row(admin, "charmast"))["id"]
            path = f"{BRANDS}/{brand}"
            model_path, model, variant = await sample(admin, path)
            batch = await make_batch(admin, path, variant, "R001")

            async def delete(kind, target, version):
                request = await submit(editor, "formal_delete", target_kind=kind, brand_id=brand,
                                       target_id=target, target_version=version,
                                       target_label="删除测试", proposed_description="申请回收")
                assert request.status_code == 201, request.text
                response = await process(admin, request.json()["data"], "approve")
                assert response.status_code == 200, response.text
                return response.json()["data"]["state"]

            assert await delete("model", model["id"], model["version"]) == "conflict"
            preview, _ = await delete_preview(editor, f"{path}/batches/{batch['id']}")
            assert await delete("batch", batch["id"], preview["version"]) == "applied"
            assert await delete("model", model["id"], model["version"]) == "applied"
            assert (await admin.get(model_path)).status_code == 404
            item = (await upload_file(admin, database_dsn, tmp_path, brand, "本机.png", "image/png", png_bytes("red")))["file"]
            assert await delete("file", item["id"], item["version"]) == "applied"
    run(check())


def test_request_retries_competing_applicants_and_withdrawal(database_dsn):
    async def check():
        async with catalog_users(database_dsn) as (admin, editor, _):
            brand = await brand_row(admin, "charmast")
            fields = {"brand_id": brand["id"], "target_version": brand["version"], "changes": {"description": "申请修改"}}
            key = uuid4().hex
            copies = await gather(*(submit(editor, "brand_update", key, **fields) for _ in range(10)))
            assert all(response.status_code == 201 for response in copies)
            assert len({response.json()["data"]["id"] for response in copies}) == 1
            row = copies[0].json()["data"]
            assert (await submit(editor, "brand_update", **fields)).status_code == 409
            assert (await submit(admin, "brand_delete", brand_id=brand["id"])).status_code == 409
            assert (await admin.get(REQUESTS, params={"mine": True})).json()["data"]["total"] == 0
            assert (await editor.get(REQUESTS + "/active")).json()["data"][0]["id"] == row["id"]
            path = f"{REQUESTS}/{row['id']}/withdraw"
            headers = {"If-Match": '"1"'}
            assert (await admin.post(path, headers=headers)).status_code == 403
            withdrawn = await editor.post(path, headers=headers)
            assert withdrawn.status_code == 200 and withdrawn.json()["data"]["state"] == "withdrawn"
            for client, mine, expected in ((editor, True, [row["id"]]), (admin, False, [row["id"]]), (admin, True, [])):
                filtered = await client.get(REQUESTS, params={"state": "withdrawn", "mine": mine})
                assert filtered.status_code == 200, filtered.text
                assert [item["id"] for item in filtered.json()["data"]["items"]] == expected
            assert (await editor.get(REQUESTS, params={"state": "pending"})).json()["data"]["total"] == 0
            assert (await editor.get(REQUESTS, params={"state": "unknown"})).status_code == 422
            assert (await process(admin, row, "approve")).status_code == 412
            assert (await editor.get(REQUESTS + "/active")).json()["data"] == []
            responses = await gather(submit(editor, "brand_update", **fields), submit(admin, "brand_update", **fields))
            assert sorted(r.status_code for r in responses) == [201, 409]
            record = next(r.json()["data"] for r in responses if r.status_code == 201)
            if responses[1].status_code == 201:
                assert (await admin.post(f"{REQUESTS}/{record['id']}/withdraw", headers=headers)).status_code == 200
                record = (await submit(editor, "brand_update", **fields)).json()["data"]
            race = await gather(editor.post(f"{REQUESTS}/{record['id']}/withdraw", headers=headers),
                                process(admin, record, "approve"))
            assert sorted(r.status_code for r in race) == [200, 412]
            result = (await editor.get(f"{REQUESTS}/{record['id']}")).json()["data"]
            current = (await admin.get(f"{BRANDS}/{brand['id']}")).json()["data"]
            assert (current["description"] == "申请修改") == (result["state"] == "applied")
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute("""
                    SELECT count(*) FROM public.audit_events WHERE object_id = %s AND action = 'management_request_withdraw'
                """, (row["id"],)).fetchone()[0] == 1
    run(check())


def test_domain_request_applies_once_and_detects_stale_target(database_dsn):
    async def check():
        async with catalog_users(database_dsn) as (admin, editor, _):
            brand = await brand_row(admin, "charmast")
            host = "service.test-local-brand.com"
            target = {"brand_id": brand["id"], "target_label": host, "proposed_description": "新增"}
            binding = {"host": host, "official_site_url": "https://test-local-brand.com", "platform": "custom"}
            submission = await submit(editor, "domain_change", target_kind="domain_create", binding=binding, **target)
            assert submission.status_code == 201, submission.text
            row = submission.json()["data"]
            assert (await process(admin, row, "approve")).json()["data"]["state"] == "applied"
            assert (await process(admin, row, "approve")).status_code == 412
            site = (await admin.get("/api/v1/brand-domains", params={"host": host})).json()["data"]["items"][0]
            assert site["state"] == "pending" and not site["active_for_new_routes"]
            change = dict(target, target_kind="domain_update", target_version=site["version"], target_id=site["id"],
                          binding={"platform": "wordpress"})
            req = (await submit(editor, "domain_change", **change)).json()["data"]
            path = f"{BRANDS}/{brand['id']}/domains/{site['id']}"
            direct = await admin.patch(path, headers={"If-Match": f'"{site["version"]}"'}, json={"platform": "shopify"})
            assert direct.status_code == 200
            conflict = (await process(admin, req, "approve")).json()["data"]
            assert conflict["state"] == "conflict" and conflict["latest_values"]["platform"] == "shopify"
            assert (await submit(editor, "domain_change", **change)).status_code == 412
            change["target_version"] = direct.json()["data"]["version"]
            req = (await submit(editor, "domain_change", **change)).json()["data"]
            assert (await process(admin, req, "approve")).json()["data"]["state"] == "applied"
            assert (await admin.get(path)).json()["data"]["platform"] == "wordpress"
    run(check())


def test_management_request_manual_application_requires_approval(database_dsn):
    settings = read_settings({"DATABASE_URL": TEST_DATABASE, "PBDMPS_MANAGEMENT_REQUEST_TYPES": "domain_change"})

    async def check():
        async with catalog_users(database_dsn, settings) as (admin, editor, _):
            assert (await editor.get(REQUESTS)).json()["data"]["enabled_types"] == ["domain_change"]
            assert (await submit(editor, "security_change", target_label="系统设置", proposed_description="更换管理员")).status_code == 403
            request = await submit(editor, "domain_change", target_label="示例品牌域名", proposed_description="调整审核后的域名绑定")
            assert request.status_code == 201, request.text
            row = request.json()["data"]
            assert (await process(admin, row, "apply", "登记完成")).status_code == 409
            approved = await process(admin, row, "approve")
            assert approved.status_code == 200, approved.text
            ready = approved.json()["data"]
            assert ready["state"] == "approved" and ready["implemented_at"] is None
            assert (await process(editor, ready, "apply", "登记完成")).status_code == 403
            assert (await process(admin, ready, "apply", "  ")).status_code == 422
            applied = await process(admin, ready, "apply", "管理员确认已完成变更")
            assert applied.status_code == 200, applied.text
            result = applied.json()["data"]
            assert result["state"] == "applied" and result["implemented_at"]
            assert (await process(admin, ready, "apply", "重试")).status_code == 412
            assert (await editor.get(REQUESTS, params={"state": "applied"})).json()["data"]["total"] == 1

    run(check())
