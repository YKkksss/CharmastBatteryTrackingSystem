import asyncio
from uuid import uuid4

import psycopg
import pytest

from app.config import PUBLICATION_LOCALES
from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.catalog.bulk_exchange_codec import read_exchange, write_exchange
from app.modules.catalog.bulk_exchange_data import apply_exchange, validate_exchange
from app.modules.catalog.bulk_exchange_export import export_exchange
from app.modules.catalog.entry_content import append_entry_revision
from app.modules.catalog.entry_repository import MODEL, insert_entry, update_catalog_entry
from app.modules.catalog.entry_schemas import ModelCreate, ModelPatch
from test_batch_links import brand_row
from test_brand_configuration import brand_client
from test_file_library import config, png_bytes, ready_upload, register
from test_staff_authentication import database_dsn, run


async def staff(connection, user_id):
    result = await connection.execute("""
        SELECT s.id, u.id, u.username, u.display_name, u.role, u.status, u.auth_version,
               s.created_at, s.last_seen_at, s.expires_at, s.mfa_verified_at
        FROM public.user_sessions s JOIN public.app_users u ON u.id = s.user_id
        WHERE u.id = %s ORDER BY s.created_at DESC LIMIT 1
    """, (user_id,))
    return StaffSession(*(await result.fetchone()))


async def confirm(connection, actor, tables, mode):
    async with connection.transaction():
        plan = await validate_exchange(connection, actor, tables, mode=mode)
    assert {row["outcome"] for row in plan.rows} == {"valid"}, plan.rows
    async with connection.transaction():
        return await apply_exchange(connection, actor, tables, mode=mode,
                                    validation_digest=plan.validation_digest, request_id=str(uuid4()), run_id=uuid4())


@pytest.mark.parametrize("file_format", ["csv", "xlsx"])
def test_full_exchange_restores_drafts_and_preserves_existing_qr_addresses(database_dsn, tmp_path, file_format):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, user_id), await psycopg.AsyncConnection.connect(
            database_dsn, autocommit=True,
        ) as connection:
            actor = await staff(connection, user_id)
            section = str(uuid4())
            brand = await brand_row(client, "charmast")
            categories = (await client.get("/api/v1/file-categories?is_active=true&page_size=100")).json()["data"]["items"]
            category = next(item["id"] for item in categories if item["code"] == "symbol")
            upload = await ready_upload(client, database_dsn, tmp_path, "mark.png", "image/png", png_bytes("navy"))
            _, file = await register(client, upload, brand["id"], category, label="本机标记")
            attachment = {"slot_key": str(uuid4()), "file_version_id": file["version"]["id"], "grant_id": file["grant_id"],
                          "display_name": "本机标记", "visible": False, "role": "symbol"}
            first_content = {
                "locale": "zh-CN", "basic_info": {"product_name": "样板电池"},
                "content": {"custom_sections": [{"id": section, "title": "可见设置", "visible": False}], "order": [section]},
                "layout": {"variant": "single_column", "home_visible": False},
                "inherited_layout": {"h1": "模板题头", "title": "模板标题"},
                "title_overrides": {"title": "当前二维码标题"},
                "translations": {locale: {f"{section}.title": f"样例译文 {locale}"} for locale in PUBLICATION_LOCALES},
                "attachments": [attachment],
            }
            second_content = {**first_content, "basic_info": {"product_name": "第二份独立资料"}}
            shared = {"brand": "charmast", "model_key": "exchange-a"}
            source = {
                "models": [{**shared, "source_row": 2, "brand_model": "测试型号", "factory_model": "0002"}],
                "variants": [{**shared, "source_row": 2, "color_key": "black", "color_name": "黑色"},
                             {**shared, "source_row": 3, "color_key": "white", "color_name": "白色"}],
                "batches": [{**shared, "source_row": 2, "color_keys": ["black", "white"], "batch_code": "0001",
                             "manufacture_month": "2026-04", "usage_class": "test",
                             "content": {"locale": "zh-CN", "basic_info": {}, "content": {}, "attachments": [attachment]}}],
                "qr_pages": [{**shared, "source_row": index, "content": content}
                             for index, content in enumerate([first_content, second_content], 2)],
            }
            await confirm(connection, actor, source, "create_drafts")
            exported = await export_exchange(connection, actor, dataset="full", selection={"month_from": "2026-04"})
            assert [len(exported[key]) for key in ("models", "variants", "batches", "qr_pages")] == [1, 2, 1, 2]
            assert exported["batches"][0]["batch_code"] == "0001"
            assert exported["batches"][0]["color_keys"] == ["black", "white"]
            assert exported["batches"][0]["content"]["attachments"][0]["file_version_id"] == file["version"]["id"]
            original_urls = {row["id"]: row["url"] for row in exported["qr_pages"]}
            restored = read_exchange(write_exchange(exported, "full", file_format), "full", file_format)
            assert {row["content"]["basic_info"]["product_name"] for row in restored["qr_pages"]} == {
                "样板电池", "第二份独立资料",
            }
            for row in restored["qr_pages"]:
                assert row["content"]["content"]["order"] == [section]
                assert row["content"]["content"]["custom_sections"][0]["visible"] is False
                assert row["content"]["attachments"][0]["visible"] is False
                assert row["content"]["attachments"][0]["file_version_id"] == file["version"]["id"]
                assert row["content"]["attachments"][0]["grant_id"] == file["grant_id"]
                assert len(row["content"]["translations"]) == 25
                assert row["content"]["translations"] == first_content["translations"]
                assert row["content"]["inherited_layout"] == first_content["inherited_layout"]
                assert row["content"]["title_overrides"] == first_content["title_overrides"]
                assert row["content"]["layout"]["h1"] == "模板题头"
                assert row["content"]["layout"]["title"] == "当前二维码标题"
                row["url"] = "https://invalid.example/new-address"
            await confirm(connection, actor, restored, "update_drafts")
            current = await export_exchange(connection, actor, dataset="full", selection={})
            assert {row["id"]: row["url"] for row in current["qr_pages"]} == original_urls
            assert {row["status"] for row in current["qr_pages"]} == {"draft"}
            assert await export_exchange(connection, actor, dataset="products", selection={"status": "published"}) == {
                "models": [],
            }
    run(check())


