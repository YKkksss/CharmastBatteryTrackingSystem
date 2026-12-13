from functools import partial
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg

from app.config import AliyunMTSettings, PUBLICATION_LOCALES
from app.modules.translation import translate_worker
from app.modules.translation.aliyun_mt import AliyunMTError, Translation
from app.modules.translation.engine import (
    TRANSLATION_JOB, queue_translation, ready_translations, register_translation_source, save_manual_translation,
    translation_state,
)
from app.worker import run_one
from test_staff_authentication import database_dsn, run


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


def test_draft_origin_updates_reuse_fields_expose_stale_manual_and_cancel_old_tasks(database_dsn, monkeypatch):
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
                                          field_source_locales=mixed)
            first = await queue_translation(connection, scope, subject, locale, original, ["de", "hr"],
                                              field_source_locales=mixed)
            assert first is not None
            assert await queue_translation(connection, scope, subject, locale, original, ["de", "hr"],
                                           field_source_locales=mixed) is None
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
                                            field_source_locales=mixed)
            assert retry is not None
            await register_translation_source(connection, scope, subject, locale, changed, field_source_locales=mixed)
            state = await translation_state(connection, scope, subject, locale, changed, field_source_locales=mixed)
            assert state["stale_units"]["de"]["title"] == {"text": "Produkt", "origin": "manual"}
            assert state["units"]["de"] == {"description": "Safe charging", "preset": "Kapazität"}
            assert await ready_translations(connection, scope, subject, locale, changed, field_source_locales=mixed) == {}
            assert await queue_translation(connection, scope, subject, locale, changed, ["de"],
                                           field_source_locales=mixed) is None
            await save_manual_translation(connection, scope, subject, locale, changed, "de", {"title": "Aktualisiert"},
                                          field_source_locales=mixed)
            ready = await ready_translations(connection, scope, subject, locale, changed, field_source_locales=mixed)
            assert ready["de"]["title"] == "Aktualisiert"
            return retry

    retry_id = run(change_draft())
    execute_jobs()
    assert len(calls) == 3
    with psycopg.connect(database_dsn) as connection:
        assert connection.execute("SELECT result FROM public.background_jobs WHERE id = %s", (retry_id,)).fetchone() == (
            {"obsolete": True},
        )
