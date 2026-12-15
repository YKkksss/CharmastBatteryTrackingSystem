from functools import partial
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest

from app.config import AliyunMTSettings, PUBLICATION_LOCALES
from app.modules.catalog.publication_page import publication_ui_labels
from app.modules.translation import aliyun_mt, translate_worker
from app.modules.translation.aliyun_mt import AliyunMTError, Translation
from app.modules.translation.engine import (
    TRANSLATION_JOB, active_job, queue_translation, ready_translations, register_translation_source, save_manual_translation,
    translation_state,
)
from app.modules.translation.job_permissions import TranslationJobObsolete
from app.worker import run_one
from test_batch_links import brand_row
from test_brand_configuration import BRANDS
from test_brand_scan_templates import create_code
from test_catalog_entries import create
from test_catalog_operation_permissions import catalog_users
from test_staff_authentication import database_dsn, run


@pytest.fixture(autouse=True)
def block_real_provider(monkeypatch):
    def reject(*args, **kwargs):
        pytest.fail("翻译测试必须使用服务替身")

    monkeypatch.setattr(aliyun_mt, "Client", reject)


@pytest.fixture
def synthetic_actor(monkeypatch):
    actor_id = uuid4()

    async def validate(connection, scope, subject_id, locale, digest, job_id, actor, *, lock=False):
        assert actor == actor_id
        if not await active_job(connection, scope, subject_id, locale, digest, job_id, lock=lock):
            raise TranslationJobObsolete()

    monkeypatch.setattr(translate_worker, "validate_translation_job", validate)
    return actor_id


def test_checks_marker_boundaries_and_preserves_exact_technical_values():
    calls = []

    def provider(value: str) -> str:
        calls.append(value)
        if "ZXQF" in value:
            return "不完整"
        return value.replace("Read", "Lire").replace("Capacity", "Capacité")

    values = {"summary": "Read AB8-42 at https://example.test/a?qr=123.",
              "capacity": "Capacity 5,000 mAh and CE 1234 {{battery_model}}"}
    assert translate_worker.translate_items(values, ["AB8-42"], provider) == {
        "summary": "Lire AB8-42 at https://example.test/a?qr=123.",
        "capacity": "Capacité 5,000 mAh and CE 1234 {{battery_model}}",
    }
    assert len(calls) == 3
    assert all("AB8-42" not in value and "5,000 mAh" not in value for value in calls)


def test_retries_unsupported_pair_with_successful_french_pivot(monkeypatch):
    routes = []

    def provider(text, source, target, settings):
        routes.append((source, target))
        if (source, target) == ("en", "sk"):
            raise AliyunMTError("provider_translation_failed")
        return Translation(text + " " + target, None)

    monkeypatch.setattr(translate_worker, "translate", provider)
    request = translate_worker.TranslationRequests(AliyunMTSettings(), "en", "sk")
    assert request("a") == "a fr sk"
    assert request("b") == "b fr sk"
    assert routes == [("en", "sk"), ("en", "fr"), ("fr", "sk"), ("en", "fr"), ("fr", "sk")]


def test_official_batch_retry_keeps_good_entries_and_isolates_technical_tokens(monkeypatch):
    calls = []

    def scalar(*args):
        raise AliyunMTError("provider_translation_failed")

    def batch(texts, source, target, settings):
        calls.append((texts, source, target))
        if source != "en":
            return [AliyunMTError("provider_translation_failed") for _ in texts]
        return [AliyunMTError("provider_translation_failed") if "ZXQP" in text
                else text.replace("Cell", "Zelle").replace("Capacity", "Kapazität") for text in texts]

    monkeypatch.setattr(translate_worker, "translate", scalar)
    monkeypatch.setattr(translate_worker, "translate_batch", batch)
    request = translate_worker.TranslationRequests(AliyunMTSettings(), "en", "de")
    assert translate_worker.translate_items({"name": "Cell", "capacity": "Capacity 15 Wh"}, [], request) == {
        "name": "Zelle", "capacity": "Kapazität 15 Wh",
    }
    assert calls[0][0] == ["Cell", "Capacity ZXQP0000QXZ"]
    assert calls[-1][0] == ["Capacity"]


