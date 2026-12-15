from hashlib import sha256
import json
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.config import PUBLICATION_LOCALES
from app.errors import ApiError


TRANSLATION_JOB = "translation.scan"


def source_hash(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def source_digest(source_locale: str, source_units: dict[str, str], field_source_locales=None) -> str:
    return source_hash(json.dumps([source_locale, source_units, field_source_locales or {}],
                                  sort_keys=True, ensure_ascii=False))


def field_hash(key: str, text: str, source_locale: str, field_source_locales: dict) -> str:
    actual_locale = field_source_locales.get(key, source_locale)
    return source_hash(text if actual_locale == source_locale else f"{actual_locale}\0{text}")


async def register_translation_source(connection, scope: str, subject_id: UUID, source_locale: str,
                                      source_units: dict[str, str], *, field_source_locales=None) -> tuple[str, UUID]:
    digest = source_digest(source_locale, source_units, field_source_locales)
    row = await connection.execute("""
        INSERT INTO public.scan_translation_sources (scope, subject_id, source_locale, digest)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (scope, subject_id) DO UPDATE
        SET source_locale = EXCLUDED.source_locale, digest = EXCLUDED.digest,
            revision = CASE WHEN public.scan_translation_sources.digest = EXCLUDED.digest
                THEN public.scan_translation_sources.revision ELSE EXCLUDED.revision END
        RETURNING revision
    """, (scope, subject_id, source_locale, digest))
    return digest, (await row.fetchone())[0]


async def matching_units(connection, scope: str, subject_id: UUID, source_locale: str,
                         source_units: dict[str, str], locale: str | None = None, *,
                         field_source_locales=None) -> tuple[dict, dict, dict, dict]:
    field_sources = field_source_locales or {}
    fields = {key: field_hash(key, value, source_locale, field_sources) for key, value in source_units.items()}
    rows = await connection.execute("""
        SELECT unit.locale, unit.field_key, unit.source_locale, unit.source_hash, unit.translated_text, unit.origin,
            unit.revision
        FROM public.scan_translation_units unit
        WHERE unit.scope = %s AND unit.subject_id = %s AND unit.field_key = ANY(%s)
            AND (%s::text IS NULL OR unit.locale = %s)
        ORDER BY unit.updated_at DESC, unit.origin DESC
    """, (scope, subject_id, list(fields), locale, locale))
    current, origins, stale, revisions = {}, {}, {}, {}
    for target, key, original_locale, original_hash, value, origin, revision in await rows.fetchall():
        if original_locale == source_locale and fields[key] == original_hash:
            current.setdefault(target, {})[key] = value
            origins.setdefault(target, {})[key] = origin
            revisions.setdefault(target, {})[key] = str(revision)
        else:
            old = stale.setdefault(target, {})
            if key not in old or (origin == "manual" and old[key]["origin"] != "manual"):
                old[key] = {"text": value, "origin": origin}
    for key, value in source_units.items():
        native_locale = field_sources.get(key, source_locale)
        if locale is None or locale == native_locale:
            current.setdefault(native_locale, {})[key] = value
            origins.setdefault(native_locale, {})[key] = "source"
    for target, values in current.items():
        for key in values:
            stale.get(target, {}).pop(key, None)
    return current, origins, stale, revisions


async def translation_state(connection, scope: str, subject_id: UUID, source_locale: str,
                            source_units: dict[str, str], *, field_source_locales=None) -> dict:
    current, origins, stale, revisions = await matching_units(
        connection, scope, subject_id, source_locale, source_units, field_source_locales=field_source_locales,
    )
    digest = source_digest(source_locale, source_units, field_source_locales)
    cursor = await connection.execute("""
        SELECT item.locale, item.digest, job.state, job.last_error,
            COALESCE(job.payload->>'source_revision' = source.revision::text, true),
            job.payload ? 'replace_revisions'
        FROM public.scan_translation_jobs item JOIN public.background_jobs job ON job.id = item.job_id
        JOIN public.scan_translation_sources source USING (scope, subject_id)
        WHERE item.scope = %s AND item.subject_id = %s
    """, (scope, subject_id))
    jobs = {locale: job for locale, *job in await cursor.fetchall()}
    ordered = ["en", *sorted(PUBLICATION_LOCALES - {"en"})]
    languages = []
    for locale in ordered:
        done = len(current.get(locale, {}))
        job_digest, job_status, error, current_revision, replacing = jobs.get(locale, (None, None, None, False, False))
        relevant = current_revision and job_digest == digest
        status = "missing"
        if relevant and job_status in {"queued", "running"} and (replacing or done < len(source_units)):
            status, error = job_status, None
        elif done == len(source_units):
            status = "source" if locale == source_locale else "ready"
            if not (relevant and replacing and job_status == "failed"):
                error = None
        elif relevant and job_status == "failed":
            status = job_status
        elif stale.get(locale) or (job_digest and (job_digest != digest or not current_revision)):
            status, error = "stale", None
        elif done:
            status, error = "partial", None
        languages.append({"locale": locale, "status": status, "done": done, "total": len(source_units),
                          "error": error, "stale": len(stale.get(locale, {}))})
    return {"source_locale": source_locale, "source_units": source_units.copy(), "languages": languages, "units": current,
            "origins": origins, "stale_units": stale, "revisions": revisions}


async def queue_translation(connection, scope: str, subject_id: UUID, source_locale: str,
                            source_units: dict[str, str], locales=None, *, actor_id: UUID, retry: bool = False,
                            protected_values=(), field_source_locales=None, replace: bool = False) -> UUID | None:
    targets = set(PUBLICATION_LOCALES if locales is None else locales)
    if replace and (not locales or len(locales) != 1 or retry or not targets <= PUBLICATION_LOCALES):
        raise ApiError(422, "SCAN_TRANSLATION_REQUEST", "单独翻译时请选择一种目标语言。")
    field_sources = field_source_locales or {}
    async with connection.transaction():
        digest, source_revision = await register_translation_source(
            connection, scope, subject_id, source_locale, source_units, field_source_locales=field_sources,
        )
        state = await translation_state(connection, scope, subject_id, source_locale, source_units,
                                        field_source_locales=field_sources)
        first_job = None
        for language in state["languages"]:
            locale, status = language["locale"], language["status"]
            if locale not in targets or status in {"source", "queued", "running"}:
                continue
            if not replace and (status == "ready" or retry != (status == "failed")):
                continue
            if replace:
                missing = {key: text for key, text in source_units.items() if field_sources.get(key, source_locale) != locale}
            else:
                missing = pending_fields(source_units, state["units"].get(locale, {}), state["stale_units"].get(locale, {}))
            if not missing:
                continue
            payload = {"scope": scope, "subject_id": str(subject_id), "source_locale": source_locale,
                       "locale": locale, "digest": digest, "source_units": missing,
                       "actor_id": str(actor_id), "source_revision": str(source_revision),
                       "protected_values": list(protected_values),
                       "field_source_locales": {key: field_sources[key] for key in missing if key in field_sources}}
            if replace:
                payload["replace_revisions"] = {key: state["revisions"].get(locale, {}).get(key) for key in missing}
            row = await connection.execute("""
                INSERT INTO public.background_jobs (kind, payload, max_attempts, available_at)
                VALUES (%s, %s, 2, clock_timestamp()) RETURNING id
            """, (TRANSLATION_JOB, Jsonb(payload)))
            job_id = (await row.fetchone())[0]
            await connection.execute("""
                INSERT INTO public.scan_translation_jobs (scope, subject_id, locale, digest, job_id)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (scope, subject_id, locale) DO UPDATE
                SET digest = EXCLUDED.digest, job_id = EXCLUDED.job_id
            """, (scope, subject_id, locale, digest, job_id))
            first_job = first_job or job_id
        if first_job:
            await connection.execute("NOTIFY pbdmps_jobs")
    return first_job


def pending_fields(source_units: dict, current: dict, stale: dict) -> dict[str, str]:
    return {key: text for key, text in source_units.items()
            if key not in current and stale.get(key, {}).get("origin") != "manual"}


async def store_units(connection, scope: str, subject_id: UUID, source_locale: str, source_units: dict[str, str],
                      locale: str, values: dict[str, str], origin: str, *, field_source_locales=None,
                      replace: bool = False) -> None:
    field_sources = field_source_locales or {}
    args = [(scope, subject_id, locale, key, source_locale, field_hash(key, source_units[key], source_locale, field_sources),
             value, origin, replace)
            for key, value in values.items() if key in source_units]
    async with connection.cursor() as cursor:
        await cursor.executemany("""
            INSERT INTO public.scan_translation_units
                (scope, subject_id, locale, field_key, source_locale, source_hash, translated_text, origin)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (scope, subject_id, locale, field_key, source_locale, source_hash) DO UPDATE
            SET translated_text = EXCLUDED.translated_text, origin = EXCLUDED.origin,
                revision = EXCLUDED.revision, updated_at = now()
            WHERE (%s OR EXCLUDED.origin = 'manual' OR public.scan_translation_units.origin <> 'manual')
                AND (public.scan_translation_units.translated_text, public.scan_translation_units.origin)
                    IS DISTINCT FROM (EXCLUDED.translated_text, EXCLUDED.origin)
        """, args)
        if scope == "qr" and origin == "automatic" and cursor.rowcount:
            await connection.execute("""
                UPDATE public.scan_translation_sources SET digest = digest WHERE scope = %s AND subject_id = %s
            """, (scope, subject_id))


async def save_manual_translation(connection, scope: str, subject_id: UUID, source_locale: str,
                                  source_units: dict[str, str], locale: str, values: dict[str, str], *,
                                  expected_revisions: dict[str, UUID | None], field_source_locales=None) -> tuple[dict, dict]:
    if values.keys() - source_units.keys():
        raise ValueError("这些原文字段已经变更，请刷新后重试。")
    if values.keys() != expected_revisions.keys():
        raise ValueError("请提供本次修改字段的译文版本。")
    field_sources = field_source_locales or {}
    if any(field_sources.get(key, source_locale) == locale for key in values):
        raise ValueError("请在资料编辑区修改原文。")
    async with connection.transaction():
        await register_translation_source(connection, scope, subject_id, source_locale, source_units,
                                          field_source_locales=field_sources)
        changed_sources = {key: source_units[key] for key in values}
        latest, origins, _, revisions = await matching_units(
            connection, scope, subject_id, source_locale, changed_sources, locale, field_source_locales=field_sources,
        )
        current_revisions = revisions.get(locale, {})
        conflicts = []
        for key, expected in expected_revisions.items():
            current_revision = current_revisions.get(key)
            if (str(expected) if expected else None) != current_revision:
                conflicts.append({"key": key, "current_text": latest.get(locale, {}).get(key),
                                  "current_revision": current_revision})
        if conflicts:
            raise ApiError(409, "SCAN_TRANSLATION_CONFLICT", "译文已被更新，请对照最新版本后再保存。",
                           details={"fields": conflicts})
        await store_units(connection, scope, subject_id, source_locale, source_units, locale, values, "manual",
                          field_source_locales=field_sources)
        before = {
            key: {"text": text, "origin": origins[locale][key]} for key, text in latest.get(locale, {}).items()
        }
        after = {key: {"text": text, "origin": "manual"} for key, text in values.items()}
        return before, after


async def ready_translations(connection, scope: str, subject_id: UUID, source_locale: str,
                             source_units: dict[str, str], *, field_source_locales=None) -> dict[str, dict[str, str]]:
    current, _, _, _ = await matching_units(connection, scope, subject_id, source_locale, source_units,
                                           field_source_locales=field_source_locales)
    return {locale: current.get(locale, {}) for locale in PUBLICATION_LOCALES
            if len(current.get(locale, {})) == len(source_units)}


async def active_job(connection, scope: str, subject_id: UUID, locale: str, digest: str, job_id: UUID,
                     *, lock: bool = False) -> bool:
    statement = """
        SELECT 1 FROM public.scan_translation_sources source
        JOIN public.scan_translation_jobs job ON (job.scope, job.subject_id) = (source.scope, source.subject_id)
        JOIN public.background_jobs task ON task.id = job.job_id
        WHERE source.scope = %s AND source.subject_id = %s AND source.digest = %s
            AND job.locale = %s AND job.digest = %s AND job.job_id = %s
            AND task.payload->>'source_revision' = source.revision::text
    """
    if lock:
        statement += " FOR UPDATE OF source"
    cursor = await connection.execute(statement, (scope, subject_id, digest, locale, digest, job_id))
    return await cursor.fetchone() is not None
