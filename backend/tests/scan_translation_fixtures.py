from uuid import UUID

import psycopg

from app.modules.catalog.scan_translation import unit_options
from app.modules.translation.engine import register_translation_source, store_units


async def fill_qr_test_translations(client, database_dsn, qr):
    response = await client.get(f"{qr}/translations")
    assert response.status_code == 200, response.text
    progress = response.json()["data"]
    source_locale = progress["source_locale"]
    units = progress["source_units"]
    qr_id = UUID(qr.rsplit("/", 1)[1])
    options = unit_options(source_locale, units)
    async with await psycopg.AsyncConnection.connect(database_dsn) as connection:
        await register_translation_source(connection, "qr", qr_id, source_locale, units, **options)
        for language in progress["languages"]:
            if language["status"] not in {"source", "ready"}:
                await store_units(
                    connection, "qr", qr_id, source_locale, units, language["locale"], units, "automatic", **options,
                )