def test_reach_in_safety_warning_is_translated_but_regulation_is_protected():
    text = "Keep batteries out of the reach of children. REACH"
    masked, protected = translate_worker.mask(text, translate_worker.protected_pattern([]))
    assert masked == "Keep batteries out of the reach of children. ZXQP0000QXZ"
    assert protected == {"ZXQP0000QXZ": "REACH"}


def test_failed_batch_item_uses_individual_translation(monkeypatch):
    def reject(texts, *args):
        return [AliyunMTError("provider_translation_failed") for _ in texts]

    monkeypatch.setattr(translate_worker, "translate_batch", reject)
    monkeypatch.setattr(translate_worker, "translate", lambda *args: Translation("Baterie", None))
    request = translate_worker.TranslationRequests(AliyunMTSettings(), "en", "cs")
    assert request.native_batch(["Battery"]) == ["Baterie"]


@pytest.mark.parametrize("outcome", ["ok", "failure", "conflict"])
def test_replace_one_locale_atomically(database_dsn, monkeypatch, synthetic_actor, outcome):
    subject = uuid4()
    fields = {"a": "Battery", "b": "Name"}
    worker = {TRANSLATION_JOB: partial(translate_worker.run_translation, dsn=database_dsn, settings=AliyunMTSettings())}
    monkeypatch.setattr(translate_worker, "PACK_FIELDS", 1)

    def provider(text, *args):
        if text == "Name" and outcome == "failure":
            raise AliyunMTError("access_denied")
        return Translation("new " + text, None)

    monkeypatch.setattr(translate_worker, "translate", provider)

    async def enqueue():
        async with await psycopg.AsyncConnection.connect(database_dsn, autocommit=True) as con:
            args = (con, "qr", subject, "en", fields)
            for locale in ("cs", "fr"):
                await save_manual_translation(*args, locale, fields, expected_revisions={"a": None, "b": None})
            assert await queue_translation(*args, ["cs"], actor_id=synthetic_actor) is None
            job = await queue_translation(*args, ["cs"], actor_id=synthetic_actor, replace=True)
            assert job and await queue_translation(*args, ["cs"], actor_id=synthetic_actor, replace=True) is None
            state = await translation_state(*args)
            assert next(r for r in state["languages"] if r["locale"] == "cs")["status"] == "queued"
            if outcome == "conflict":
                await save_manual_translation(*args, "cs", {"a": "edited"},
                                              expected_revisions={"a": state["revisions"]["cs"]["a"]})
            return job

    job = run(enqueue())
    with psycopg.connect(database_dsn, autocommit=True) as con:
        assert run_one(con, worker)
        status, error = con.execute("SELECT state, last_error FROM background_jobs WHERE id=%s", (job,)).fetchone()
        assert status == ("succeeded" if outcome == "ok" else "failed"), error
        if outcome == "conflict":
            assert error == "translation_revision_changed"
        values = dict(con.execute("""
            SELECT locale, jsonb_object_agg(field_key, translated_text) FROM scan_translation_units
            WHERE subject_id=%s GROUP BY locale
        """, (subject,)).fetchall())
        expected = {"ok": {"a": "new Battery", "b": "new Name"}, "failure": fields,
                    "conflict": {**fields, "a": "edited"}}
        assert values == {"cs": expected[outcome], "fr": fields}


def test_croatian_fallback_uses_local_model_after_provider_rejects_the_language(monkeypatch):
    calls = []

    def provider(text, source, target, settings):
        calls.append((source, target))
        if target == "hr":
            raise AliyunMTError("provider_language_code")
        return Translation(text.replace("电池", "Battery").replace("容量", "Capacity"), None)

    model = SimpleNamespace(translate=lambda text: {"Battery": "Baterija", "Capacity": "Kapacitet"}[text])
    monkeypatch.setattr(translate_worker, "translate", provider)
    monkeypatch.setattr(translate_worker, "open_croatian_model", lambda _: model)
    request = translate_worker.TranslationRequests(AliyunMTSettings(croatian_model_dir=Path("local")), "zh-CN", "hr")
    assert translate_worker.translate_items({"name": "电池", "capacity": "容量 15 Wh"}, [], request) == {
        "name": "Baterija", "capacity": "Kapacitet 15 Wh",
    }
    assert calls == [("zh-CN", "hr"), ("zh-CN", "en")]


