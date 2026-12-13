import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from app.migrate import MIGRATIONS, migrate
from app.worker import HANDLERS, IdempotencyConflict, acquire_worker, enqueue_job, run_one, serve


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "需要提供可创建临时测试库的 TEST_DATABASE_URL")
class QueueDatabaseTest(unittest.TestCase):
    def setUp(self):
        control = psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True)
        self.addCleanup(control.close)
        database_name = "pbdmps_test_" + uuid4().hex
        name = sql.Identifier(database_name)
        control.execute(sql.SQL("CREATE DATABASE {}").format(name))
        self.addCleanup(control.execute, sql.SQL("DROP DATABASE {} WITH (FORCE)").format(name))
        self.dsn = make_conninfo(os.environ["TEST_DATABASE_URL"], dbname=database_name)
        self.connection = self.connect()

    def connect(self):
        connection = psycopg.connect(self.dsn, autocommit=True)
        self.addCleanup(connection.close)
        return connection

    def state(self, job_id):
        return self.connection.execute(
            "SELECT state, attempts, last_error FROM public.background_jobs WHERE id = %s", (job_id,)
        ).fetchone()

    def test_concurrent_migrations_and_checksum(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(migrate, [self.dsn, self.dsn]))
        self.assertEqual(sorted(map(len, results)), [0, len(list(MIGRATIONS.glob("*.sql")))])
        self.assertEqual(migrate(self.dsn), [])
        with tempfile.TemporaryDirectory() as directory:
            for name, in self.connection.execute("SELECT name FROM public.pbdmps_migrations"):
                Path(directory, name).write_text("SELECT 1", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "内容发生变化"):
                migrate(self.dsn, Path(directory))

    def test_migration_preserves_old_brand_and_history(self):
        self.connection.execute("""
            CREATE TABLE brand_workspaces (
                id uuid NOT NULL DEFAULT gen_random_uuid() PRIMARY KEY, code varchar(64) NOT NULL,
                internal_name text NOT NULL, created_at timestamptz(3) NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE UNIQUE INDEX brand_workspaces_code_key ON brand_workspaces (code);
            CREATE TABLE _prisma_migrations (migration_name text);
            INSERT INTO _prisma_migrations VALUES ('20261201000000_init_control_plane');
            CREATE SCHEMA pgboss;
            CREATE TABLE pgboss.history (name text);
            INSERT INTO pgboss.history VALUES ('existing');
        """)
        old_brand = self.connection.execute(
            "INSERT INTO brand_workspaces (code, internal_name) VALUES ('OLD', '原品牌') RETURNING *"
        ).fetchone()
        self.assertEqual(len(migrate(self.dsn)), len(list(MIGRATIONS.glob("*.sql"))))
        self.assertEqual(
            self.connection.execute(
                "SELECT id, code, internal_name, created_at FROM brand_workspaces WHERE code = 'OLD'"
            ).fetchone(),
            old_brand,
        )
        self.assertEqual(self.connection.execute("SELECT * FROM _prisma_migrations").fetchone()[0], "20261201000000_init_control_plane")
        self.assertEqual(self.connection.execute("SELECT * FROM pgboss.history").fetchone()[0], "existing")

    def test_incompatible_baseline_rolls_back(self):
        self.connection.execute("CREATE TABLE brand_workspaces (code varchar(64) NOT NULL)")
        with self.assertRaises(psycopg.Error):
            migrate(self.dsn)
        self.assertIsNone(self.connection.execute("SELECT to_regclass('public.pbdmps_migrations')").fetchone()[0])

    def test_brand_seed_preserves_existing_workspace_and_initializes_six_brands(self):
        initial_migrations = [
            MIGRATIONS / name for name in (
                "0001_brand_workspaces.sql",
                "0002_background_jobs.sql",
                "0003_job_idempotency.sql",
            )
        ]
        with tempfile.TemporaryDirectory() as directory:
            for migration in initial_migrations:
                Path(directory, migration.name).write_bytes(migration.read_bytes())
            migrate(self.dsn, Path(directory))
        existing = self.connection.execute(
            "INSERT INTO public.brand_workspaces (code, internal_name) VALUES ('veger', '已设置的名称') RETURNING id"
        ).fetchone()[0]
        migrate(self.dsn)
        workspaces = self.connection.execute(
            "SELECT id, code, internal_name, status, lock_version FROM public.brand_workspaces"
        ).fetchall()
        assert {row[1] for row in workspaces} == {"charmast", "vrurc", "veger", "orfeika", "coowisty", "viyisi"}
        assert all(row[3:] == ("active", 1) for row in workspaces)
        assert next(row[:3] for row in workspaces if row[1] == "veger") == (existing, "veger", "已设置的名称")

    def test_named_scan_templates_migration_preserves_review_history_and_qr_identity(self):
        migration_name = "0042_named_brand_scan_templates.sql"
        with tempfile.TemporaryDirectory() as directory:
            for migration in sorted(MIGRATIONS.glob("*.sql")):
                if migration.name < migration_name:
                    Path(directory, migration.name).write_bytes(migration.read_bytes())
            migrate(self.dsn, Path(directory))

        brand_id, domain_id, host = self.connection.execute("""
            SELECT b.id, d.id, d.host FROM public.brand_workspaces b
            JOIN public.brand_domains d ON b.id = d.brand_id WHERE b.code = 'charmast'
        """).fetchone()
        editor_id, reviewer_id = [row[0] for row in self.connection.execute("""
            INSERT INTO public.app_users (username, display_name, role, status)
            VALUES ('legacy-template-editor', '原模板编辑人', 'editor', 'invited'),
                   ('legacy-template-approver', '原模板审批人', 'admin', 'invited')
            RETURNING id
        """)]
        approved_layout = {"h1": "迁移前的生效样式"}
        pending_layout = {"h1": "迁移时仍在审核的样式"}
        approved_id, decided_at = self.connection.execute("""
            INSERT INTO public.brand_scan_template_revisions
                (brand_id, layout, status, participants, submitted_by, decided_by, decided_at, revision_number)
            VALUES (%s, %s, 'approved', ARRAY[%s], %s, %s, now(), 1) RETURNING id, decided_at
        """, (brand_id, Jsonb(approved_layout), editor_id, editor_id, reviewer_id)).fetchone()
        pending_id = self.connection.execute("""
            INSERT INTO public.brand_scan_template_revisions
                (brand_id, layout, participants, submitted_by, revision_number,
                 restored_from_revision_id, restored_by, restored_at)
            VALUES (%s, %s, ARRAY[%s], %s, 2, %s, %s, now()) RETURNING id
        """, (brand_id, Jsonb(pending_layout), editor_id, editor_id, approved_id, editor_id)).fetchone()[0]
        self.connection.execute("""
            INSERT INTO public.brand_scan_templates
                (brand_id, draft, draft_editors, version, active_revision_id,
                 draft_restored_from_revision_id, draft_restored_by, draft_restored_at)
            VALUES (%s, %s, ARRAY[%s], 9, %s, %s, %s, now())
        """, (brand_id, Jsonb(pending_layout), editor_id, approved_id, approved_id, editor_id))

        model_id = self.connection.execute("""
            INSERT INTO public.product_models (brand_id, model_key, brand_model, updated_by)
            VALUES (%s, 'pre-migration', '迁移前的型号', %s) RETURNING id
        """, (brand_id, editor_id)).fetchone()[0]
        path, token = f"/battery-info/m-{model_id.hex}", uuid4().hex
        url = f"https://{host}{path}?qr={token}"
        qr_id = self.connection.execute("""
            INSERT INTO public.model_qr_codes
                (brand_id, model_id, domain_id, host, path, token, url, created_by, request_key, template_revision_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'pre-migration', %s) RETURNING id
        """, (brand_id, model_id, domain_id, host, path, token, url, editor_id, approved_id)).fetchone()[0]
        self.connection.execute("""
            INSERT INTO public.model_qr_pages (qr_id, source_data, source_locale, updated_by, layout)
            VALUES (%s, '{}'::jsonb, 'en', %s, %s)
        """, (qr_id, editor_id, Jsonb(approved_layout)))

        assert migration_name in migrate(self.dsn)
        template_id, active_revision_id = self.connection.execute("""
            SELECT legacy_template_id, active_revision_id FROM public.brand_scan_templates WHERE brand_id = %s
        """, (brand_id,)).fetchone()
        assert active_revision_id == approved_id
        assert self.connection.execute("""
            SELECT name, version, draft, draft_editors, draft_restored_from_revision_id, is_default
            FROM public.named_brand_scan_templates WHERE brand_id = %s ORDER BY is_default
        """, (brand_id,)).fetchall() == [
            ("原品牌模板", 9, pending_layout, [editor_id], approved_id, False),
            ("默认模板", 1, None, [], None, True),
        ]
        assert self.connection.execute("""
            SELECT id, revision_number, layout, effective_at, restored_from_revision_id
            FROM public.brand_scan_template_revisions WHERE brand_id = %s AND template_id = %s
            ORDER BY revision_number
        """, (brand_id, template_id)).fetchall() == [
            (approved_id, 1, approved_layout, decided_at, None), (pending_id, 2, pending_layout, None, approved_id),
        ]
        assert self.connection.execute("""
            SELECT revision_id, operation, status, activate_on_approval, participants, decided_by
            FROM public.brand_scan_template_reviews WHERE brand_id = %s AND template_id = %s AND id = %s
        """, (brand_id, template_id, pending_id)).fetchone() == (pending_id, "content", "pending", True, [editor_id], None)
        assert self.connection.execute("""
            SELECT q.url, q.template_revision_id, p.layout FROM public.model_qr_codes q
            JOIN public.model_qr_pages p ON q.id = p.qr_id WHERE q.id = %s
        """, (qr_id,)).fetchone() == (url, approved_id, approved_layout)

    def test_username_migration_preserves_accounts_sessions_and_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            for migration in sorted(MIGRATIONS.glob("*.sql")):
                if migration.name < "0006_staff_usernames.sql":
                    Path(directory, migration.name).write_bytes(migration.read_bytes())
            migrate(self.dsn, Path(directory))

        usernames = {}
        old_logins = (
            "local-admin@example.test",
            "shared@one.test",
            "shared@two.test",
            "ops+east@example.test",
            "migrated-0123456789abcdef0123456789abcdef@example.test",
        )
        for login in old_logins:
            account_id = self.connection.execute(
                """
                INSERT INTO app_users (login_email, display_name, role, status, password_hash, auth_version)
                VALUES (%s, '旧员工', 'admin', 'active', 'unchanged-test-hash', 3) RETURNING id
                """,
                (login,),
            ).fetchone()[0]
            usernames[account_id] = "local-admin" if login == old_logins[0] else "migrated-" + account_id.hex

        old_account_id = next(iter(usernames))
        session_id = self.connection.execute(
            """
            INSERT INTO user_sessions (user_id, token_digest, auth_version, expires_at)
            VALUES (%s, %s, 3, CURRENT_TIMESTAMP + interval '1 hour') RETURNING id
            """,
            (old_account_id, bytes(range(32))),
        ).fetchone()[0]
        self.connection.execute(
            """
            INSERT INTO audit_events
                (actor_id, actor_kind, actor_snapshot, object_kind, object_id, action, outcome, correlation_id)
            VALUES (%s, 'employee', '旧员工', 'user_session', %s, 'login', 'success', %s)
            """,
            (old_account_id, str(session_id), uuid4()),
        )

        self.assertIn("0006_staff_usernames.sql", migrate(self.dsn))
        self.assertEqual(
            {row[0]: row[1] for row in self.connection.execute("SELECT id, username FROM app_users")},
            usernames,
        )
        self.assertEqual(
            self.connection.execute("SELECT password_hash, auth_version FROM app_users WHERE id = %s", (old_account_id,)).fetchone(),
            ("unchanged-test-hash", 3),
        )
        self.assertEqual(
            self.connection.execute(
                "SELECT user_id, token_digest, auth_version, revoked_at FROM user_sessions WHERE id = %s", (session_id,)
            ).fetchone(),
            (old_account_id, bytes(range(32)), 3, None),
        )
        self.assertEqual(
            self.connection.execute(
                "SELECT actor_id FROM audit_events WHERE object_id = %s", (str(session_id),)
            ).fetchone(),
            (old_account_id,),
        )
        self.assertFalse(self.connection.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'app_users' AND column_name = 'login_email'
            )
            """
        ).fetchone()[0])

    def test_enqueue_follows_business_transaction_and_supported_handler(self):
        migrate(self.dsn)
        self.assertTrue(acquire_worker(self.connection))
        with self.connection.transaction(force_rollback=True):
            enqueue_job(self.connection, "system.check", {})
        self.assertFalse(run_one(self.connection, HANDLERS))
        job_id = enqueue_job(self.connection, "system.check", {})
        self.assertTrue(run_one(self.connection, HANDLERS))
        self.assertEqual(self.state(job_id), ("succeeded", 1, None))
        result = self.connection.execute("SELECT result FROM background_jobs WHERE id = %s", (job_id,)).fetchone()[0]
        self.assertEqual(result["database"], "ready")
        self.assertGreater(result["work_disk_free_bytes"], 0)
        unknown = enqueue_job(self.connection, "unregistered", {})
        self.assertTrue(run_one(self.connection, HANDLERS))
        self.assertEqual(self.state(unknown), ("failed", 1, "unsupported_kind"))

    def test_retry_and_exhaustion(self):
        migrate(self.dsn)
        self.assertTrue(acquire_worker(self.connection))
        job_id = enqueue_job(self.connection, "system.check", {"invalid": True}, max_attempts=2)
        self.assertTrue(run_one(self.connection, HANDLERS))
        self.assertEqual(self.state(job_id), ("queued", 1, "ValueError"))
        self.assertFalse(run_one(self.connection, HANDLERS))
        self.connection.execute("UPDATE background_jobs SET available_at = now() WHERE id = %s", (job_id,))
        self.assertTrue(run_one(self.connection, HANDLERS))
        self.assertEqual(self.state(job_id), ("failed", 2, "ValueError"))

    def test_interrupted_worker_recovery_and_exclusion(self):
        migrate(self.dsn)
        original = self.connect()
        self.assertTrue(acquire_worker(original))
        self.assertFalse(acquire_worker(self.connection))
        to_retry = enqueue_job(original, "system.check", {})
        exhausted = enqueue_job(original, "system.check", {}, max_attempts=1)
        original.execute("UPDATE background_jobs SET state = 'running', attempts = 1")
        original.close()
        self.assertTrue(acquire_worker(self.connection))
        self.assertEqual(self.state(to_retry), ("queued", 1, "worker_interrupted"))
        self.assertEqual(self.state(exhausted), ("failed", 1, "worker_interrupted"))
        self.assertTrue(run_one(self.connection, HANDLERS))
        self.assertEqual(self.state(to_retry), ("succeeded", 2, None))

    def test_service_processes_enqueued_work_and_drains(self):
        migrate(self.dsn)
        stop = Event()
        with ThreadPoolExecutor(max_workers=1) as pool:
            running = pool.submit(serve, self.dsn, stop)
            try:
                job_id = enqueue_job(self.connection, "system.check", {})
                deadline = time.monotonic() + 10
                while self.state(job_id)[0] not in {"succeeded", "failed"} and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertEqual(self.state(job_id)[0], "succeeded")
            finally:
                stop.set()
                running.result(timeout=5)

    def test_idempotent_submission_and_conflicting_reuse(self):
        migrate(self.dsn)
        def submit():
            with psycopg.connect(self.dsn, autocommit=True) as connection:
                return enqueue_job(connection, "system.check", {}, idempotency_key="health-1")
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = [pool.submit(submit) for _ in range(4)]
            self.assertEqual(len({task.result() for task in jobs}), 1)
        job_id = jobs[0].result()
        self.assertTrue(acquire_worker(self.connection))
        self.assertTrue(run_one(self.connection, HANDLERS))
        self.assertEqual(submit(), job_id)
        self.assertEqual(self.state(job_id), ("succeeded", 1, None))
        with self.assertRaises(IdempotencyConflict):
            enqueue_job(self.connection, "system.check", {"new": True}, idempotency_key="health-1")
        with self.assertRaises(IdempotencyConflict):
            enqueue_job(self.connection, "different", {}, idempotency_key="health-1")

    def test_handler_mutation_and_completion_are_atomic(self):
        migrate(self.dsn)
        self.assertTrue(acquire_worker(self.connection))
        attempts = 0
        def mutate(connection, job_id, payload):
            nonlocal attempts
            attempts += 1
            connection.execute("INSERT INTO brand_workspaces (code, internal_name) VALUES ('test', '测试')")
            if attempts == 1:
                raise RuntimeError("模拟事务中断")
            return {"completed": True}
        job_id = enqueue_job(self.connection, "test", {})
        self.assertTrue(run_one(self.connection, {"test": mutate}))
        self.assertEqual(self.state(job_id), ("queued", 1, "RuntimeError"))
        self.assertEqual(self.connection.execute("SELECT count(*) FROM brand_workspaces WHERE code = 'test'").fetchone()[0], 0)
        self.connection.execute("UPDATE background_jobs SET available_at = now() WHERE id = %s", (job_id,))
        self.assertTrue(run_one(self.connection, {"test": mutate}))
        self.assertEqual(self.state(job_id), ("succeeded", 2, None))
        self.assertEqual(self.connection.execute("SELECT count(*) FROM brand_workspaces WHERE code = 'test'").fetchone()[0], 1)