def test_import_5000_model_rows_validates_errors_and_saves_atomically(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (_, user_id), await psycopg.AsyncConnection.connect(
            database_dsn, autocommit=True,
        ) as connection:
            actor = await staff(connection, user_id)
            tables = {"models": [{"source_row": number + 2, "brand": "charmast", "brand_model": f"型号 {number:04}",
                                  "model_key": f"bulk-{number:04}"} for number in range(5000)]}
            tables["models"][-1]["brand_model"] = ""
            tables["models"][-2]["model_key"] = "bulk-0000"
            tables = read_exchange(write_exchange(tables, "products", "xlsx"), "products", "xlsx")
            invalid = await validate_exchange(connection, actor, tables, mode="create_drafts")
            assert invalid.rows[0]["outcome"] == "duplicate"
            assert invalid.rows[-2]["source_row"] == 5000 and invalid.rows[-2]["outcome"] == "duplicate"
            assert invalid.rows[-1]["source_row"] == 5001 and invalid.rows[-1]["outcome"] == "invalid"
            with pytest.raises(ApiError) as error:
                async with connection.transaction():
                    await apply_exchange(connection, actor, tables, mode="create_drafts",
                                         validation_digest=invalid.validation_digest, request_id=str(uuid4()), run_id=uuid4())
            assert error.value.code == "IMPORT_VALIDATION_STALE"
            assert (await (await connection.execute("SELECT count(*) FROM public.product_models")).fetchone())[0] == 0
            tables["models"][-1]["brand_model"] = "补齐型号"
            tables["models"][-2]["model_key"] = "bulk-4998"
            tables = read_exchange(write_exchange(tables, "products", "csv"), "products", "csv")
            applied = await confirm(connection, actor, tables, "create_drafts")
            assert len(applied) == 5000
            assert (await (await connection.execute("SELECT count(*) FROM public.product_models")).fetchone())[0] == 5000
            assert (await (await connection.execute("""
                SELECT count(*) FROM public.audit_events WHERE action = 'model_create'
            """)).fetchone())[0] == 5000
    run(check())


def test_basic_csv_update_preserves_omitted_values_and_clears_explicit_blanks(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (_, user_id), await psycopg.AsyncConnection.connect(
            database_dsn, autocommit=True,
        ) as connection:
            actor = await staff(connection, user_id)
            shared = {"brand": "charmast", "model_key": "basic-csv"}
            created = await confirm(connection, actor, {
                "models": [{**shared, "source_row": 2, "brand_model": "原型号", "factory_model": "0003"}],
                "batches": [{**shared, "source_row": 2, "batch_code": "0004", "manufacture_month": "2026-04",
                             "usage_class": "test", "owner_id": str(user_id)}],
            }, "create_drafts")
            batch_id = created[1]["resource_id"]

            async def import_csv(dataset, value):
                await confirm(connection, actor, read_exchange(value.encode("utf-8"), dataset, "csv"), "update_drafts")

            async def read_values():
                model = await connection.execute("SELECT factory_model FROM public.product_models WHERE model_key = 'basic-csv'")
                batch = await connection.execute("""
                    SELECT batch_code, owner_id, to_char(manufacture_month, 'YYYY-MM'), usage_class
                    FROM public.production_batches WHERE id = %s
                """, (batch_id,))
                return (*(await model.fetchone()), *(await batch.fetchone()))

            await import_csv("products", "brand,model_key,brand_model\ncharmast,basic-csv,改名型号\n")
            await import_csv("batches", f"brand,model_key,id,usage_class\ncharmast,basic-csv,{batch_id},production\n")
            assert await read_values() == ("0003", "0004", user_id, "2026-04", "production")
            await import_csv("products", "brand,model_key,brand_model,factory_model\ncharmast,basic-csv,改名型号,\n")
            await import_csv("batches", f"brand,model_key,id,owner_id,batch_code\ncharmast,basic-csv,{batch_id},,\n")
            assert await read_values() == ("", None, None, "2026-04", "production")
    run(check())


def test_bulk_created_model_inherits_same_revision_and_files_as_normal_create(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, user_id), await psycopg.AsyncConnection.connect(
            database_dsn, autocommit=True,
        ) as connection:
            actor = await staff(connection, user_id)
            brand = await brand_row(client, "charmast")
            brand_id = brand["id"]
            async with connection.transaction():
                lookup = await connection.execute("""
                    SELECT id, draft_revision_id FROM public.content_subjects
                    WHERE brand_id = %s AND subject_kind = 'brand_template'
                """, (brand_id,))
                subject_id, previous_id = await lookup.fetchone()
                effective_id = await append_entry_revision(
                    connection, brand_id, subject_id, user_id, {"summary": {"example": "品牌资料"}}, "zh-CN",
                    version=2, previous_id=previous_id, template_id=None, model_source_id=None, variant_source_id=None,
                    schema_version=2, adopt=True,
                )
                await connection.execute("""
                    INSERT INTO public.revision_file_refs
                        (brand_id, revision_id, slot_key, role, display_name, visible, sort_order, external_url)
                    VALUES (%s, %s, 'manual', 'manual', '示例说明书', false, 3, 'https://example.test/manual.pdf')
                """, (brand_id, effective_id))
                normal_id = await insert_entry(
                    connection, MODEL, brand_id, None, ModelCreate(brand_model="普通创建"), user_id,
                )
            bulk = await confirm(connection, actor, {"models": [{
                "source_row": 2, "brand": "charmast", "model_key": "set-inheritance", "brand_model": "批量创建",
            }]}, "create_drafts")
            result = await connection.execute("""
                SELECT to_jsonb(r) - ARRAY['id', 'subject_id', 'created_at'] AS revision,
                       to_jsonb(f) - ARRAY['id', 'revision_id'] AS file_ref,
                       s.draft_version, s.effective_revision_id
                FROM public.content_subjects s
                JOIN public.content_revisions r ON r.brand_id = s.brand_id AND r.id = s.draft_revision_id
                JOIN public.revision_file_refs f ON f.brand_id = r.brand_id AND f.revision_id = r.id
                WHERE s.model_id = ANY(%s::uuid[])
            """, ([str(normal_id), bulk[0]["resource_id"]],))
            saved = await result.fetchall()
            assert len(saved) == 2 and saved[0] == saved[1]
            assert saved[0][0]["template_revision_id"] == str(effective_id)
            assert saved[0][1]["external_url"] == "https://example.test/manual.pdf"
    run(check())


def test_import_runs_allow_edits_and_other_imports_for_unrelated_models(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, user_id), await psycopg.AsyncConnection.connect(
            database_dsn, autocommit=True,
        ) as first, await psycopg.AsyncConnection.connect(database_dsn, autocommit=True) as second:
            actor = await staff(first, user_id)
            brand = await brand_row(client, "charmast")
            brand_id = brand["id"]
            rows = [
                {"source_row": index, "brand": "charmast", "model_key": f"model-{index}", "brand_model": f"型号 {index}"}
                for index in range(2, 5)
            ]
            existing = await confirm(first, actor, {"models": rows}, "create_drafts")
            unrelated_id = existing[1]["resource_id"]
            first_tables = {"models": [{**rows[0], "brand_model": "第一项更新"}]}
            second_tables = {"models": [{**rows[2], "brand_model": "第二项更新"}]}
            plan = await validate_exchange(first, actor, first_tables, mode="update_drafts")
            first_written = asyncio.Event()
            release_first = asyncio.Event()

            async def pause(_processed, _total):
                first_written.set()
                await release_first.wait()

            async def write_first():
                async with first.transaction():
                    return await apply_exchange(first, actor, first_tables, mode="update_drafts",
                                                validation_digest=plan.validation_digest, request_id=str(uuid4()),
                                                run_id=uuid4(), progress=pause)

            task = asyncio.create_task(write_first())
            try:
                await asyncio.wait_for(first_written.wait(), 5)
                async with second.transaction():
                    await second.execute("SET LOCAL lock_timeout = '500ms'")
                    await update_catalog_entry(second, MODEL, brand_id, unrelated_id, ModelPatch(brand_model="普通编辑"),
                                               1, actor, str(uuid4()))
                    await confirm(second, actor, second_tables, "update_drafts")
            finally:
                release_first.set()
                await task
            result = await first.execute("SELECT brand_model FROM public.product_models ORDER BY model_key")
            assert await result.fetchall() == [("第一项更新",), ("普通编辑",), ("第二项更新",)]
    run(check())