def test_worker_can_retry_croatian_after_model_becomes_available(
    database_dsn, monkeypatch, tmp_path, capsys, caplog, synthetic_actor,
):
    subject = uuid4()
    fields = {"capacity": "Capacity 15 Wh"}
    provider_text = "private-provider-diagnostic"
    requests = []

    def reject(request, _runtime):
        requests.append((request.source_language, request.target_language))
        return SimpleNamespace(body=SimpleNamespace(code=10033, request_id=provider_text, message=provider_text))

    monkeypatch.setattr(aliyun_mt, "read_credentials", lambda _: ("test-id", "test-private-key"))
    monkeypatch.setattr(aliyun_mt, "Client", lambda _: SimpleNamespace(translate_general_with_options=reject))
    settings = AliyunMTSettings(croatian_model_dir=tmp_path / "missing-model")
    worker = {TRANSLATION_JOB: partial(translate_worker.run_translation, dsn=database_dsn, settings=settings)}

    async def enqueue(*, retry=False):
        async with await psycopg.AsyncConnection.connect(database_dsn, autocommit=True) as connection:
            return await queue_translation(connection, "qr", subject, "en", fields, ["hr"],
                                           actor_id=synthetic_actor, retry=retry)

    job_id = run(enqueue())
    with psycopg.connect(database_dsn, autocommit=True) as connection:
        assert run_one(connection, worker)
        assert connection.execute("""
            SELECT state, attempts, last_error, result FROM public.background_jobs WHERE id = %s
        """, (job_id,)).fetchone() == ("failed", 1, "croatian_model_unavailable", None)
        assert not run_one(connection, worker)
    assert run(enqueue()) is None
    captured = capsys.readouterr()
    diagnostics = captured.out + captured.err + caplog.text
    assert all(value not in diagnostics for value in (provider_text, fields["capacity"], "test-private-key"))

    model = SimpleNamespace(translate=lambda text: text.replace("Capacity", "Kapacitet"))
    monkeypatch.setattr(translate_worker, "open_croatian_model", lambda _: model)
    retry_id = run(enqueue(retry=True))
    assert retry_id is not None and retry_id != job_id
    with psycopg.connect(database_dsn, autocommit=True) as connection:
        assert run_one(connection, worker)
        assert connection.execute("""
            SELECT state, attempts, last_error FROM public.background_jobs WHERE id = %s
        """, (retry_id,)).fetchone() == ("succeeded", 1, None)
        assert connection.execute("""
            SELECT translated_text FROM public.scan_translation_units WHERE subject_id = %s AND locale = 'hr'
        """, (subject,)).fetchone() == ("Kapacitet 15 Wh",)
    assert requests == [("en", "hr"), ("en", "hr")]


def test_worker_automatically_retries_croatian_source_after_rate_limit(database_dsn, monkeypatch, tmp_path, synthetic_actor):
    subject = uuid4()
    fields = {"capacity": "Kapacitet 15 Wh", "name": "Baterija"}
    calls = []

    def batch(texts, source, target, _settings):
        calls.append((source, target, sorted(texts)))
        if len(calls) == 1:
            raise AliyunMTError("rate_limited")
        return [text.replace("Capacity", "Kapazität").replace("Battery", "Batterie") for text in texts]

    model = SimpleNamespace(translate=lambda text: {"Kapacitet": "Capacity", "Baterija": "Battery"}[text])
    monkeypatch.setattr(translate_worker, "open_croatian_source_model", lambda _: model)
    monkeypatch.setattr(translate_worker, "translate_batch", batch)
    settings = AliyunMTSettings(croatian_source_model_dir=tmp_path)
    worker = {TRANSLATION_JOB: partial(translate_worker.run_translation, dsn=database_dsn, settings=settings)}

    async def enqueue():
        async with await psycopg.AsyncConnection.connect(database_dsn, autocommit=True) as connection:
            return await queue_translation(connection, "qr", subject, "hr", fields, ["de"], actor_id=synthetic_actor)

    job_id = run(enqueue())
    with psycopg.connect(database_dsn, autocommit=True) as connection:
        assert run_one(connection, worker)
        assert connection.execute("""
            SELECT state, attempts, last_error, available_at > now() FROM public.background_jobs WHERE id = %s
        """, (job_id,)).fetchone() == ("queued", 1, "rate_limited", True)
        connection.execute("UPDATE public.background_jobs SET available_at = now() WHERE id = %s", (job_id,))
        assert run_one(connection, worker)
        assert connection.execute("""
            SELECT state, attempts, last_error FROM public.background_jobs WHERE id = %s
        """, (job_id,)).fetchone() == ("succeeded", 2, None)
        assert dict(connection.execute("""
            SELECT field_key, translated_text FROM public.scan_translation_units WHERE subject_id = %s AND locale = 'de'
        """, (subject,)).fetchall()) == {"capacity": "Kapazität 15 Wh", "name": "Batterie"}
    assert calls == [("en", "de", ["Battery", "Capacity ZXQP0000QXZ"])] * 2


