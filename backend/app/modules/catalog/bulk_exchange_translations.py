from collections import defaultdict
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, StringConstraints, model_validator

from app.errors import ApiError
from app.modules.audit_changes import translation_audit
from app.modules.catalog.bulk_validation import calculate_digest
from app.modules.catalog.entry_schemas import EntryInput
from app.modules.catalog.product_content import clean_text
from app.modules.catalog.scan_translation import ScanTranslationLocale, source_units, unit_options, validate_translated_value
from app.modules.translation.engine import field_hash, register_translation_source
from app.modules.translation.translate_worker import protected_pattern


Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
FieldKey = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+$", max_length=256)]
StoredText = Annotated[str, StringConstraints(min_length=1), AfterValidator(clean_text)]


class ExchangeTranslationUnit(EntryInput):
    locale: ScanTranslationLocale
    field_key: FieldKey
    source_locale: ScanTranslationLocale
    source_hash: Digest
    translated_text: StoredText
    origin: Literal["manual", "automatic"]

    def identity(self) -> tuple[str, str, str, str]:
        return self.locale, self.field_key, self.source_locale, self.source_hash


class ExchangeScanTranslations(EntryInput):
    version: Literal[1]
    source_qr_id: UUID
    revision_digest: Digest
    units: list[ExchangeTranslationUnit]

    @model_validator(mode="after")
    def unique_units(self):
        if len({unit.identity() for unit in self.units}) != len(self.units):
            raise ValueError("译文包含重复的语言、字段和原文版本。")
        return self


async def qr_translation_records(connection, qr_ids: list[UUID], *, include_text: bool = False) -> dict:
    if not qr_ids:
        return {}
    fields = "locale, field_key, source_locale, source_hash, revision"
    if include_text:
        fields += ", translated_text, origin"
    result = await connection.execute(f"""
        SELECT subject_id, {fields} FROM public.scan_translation_units
        WHERE scope = 'qr' AND subject_id = ANY(%s::uuid[])
        ORDER BY subject_id, updated_at, locale, field_key, source_locale, source_hash
    """, (qr_ids,))
    records = defaultdict(list)
    for subject_id, *record in await result.fetchall():
        records[subject_id].append(record)
    return records


def translation_revision_digest(records: list) -> str:
    return calculate_digest([(*record[:4], str(record[4])) for record in records])


def export_qr_translations(qr_id: UUID, records: list) -> dict:
    return {
        "version": 1, "source_qr_id": str(qr_id), "revision_digest": translation_revision_digest(records),
        "units": [
            {"locale": locale, "field_key": key, "source_locale": source_locale, "source_hash": source_hash,
             "translated_text": value, "origin": origin}
            for locale, key, source_locale, source_hash, _, value, origin in records
        ],
    }


def check_qr_translations(archive: ExchangeScanTranslations, page: dict) -> tuple[dict, dict]:
    locale = page["locale"]
    units = source_units(page)
    options = unit_options(locale, units)
    field_locales = options.get("field_source_locales", {})
    hashes = {key: field_hash(key, original, locale, field_locales) for key, original in units.items()}
    pattern = protected_pattern([value for value in page["identity"].values() if value])
    for entry in archive.units:
        key = entry.field_key
        if entry.source_locale == locale and entry.source_hash == hashes.get(key):
            if entry.locale == field_locales.get(key, locale):
                raise ApiError(422, "SCAN_TRANSLATION_VALUE", "译文语言与字段原文语言相同。", details={"field": key})
            validate_translated_value(key, units[key], entry.translated_text, pattern)
    return units, options


def stored_translations(records):
    return {tuple(record[:4]): {"text": record[5], "origin": record[6]} for record in records}


async def import_qr_translations(
    connection, qr_id: UUID, archive: ExchangeScanTranslations, page: dict,
) -> tuple[int, list[dict]]:
    units, options = check_qr_translations(archive, page)
    await register_translation_source(connection, "qr", qr_id, page["locale"], units, **options)
    before = stored_translations((await qr_translation_records(connection, [qr_id], include_text=True))[qr_id])
    rows = [(qr_id, *unit.identity(), unit.translated_text, unit.origin, archive.source_qr_id == qr_id)
            for unit in archive.units]
    async with connection.cursor() as cursor:
        await cursor.executemany("""
            INSERT INTO public.scan_translation_units AS current_unit
                (scope, subject_id, locale, field_key, source_locale, source_hash, translated_text, origin, updated_at)
            VALUES ('qr', %s, %s, %s, %s, %s, %s, %s, clock_timestamp())
            ON CONFLICT (scope, subject_id, locale, field_key, source_locale, source_hash) DO UPDATE
            SET translated_text = EXCLUDED.translated_text, origin = EXCLUDED.origin,
                updated_at = EXCLUDED.updated_at, revision = EXCLUDED.revision
            WHERE (current_unit.origin <> 'manual' OR (EXCLUDED.origin = 'manual' AND %s))
                AND (current_unit.translated_text, current_unit.origin)
                    IS DISTINCT FROM (EXCLUDED.translated_text, EXCLUDED.origin)
        """, rows)
        count = cursor.rowcount
    if not count:
        return 0, []
    after = stored_translations((await qr_translation_records(connection, [qr_id], include_text=True))[qr_id])
    current_hashes = {key: field_hash(key, text, page["locale"], options.get("field_source_locales", {}))
                      for key, text in units.items()}
    values = defaultdict(lambda: ({}, {}))
    for identity, value in after.items():
        if before.get(identity) == value:
            continue
        locale, key, source_locale, source_hash = identity
        field = key if source_locale == page["locale"] and source_hash == current_hashes.get(key) else (
            f"{key} ({source_locale}/{source_hash})"
        )
        old, new = values[locale]
        if identity in before:
            old[field] = before[identity]
        new[field] = value
    return count, [translation_audit(locale, *pair) for locale, pair in sorted(values.items())]
