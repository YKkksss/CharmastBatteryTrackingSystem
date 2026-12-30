import csv
from io import BytesIO, StringIO
from time import perf_counter
from uuid import uuid4

import httpx
import psycopg
from openpyxl import load_workbook

from app.modules.catalog import visit_report_routes

from test_batch_links import brand_row
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_catalog_operation_permissions import catalog_users
from test_page_permissions_routes import grant_pages
from test_staff_authentication import ORIGIN, database_dsn, run


REPORT = "/api/v1/analytics/visits"
EXPORT = "/api/v1/analytics/exports"
OPTIONS = "/api/v1/analytics/options"
RANGE = {"from_date": "2026-04-01", "to_date": "2026-04-08"}


def seed_visits(dsn):
    with psycopg.connect(dsn) as connection:
        brands = dict(connection.execute("SELECT code, id FROM public.brand_workspaces").fetchall())
        connection.execute("""
            UPDATE public.visit_statistics_settings SET
                enabled_at = '2026-04-01T03:00:00Z', coverage_start = '2026-04-02',
                processed_through_at = '2026-04-06T04:00:00Z'
        """)
        connection.execute("INSERT INTO public.visit_statistics_partial_days VALUES ('2026-04-05')")
        models = {code: uuid4() for code in brands}
        batch, qr = uuid4(), uuid4()
        rows = [
            ("2026-04-03", brands[code], models[code], batch if code == "charmast" else uuid4(), None, "direct", "US", "en", "chrome", "desktop", 4, 1)
            for code in brands
        ]
        rows += [
            ("2026-04-03", brands["charmast"], models["charmast"], None, qr, "qr", "US", "fr", "firefox", "mobile", 3, 1),
            ("2026-04-04", brands["charmast"], models["charmast"], batch, None, "qr", "CN", "en", "chrome", "desktop", 2, 2),
            ("2026-04-05", brands["charmast"], models["charmast"], batch, None, "qr", "unknown", "en", "other", "desktop", 1, None),
        ]
        with connection.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO public.public_visit_daily (
                    visit_date, brand_id, model_id, batch_id, model_qr_id, source, region,
                    language, browser, device, pv, visitor_bitmap
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, COALESCE(set_bit(B'0'::bit(16384), %s, 1), B'0'::bit(16384)))
            """, rows)
    return brands, models, batch, qr


def test_staff_report_export_filters_and_coverage(database_dsn, monkeypatch):
    async def check():
        async with catalog_users(database_dsn) as (admin, editor, user_id):
            await grant_pages(admin, user_id, ("page.analytics",))
            async with httpx.AsyncClient(transport=editor._transport, base_url=ORIGIN) as anonymous:
                for url in (REPORT, OPTIONS, EXPORT):
                    assert (await anonymous.get(url, params=RANGE)).status_code in (401, 405)
                assert (await anonymous.post(EXPORT, headers={"Origin": ORIGIN}, json=RANGE)).status_code == 401

            disabled = (await editor.get(REPORT, params=RANGE)).json()["data"]
            assert disabled["enabled_at"] is None
            assert disabled["totals"]["pv"] is None
            assert all(item["coverage"] == "not_collected" for item in disabled["trend"])

            brands, models, batch, qr = seed_visits(database_dsn)
            response = await editor.get(REPORT, params={**RANGE, "group_by": "brand", "page_size": 2})
            assert response.status_code == 200, response.text
            report = response.json()["data"]
            assert response.headers["cache-control"] == "no-store"
            assert report["total"] == len(brands) == 3
            assert len(report["items"]) == 2
            assert report["enabled_at"] == "2026-04-01T03:00:00+00:00"
            assert report["retention_start"] == "2026-04-02"
            assert report["processed_through_at"] == "2026-04-06T04:00:00+00:00"
            assert report["totals"] == {"pv": 18, "uv": None, "uv_available": False, "coverage": "partial"}
            assert [(item["pv"], item["coverage"]) for item in report["trend"]] == [
                (None, "not_collected"), (0, "complete"), (15, "complete"), (2, "complete"),
                (1, "partial"), (None, "partial"), (None, "not_collected"),
            ]
            assert report["trend"][2]["uv"] == 3

            path = f"/api/v1/brands/{brands['charmast']}/analytics/visits"
            params = {**RANGE, "model_id": str(models["charmast"]), "group_by": "source", "to_date": "2026-04-05"}
            response = await editor.get(path, params=params)
            assert response.status_code == 200, response.text
            single_brand = response.json()["data"]
            assert [(item["key"], item["pv"], item["uv"]) for item in single_brand["items"]] == [
                ("qr", 5, 2), ("direct", 4, 1),
            ]
            assert single_brand["totals"]["uv"] == 2
            assert (await editor.get(REPORT, params={**RANGE, "from_date": "2026-04-08"})).status_code == 422
            assert (await editor.get(REPORT, params={**RANGE, "brand_id": str(uuid4())})).status_code == 404

            combinations = [
                ({"qr_key": f"model:{qr}", "region": "US", "language": "fr", "browser": "firefox", "device": "mobile"}, 3),
                ({"qr_key": f"batch:{batch}", "batch_id": str(batch), "source": "qr", "region": "CN"}, 2),
                ({"qr_key": f"batch:{batch}", "source": "direct"}, 0),
            ]
            for filters, expected in combinations:
                query = {**params, "from_date": "2026-04-02", **filters}
                result = await editor.get(path, params=query)
                assert result.status_code == 200, result.text
                assert result.json()["data"]["totals"]["pv"] == expected

            for group in ("day", "model", "batch", "qr", "region", "language", "browser", "device"):
                result = await editor.get(path, params={**params, "group_by": group})
                assert result.status_code == 200, (group, result.text)
                assert result.json()["data"]["items"], group

            region = await editor.get(OPTIONS, params={**RANGE, "kind": "region", "brand_id": str(brands["charmast"])})
            assert {item["value"]: item["label"] for item in region.json()["data"]} == {
                "CN": "CN", "US": "US", "unknown": "unknown",
            }
            for kind in ("model", "batch", "qr"):
                result = await editor.get(OPTIONS, params={**RANGE, "kind": kind})
                assert result.status_code == 200, (kind, result.text)

            monkeypatch.setattr(visit_report_routes, "MAX_EXPORT_ROWS", len(brands))
            export_params = {**RANGE, "group_by": "brand"}
            download = await editor.post(EXPORT, json={**export_params, "format": "csv"})
            assert download.status_code == 200, download.text
            assert download.headers["cache-control"] == "private, no-store"
            rows = list(csv.reader(StringIO(download.content.decode("utf-8-sig"))))
            assert ["2026-04-01", "2026-04-01", "", "", "未采集", "留存范围外"] in rows
            assert [str(brands["charmast"]), "charmast", "10", "", "部分覆盖", ""] in rows
            assert "visitor_bitmap" not in download.text

            download = await editor.post(EXPORT, json={**export_params, "format": "xlsx"})
            assert download.status_code == 200
            with BytesIO(download.content) as file:
                workbook = load_workbook(file, read_only=True)
                assert workbook.sheetnames == ["统计口径", "访问趋势", "维度明细"]
                assert list(workbook["维度明细"].values)[1][1:4] == ("charmast", 10, None)
                workbook.close()

            monkeypatch.setattr(visit_report_routes, "MAX_EXPORT_ROWS", len(brands) - 1)
            overflow = await editor.post(EXPORT, json=export_params)
            assert overflow.status_code == 422
            assert overflow.json()["code"] == "ANALYTICS_EXPORT_LIMIT"

            user_path = f"/api/v1/team/users/{user_id}"
            user = (await admin.get(f"{user_path}/permissions")).json()["data"]
            result = await admin.patch(f"{user_path}/access", json={
                "version": user["version"], "role": "editor", "status": "disabled",
            })
            assert result.status_code == 200, result.text
            assert (await editor.get(REPORT, params=RANGE)).status_code == 401

    run(check())


def test_visit_report_three_brand_query_capacity(database_dsn):
    async def check():
        async with catalog_users(database_dsn) as (admin, _editor, _user_id):
            with psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    UPDATE public.visit_statistics_settings SET
                        enabled_at = '2026-04-01T03:00:00Z', coverage_start = '2026-04-02',
                        processed_through_at = '2026-05-02T16:00:00Z'
                """)
                connection.execute("""
                    INSERT INTO public.public_visit_daily (
                        visit_date, brand_id, model_id, batch_id, source, region,
                        language, browser, device, pv, visitor_bitmap
                    )
                    SELECT day::date, brand.id, md5(brand.id::text || (sample.n % 100)::text)::uuid,
                        md5(brand.id::text || sample.n::text)::uuid,
                        'direct', 'US', 'en', 'chrome', 'desktop', 10, set_bit(B'0'::bit(16384), sample.n, 1)
                    FROM public.brand_workspaces brand
                    CROSS JOIN generate_series('2026-04-02'::date, '2026-04-21'::date, '1 day') day
                    CROSS JOIN generate_series(1, 2000) sample(n)
                """)
                connection.execute("ANALYZE public.public_visit_daily")

            start = perf_counter()
            result = await admin.get(REPORT, params={
                "from_date": "2026-04-02", "to_date": "2026-04-22", "group_by": "batch", "page": 30,
            }, timeout=15)
            elapsed = perf_counter() - start
            assert result.status_code == 200, result.text
            data = result.json()["data"]
            assert data["coverage"] == "complete"
            assert data["total"] == 6000
            assert data["totals"]["pv"] == 1_200_000
            assert len(data["items"]) == 20
            print(f"120,000 daily rows, 6,000 groups, 1,200,000 PV: {elapsed:.3f}s")

    run(check())


def test_model_filter_labels_keep_ids_and_omit_empty_factory(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            expected = {}
            for name, factory in (("CM100", "F001"), ("CM100", "F002"), ("CM200", "")):
                model = await create(client, f"{BRANDS}/{brand['id']}/models", brand_model=name, factory_model=factory,
                                     model_key=factory or name)
                label = f"{name}（{factory}）" if factory else name
                expected[model["id"]] = f"{label} · {brand['internal_name']}"
            result = await client.get(OPTIONS, params={**RANGE, "kind": "model", "brand_id": brand["id"]})
            assert result.status_code == 200, result.text
            actual = {item["value"]: item["label"] for item in result.json()["data"]}
            assert expected.items() <= actual.items()

    run(check())