def test_draft_origin_updates_reuse_fields_expose_stale_manual_and_cancel_old_tasks(database_dsn, monkeypatch, synthetic_actor):
    subject = uuid4()
    scope = "qr"
    locale = "zh-CN"
    mixed = {"preset": "en"}
    original = {"title": "待翻译产品", "description": "充电安全", "preset": "Capacity"}
    changed = {**original, "title": "产品已更新"}
    calls = []

    def provider(text, source, target, settings):
        calls.append((source, target))
        if target == "hr":
            raise AliyunMTError("provider_language_code")
        return Translation(text.replace("Capacity", "Kapazität").replace("充电安全", "Safe charging"), None)

    monkeypatch.setattr(translate_worker, "translate", provider)
    worker = {TRANSLATION_JOB: partial(translate_worker.run_translation, dsn=database_dsn, settings=AliyunMTSettings())}

    def execute_jobs():
        with psycopg.connect(database_dsn, autocommit=True) as connection:
            while run_one(connection, worker):
                pass

    async def setup():
        async with await psycopg.AsyncConnection.connect(database_dsn, autocommit=True) as connection:
            await save_manual_translation(connection, scope, subject, locale, original, "de", {"title": "Produkt"},
                                          expected_revisions={"title": None}, field_source_locales=mixed)
            first = await queue_translation(connection, scope, subject, locale, original, ["de", "hr"],
                                            actor_id=synthetic_actor, field_source_locales=mixed)
            assert first is not None
            assert await queue_translation(connection, scope, subject, locale, original, ["de", "hr"],
                                           actor_id=synthetic_actor, field_source_locales=mixed) is None
            return first

    run(setup())
    execute_jobs()
    assert sorted(calls) == [("en", "de"), ("zh-CN", "de"), ("zh-CN", "hr")]

    async def change_draft():
        async with await psycopg.AsyncConnection.connect(database_dsn, autocommit=True) as connection:
            state = await translation_state(connection, scope, subject, locale, original, field_source_locales=mixed)
            assert {language["locale"] for language in state["languages"]} == PUBLICATION_LOCALES
            languages = {language["locale"]: language for language in state["languages"]}
            assert languages["de"]["status"] == "ready"
            assert languages["hr"]["error"] == "provider_language_code"
            assert state["origins"]["de"] == {"title": "manual", "description": "automatic", "preset": "automatic"}
            assert state["units"]["en"] == {"preset": "Capacity"}
            retry = await queue_translation(connection, scope, subject, locale, original, ["hr"], retry=True,
                                            actor_id=synthetic_actor, field_source_locales=mixed)
            assert retry is not None
            await register_translation_source(connection, scope, subject, locale, changed, field_source_locales=mixed)
            state = await translation_state(connection, scope, subject, locale, changed, field_source_locales=mixed)
            assert state["stale_units"]["de"]["title"] == {"text": "Produkt", "origin": "manual"}
            assert state["units"]["de"] == {"description": "Safe charging", "preset": "Kapazität"}
            assert await ready_translations(connection, scope, subject, locale, changed, field_source_locales=mixed) == {}
            assert await queue_translation(connection, scope, subject, locale, changed, ["de"],
                                           actor_id=synthetic_actor, field_source_locales=mixed) is None
            await save_manual_translation(connection, scope, subject, locale, changed, "de", {"title": "Aktualisiert"},
                                          expected_revisions={"title": None}, field_source_locales=mixed)
            ready = await ready_translations(connection, scope, subject, locale, changed, field_source_locales=mixed)
            assert ready["de"]["title"] == "Aktualisiert"
            restored_digest, _ = await register_translation_source(
                connection, scope, subject, locale, original, field_source_locales=mixed,
            )
            assert not await active_job(connection, scope, subject, "hr", restored_digest, retry)
            restored = await translation_state(connection, scope, subject, locale, original, field_source_locales=mixed)
            assert next(item for item in restored["languages"] if item["locale"] == "hr")["status"] == "stale"
            return retry

    retry_id = run(change_draft())
    execute_jobs()
    assert len(calls) == 3
    with psycopg.connect(database_dsn) as connection:
        assert connection.execute("SELECT result FROM public.background_jobs WHERE id = %s", (retry_id,)).fetchone() == (
            {"obsolete": True},
        )


