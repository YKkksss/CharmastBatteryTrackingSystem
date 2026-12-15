from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import psycopg

from login_helpers import password_login
from test_batch_links import brand_row
from test_brand_configuration import BRANDS, brand_client
from test_staff_authentication import ORIGIN, database_dsn, run


def test_staff_read_and_admin_record_search_console_by_brand(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (admin, _):
            first = await brand_row(admin, "charmast")
            second = await brand_row(admin, "veger")
            first_path = f"{BRANDS}/{first['id']}/seo-settings"
            second_path = f"{BRANDS}/{second['id']}/seo-settings"
            host, other_host = "service.first.example.test", "service.second.example.test"
            now = datetime.now(timezone.utc)
            with psycopg.connect(database_dsn) as connection:
                for brand, domain in ((first, host), (second, other_host)):
                    connection.execute("""
                        INSERT INTO public.brand_domains
                            (brand_id, host, official_site_url, state, dns_verified_at, tls_verified_at, tls_expires_at)
                        VALUES (%s, %s, 'https://example.test', 'verified', %s, %s, %s)
                    """, (brand["id"], domain, now, now, now + timedelta(days=30)))

            password = "test-" + uuid4().hex[:24]
            member = await admin.post("/api/v1/team/users", json={"username": "seo-reader", "password": password})
            assert member.status_code == 201, member.text
            async with httpx.AsyncClient(transport=admin._transport, base_url=ORIGIN) as reader:
                unauthenticated = await reader.get(first_path)
                assert (unauthenticated.status_code, unauthenticated.headers["x-robots-tag"]) == (401, "noindex")
                token = (await reader.get("/api/v1/auth/csrf")).json()["data"]["csrf_token"]
                session = await password_login(reader, headers={"Origin": ORIGIN, "X-CSRF-Token": token},
                                            json={"username": "seo-reader", "password": password})
                assert session.status_code == 200, session.text
                token = (await reader.get("/api/v1/auth/csrf")).json()["data"]["csrf_token"]
                initial = await reader.get(first_path)
                assert initial.status_code == 200 and initial.headers["etag"] == '"1"'
                data = initial.json()["data"]
                assert data["batch_noindex"] and not data["support_enabled"] and not data["support_indexable"]
                assert data["verified_hosts"] == [host] and data["verification_status"] == "not_started"
                write = await reader.patch(first_path, headers={"Origin": ORIGIN, "X-CSRF-Token": token, "If-Match": '"1"'},
                                           json={"verification_status": "pending"})
                assert write.status_code == 403

            etag = initial.headers["etag"]
            headers = {"If-Match": etag}
            assert (await admin.patch(first_path, json={"verification_status": "pending"})).status_code == 428
            assert (await admin.patch(first_path, headers=headers, json={"verification_status": "verified"})).status_code == 422
            wrong_host = await admin.patch(first_path, headers=headers, json={"verification_host": other_host})
            assert wrong_host.status_code == 422
            for invalid in ({"batch_noindex": False}, {"support_enabled": True}, {"support_indexable": True}):
                early = await admin.patch(first_path, headers=headers, json=invalid)
                assert (early.status_code, early.json()["code"]) == (409, "FEATURE_NOT_ENABLED")

            payload = {"verification_status": "verified", "verification_host": host, "verification_note": "核验样例 #A-01"}
            saved = await admin.patch(first_path, headers=headers, json=payload)
            assert saved.status_code == 200 and saved.headers["etag"] == '"2"', saved.text
            assert {key: saved.json()["data"][key] for key in payload} == payload
            assert (await admin.patch(first_path, headers=headers, json={"verification_status": "pending"})).status_code == 412
            replay = await admin.patch(first_path, headers={"If-Match": saved.headers["etag"]}, json=payload)
            assert replay.status_code == 200 and replay.headers["etag"] == saved.headers["etag"]
            other = (await admin.get(second_path)).json()["data"]
            assert other["verification_status"] == "not_started" and not other["verification_host"] and not other["verification_note"]
            assert other["verified_hosts"] == [other_host]
            audit = await admin.get("/api/v1/audit-events", params={"brand_id": first["id"], "action": "brand_seo_settings_update"})
            assert audit.status_code == 200 and audit.json()["data"]["total"] == 1, audit.text
            assert payload["verification_note"] not in audit.text

    run(check())