def test_worker_reuses_system_copy_and_keeps_page_translations_independent(database_dsn, monkeypatch, synthetic_actor):
    calls = []
    template, first, second, protected = (uuid4() for _ in range(4))
    labels = publication_ui_labels("en")
    system = {"ui.download": labels["download"], "ui.contents": labels["contents"]}
    page = {**system, "ui.heading": "Brand-specific heading"}

    def batch(texts, source, target, _settings):
        calls.extend((text, source, target) for text in texts)
        return [f"{target} {text}" for text in texts]

    def scalar(text, source, target, settings):
        return Translation(batch([text], source, target, settings)[0], None)

    monkeypatch.setattr(translate_worker, "translate", scalar)
    monkeypatch.setattr(translate_worker, "translate_batch", batch)
    worker = {TRANSLATION_JOB: partial(translate_worker.run_translation, dsn=database_dsn, settings=AliyunMTSettings())}

    async def enqueue():
        async with await psycopg.AsyncConnection.connect(database_dsn, autocommit=True) as connection:
            await queue_translation(connection, "template", template, "en", system, ["de"], actor_id=synthetic_actor)
            await queue_translation(connection, "qr", first, "en", page, ["de"], actor_id=synthetic_actor)
            await save_manual_translation(connection, "qr", second, "en", page, "de",
                                          {"ui.contents": "Eigenes Inhaltsverzeichnis"},
                                          expected_revisions={"ui.contents": None})
            await queue_translation(connection, "qr", second, "en", page, ["de"], actor_id=synthetic_actor)
            await queue_translation(connection, "qr", protected, "en", system, ["de"], actor_id=synthetic_actor,
                                    protected_values=[labels["contents"]])

    run(enqueue())
    with psycopg.connect(database_dsn, autocommit=True) as connection:
        for _ in range(4):
            assert run_one(connection, worker)
        assert not run_one(connection, worker)
        rows = connection.execute("""
            SELECT subject_id, field_key, translated_text
            FROM public.scan_translation_units WHERE locale = 'de'
        """).fetchall()
        values = {(subject, key): value for subject, key, value in rows}
        assert values[template, "ui.contents"] == values[first, "ui.contents"] == f"de {labels['contents']}"
        assert values[second, "ui.contents"] == "Eigenes Inhaltsverzeichnis"
        assert values[protected, "ui.contents"] == labels["contents"]
        assert all(values[subject, "ui.download"] == publication_ui_labels("de")["download"]
                   for subject in (template, first, second, protected))
        assert connection.execute("SELECT field_key FROM public.scan_system_translations").fetchall() == [("ui.contents",)]
    assert calls.count((labels["contents"], "en", "de")) == 1
    assert calls.count((page["ui.heading"], "en", "de")) == 2
    assert len(calls) == 3


@pytest.mark.parametrize(("scope", "change", "during", "expected"), [
    ("qr", None, False, ("succeeded", None)),
    ("template", None, False, ("succeeded", None)),
    ("qr", "disable", False, ("failed", "translation_permission_revoked")),
    ("template", "operation", True, ("failed", "translation_permission_revoked")),
    ("qr", "page", False, ("failed", "translation_permission_revoked")),
    ("qr", "original", True, ("succeeded", None)),
    ("template", "archive", False, ("failed", "translation_target_unavailable")),
    ("qr", "legacy", False, ("failed", "translation_actor_missing")),
])
def test_translation_worker_checks_live_account_and_source(database_dsn, monkeypatch, scope, change, during, expected):
    async def enqueue():
        async with catalog_users(database_dsn) as (admin, editor, user_id):
            brand_id = (await brand_row(admin, "charmast"))["id"]
            root = f"{BRANDS}/{brand_id}"
            if scope == "qr":
                model = await create(admin, f"{root}/models", brand_model="WORKER-03")
                codes = f"{root}/models/{model['id']}/qr-codes"
                subject = (await create_code(admin, codes))["id"]
                endpoint = f"{codes}/{subject}/translations"
            else:
                templates = f"{root}/scan-template/templates"
                template = await admin.post(templates, json={"name": "翻译权限测试", "layout": {"h1": "Battery guide"}})
                assert template.status_code == 201, template.text
                subject = template.json()["data"]["id"]
                endpoint = f"{templates}/{subject}/translations"
            queued = await editor.post(endpoint, json={"locales": ["de"]})
            assert queued.status_code == 200, queued.text
            assert next(item for item in queued.json()["data"]["languages"] if item["locale"] == "de")["status"] == "queued"
            return subject, user_id

    subject, actor = run(enqueue())
    calls = []

    def apply_change(connection, job_id):
        if change == "disable":
            connection.execute("UPDATE public.app_users SET status = 'disabled', disabled_at = now() WHERE id = %s", (actor,))
        elif change == "operation":
            connection.execute("UPDATE public.app_users SET operation_permissions = '{}' WHERE id = %s", (actor,))
        elif change == "page":
            connection.execute("UPDATE public.app_users SET page_permissions = ARRAY['page.files'] WHERE id = %s", (actor,))
        elif change == "original":
            connection.execute("""
                UPDATE public.model_qr_pages SET layout = layout || '{"h1":"Updated battery guide"}'::jsonb WHERE qr_id = %s
            """, (subject,))
        elif change == "archive":
            connection.execute("UPDATE public.named_brand_scan_templates SET archived_at = now() WHERE id = %s", (subject,))
        elif change == "legacy":
            connection.execute("UPDATE public.background_jobs SET payload = payload - 'actor_id' WHERE id = %s", (job_id,))

    def batch(texts, source, target, _settings):
        calls.extend(texts)
        if during and len(calls) == len(texts):
            with psycopg.connect(database_dsn, autocommit=True, options="-c lock_timeout=2000") as concurrent:
                apply_change(concurrent, job_id)
        return [f"{target} {text}" for text in texts]

    def scalar(text, source, target, settings):
        return Translation(batch([text], source, target, settings)[0], None)

    monkeypatch.setattr(translate_worker, "translate", scalar)
    monkeypatch.setattr(translate_worker, "translate_batch", batch)
    handlers = {TRANSLATION_JOB: partial(translate_worker.run_translation, dsn=database_dsn, settings=AliyunMTSettings())}
    with psycopg.connect(database_dsn, autocommit=True) as connection:
        job_id, payload = connection.execute("SELECT id, payload FROM public.background_jobs WHERE kind = %s",
                                             (TRANSLATION_JOB,)).fetchone()
        assert payload["actor_id"] == actor and payload["subject_id"] == subject
        if not during:
            apply_change(connection, job_id)
        assert run_one(connection, handlers)
        state, error, attempts, result = connection.execute("""
            SELECT state, last_error, attempts, result FROM public.background_jobs WHERE id = %s
        """, (job_id,)).fetchone()
        assert (state, error) == expected and attempts == 1
        assert not run_one(connection, handlers)
        assert bool(calls) == (change is None or during)
        written = connection.execute("""
            SELECT count(*) FROM public.scan_translation_units WHERE scope = %s AND subject_id = %s AND locale = 'de'
        """, (scope, subject)).fetchone()[0]
        assert bool(written) == (change is None)
        if change == "original":
            assert result == {"obsolete": True}
        if change is not None:
            assert connection.execute("SELECT count(*) FROM public.scan_system_translations").fetchone() == (0,)
