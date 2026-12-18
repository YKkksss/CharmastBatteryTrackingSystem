from copy import deepcopy
from uuid import UUID, uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.errors import ApiError


BASIC_FIELDS = {
    "product_name": "Battery name",
    "battery_category": "Battery category",
    "chemistry": "Battery chemistry",
    "rated_voltage": "Rated voltage",
    "rated_capacity": "Rated capacity",
    "nominal_energy": "Nominal energy",
    "approximate_weight": "Approximate weight",
    "manufacture_location": "Place of factory",
    "country_of_origin": "Country of origin",
}

FACTORY_LOCATION_LABELS = {
    "bg": "Адрес на фабриката", "cs": "Adresa výrobního závodu", "da": "Fabrikkens adresse",
    "de": "Adresse des Werks", "el": "Διεύθυνση εργοστασίου", "en": BASIC_FIELDS["manufacture_location"],
    "es": "Dirección de la fábrica", "et": "Tehase aadress", "fi": "Tehtaan osoite",
    "fr": "Adresse de l’usine", "ga": "Seoladh na monarchan", "hr": "Adresa tvornice",
    "hu": "A gyár címe", "it": "Indirizzo dello stabilimento", "lt": "Gamyklos adresas",
    "lv": "Rūpnīcas adrese", "mt": "Indirizz tal-fabbrika", "nl": "Adres van de fabriek",
    "pl": "Adres fabryki", "pt": "Endereço da fábrica", "ro": "Adresa fabricii",
    "sk": "Adresa výrobného závodu", "sl": "Naslov tovarne", "sv": "Fabrikens adress", "zh-CN": "制造地点",
}
SUBJECT_OWNERS = {
    "model_default": "model_id",
    "variant_default": "variant_id",
    "batch": "batch_id",
    "product_template": "product_template_id",
}


def basic_fields(document: dict, block_id: str) -> dict[str, dict]:
    return {
        field["semantic_key"]: field for field in document.get("fields", [])
        if field.get("block_id") == block_id and field.get("semantic_key") in BASIC_FIELDS
    }


def basic_info_view(document: dict) -> dict[str, str]:
    block = next((item for item in document.get("blocks", []) if item.get("semantic_key") == "battery_basic"), None)
    if block is None:
        return {}
    return {
        key: field["value"] for key, field in basic_fields(document, block["block_id"]).items()
        if field.get("type") == "text" and isinstance(field.get("value"), str)
    }


def with_basic_info(document: dict, values: dict[str, str | None], *, replace: bool = True) -> dict:
    updated = deepcopy(document)
    blocks = updated.setdefault("blocks", [])
    fields = updated.setdefault("fields", [])
    block = next((item for item in blocks if item.get("semantic_key") == "battery_basic"), None)
    if block is None:
        if not any(values.values()):
            return updated
        block = {
            "block_id": str(uuid4()), "semantic_key": "battery_basic", "title": "Basic information",
            "visible": True, "sort_order": 10,
        }
        blocks.append(block)
    existing = basic_fields(updated, block["block_id"])
    for index, (key, title) in enumerate(BASIC_FIELDS.items(), start=1):
        if not replace and key not in values:
            continue
        value = values.get(key) or None
        if key in existing:
            if existing[key].get("type") != "text":
                if key in values:
                    raise ApiError(409, "STATE_CONFLICT", "该字段已有结构化资料，请在资料编辑器中维护。")
                continue
            existing[key]["value"] = value
        elif value:
            fields.append({
                "field_id": str(uuid4()), "block_id": block["block_id"], "semantic_key": key,
                "label": title, "type": "text", "required": False, "visible": True,
                "sort_order": index * 10, "value": value,
            })
    return updated


async def adopted_source(
    connection, brand_id: UUID, model_id: UUID | None, variant_id: UUID | None,
) -> dict | None:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT s.subject_kind, r.id, r.revision_no, r.schema_version, r.source_locale,
                   r.source_data, r.logo_file_id, r.template_revision_id, r.model_source_revision_id,
                   r.product_template_source_revision_id
            FROM public.content_subjects AS s
            JOIN public.content_revisions AS r
              ON r.brand_id = s.brand_id AND r.subject_id = s.id AND r.id = s.effective_revision_id
            LEFT JOIN public.product_models AS m ON m.brand_id = s.brand_id AND m.id = %s
            WHERE s.brand_id = %s
              AND (s.subject_kind = 'brand_template' OR s.model_id = m.id OR s.variant_id = %s
                   OR s.product_template_id = m.product_template_id)
            ORDER BY CASE
                WHEN s.subject_kind = 'variant_default' THEN 1
                WHEN s.subject_kind = 'model_default' AND r.source_data ? 'product_content' THEN 2
                WHEN s.subject_kind = 'product_template' THEN 3
                WHEN s.subject_kind = 'model_default' THEN 4
                ELSE 5 END
            LIMIT 1
        """, (model_id, brand_id, variant_id))
        return await cursor.fetchone()


async def read_product_template_source(
    connection, brand_id: UUID, *, template_id: UUID | None = None, revision_id: UUID | None = None,
) -> dict | None:
    if revision_id is None:
        match = "t.id = %s AND r.id = s.effective_revision_id"
        identifier = template_id
    else:
        match = "r.id = %s"
        identifier = revision_id
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT s.subject_kind, r.id, r.revision_no, r.schema_version, r.source_locale,
                   r.source_data, r.logo_file_id, r.template_revision_id, r.model_source_revision_id,
                   t.id AS product_template_id, t.name AS template_name
            FROM public.product_content_templates t
            JOIN public.content_subjects s ON s.brand_id = t.brand_id AND s.product_template_id = t.id
            JOIN public.content_revisions r ON r.brand_id = s.brand_id AND r.subject_id = s.id
            WHERE t.brand_id = %s AND s.subject_kind = 'product_template' AND {match}
        """, (brand_id, identifier))
        return await cursor.fetchone()


def source_view(source: dict | None) -> dict | None:
    if source is None:
        return None
    return {"kind": source["subject_kind"], "revision_id": source["id"], "version": source["revision_no"]}


async def insert_entry_subject(connection, brand_id: UUID, kind: str, owner_id: UUID) -> UUID:
    column = SUBJECT_OWNERS[kind]
    insert = await connection.execute(f"""
        INSERT INTO public.content_subjects (brand_id, subject_kind, {column})
        VALUES (%s, %s, %s)
        RETURNING id
    """, (brand_id, kind, owner_id))
    return (await insert.fetchone())[0]


async def create_entry_subject(
    connection, brand_id: UUID, kind: str, owner_id: UUID, actor_id: UUID,
    source: dict | None, basic_info: dict[str, str | None] | None = None,
    *, model_id: UUID | None = None,
) -> None:
    subject = await insert_entry_subject(connection, brand_id, kind, owner_id)
    empty = {"summary": {}, "theme": {}, "blocks": [], "fields": [], "attachments": []}
    snapshot = source or {}
    source_kind = snapshot.get("subject_kind")
    document = snapshot.get("source_data", empty)
    if basic_info is not None:
        document = with_basic_info(document, basic_info, replace=False)
    if kind == "batch" and model_id is not None:
        from app.modules.catalog.scan_title_inheritance import pin_batch_scan_layout, with_scan_layout

        document = await pin_batch_scan_layout(connection, brand_id, model_id, with_scan_layout(document, {}))
    await append_entry_revision(
        connection, brand_id, subject, actor_id, document, snapshot.get("source_locale", "en"),
        version=1, previous_id=None, schema_version=snapshot.get("schema_version", 1),
        logo_file_id=snapshot.get("logo_file_id"),
        template_id=snapshot.get("id" if source_kind == "brand_template" else "template_revision_id"),
        model_source_id=snapshot.get("id" if source_kind == "model_default" else "model_source_revision_id"),
        variant_source_id=snapshot.get("id") if source_kind == "variant_default" else None,
        product_source_id=snapshot.get("id" if source_kind == "product_template" else "product_template_source_revision_id"),
        inherited_refs_from=snapshot.get("id"), adopt=kind == "model_default" and source_kind == "product_template",
    )


async def append_entry_revision(
    connection, brand_id: UUID, subject_id: UUID, actor_id: UUID,
    document: dict, source_locale: str, *, version: int, previous_id: UUID | None,
    template_id: UUID | None, model_source_id: UUID | None, variant_source_id: UUID | None,
    schema_version: int = 1, logo_file_id: UUID | None = None, adopt: bool = False,
    copy_refs: bool = True, inherited_refs_from: UUID | None = None,
    product_source_id: UUID | None = None,
) -> UUID:
    result = await connection.execute("""
        WITH revision AS (
            INSERT INTO public.content_revisions
                (brand_id, subject_id, revision_no, revision_kind, parent_revision_id, schema_version,
                 source_locale, source_data, content_hash, logo_file_id, created_by, template_revision_id,
                 model_source_revision_id, variant_source_revision_id, product_template_source_revision_id)
            SELECT %s, %s,
                   (SELECT COALESCE(MAX(revision_no), 0) + 1 FROM public.content_revisions
                    WHERE brand_id = %s AND subject_id = %s),
                   'draft', %s, %s, %s, document,
                   sha256(convert_to(document::text || COALESCE(logo_id::text, ''), 'UTF8')), logo_id,
                   %s, %s, %s, %s,
                   COALESCE(%s::uuid, (SELECT product_template_source_revision_id
                                      FROM public.content_revisions WHERE brand_id = %s AND id = %s))
            FROM (VALUES (%s::jsonb, %s::uuid)) AS source(document, logo_id)
            RETURNING id
        )
        UPDATE public.content_subjects AS s
        SET draft_revision_id = revision.id, draft_version = %s,
            effective_revision_id = CASE WHEN %s THEN revision.id ELSE s.effective_revision_id END
        FROM revision
        WHERE s.brand_id = %s AND s.id = %s
        RETURNING revision.id
    """, (
        brand_id, subject_id, brand_id, subject_id, previous_id, schema_version, source_locale,
        actor_id, template_id, model_source_id, variant_source_id, product_source_id, brand_id, previous_id,
        Jsonb(document), logo_file_id,
        version, adopt, brand_id, subject_id,
    ))
    revision_id = (await result.fetchone())[0]
    source_revision_id = inherited_refs_from or previous_id
    if copy_refs and source_revision_id:
        await connection.execute("""
            INSERT INTO public.revision_file_refs (
                brand_id, revision_id, slot_key, role, file_version_id, grant_id,
                category_id, display_name, description, version_label, visible, sort_order, external_url
            )
            SELECT brand_id, %s, slot_key, role, file_version_id, grant_id,
                   category_id, display_name, description, version_label, visible, sort_order, external_url
            FROM public.revision_file_refs
            WHERE brand_id = %s AND revision_id = %s
        """, (revision_id, brand_id, source_revision_id))
    return revision_id


async def entry_draft(connection, brand_id: UUID, kind: str, entry_id: UUID, *, locked: bool = False) -> dict | None:
    column = SUBJECT_OWNERS[kind]
    if locked:
        result = await connection.execute(f"""
            SELECT 1 FROM public.content_subjects WHERE brand_id = %s AND {column} = %s FOR UPDATE
        """, (brand_id, entry_id))
        if await result.fetchone() is None:
            return None
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT s.id AS subject_id, s.draft_version, r.id, r.source_data, r.source_locale, r.schema_version,
                   r.logo_file_id, r.template_revision_id, r.model_source_revision_id, r.variant_source_revision_id,
                   s.effective_revision_id AS adopted_revision_id, effective.revision_no AS adopted_version
            FROM public.content_subjects AS s
            JOIN public.content_revisions AS r
              ON r.brand_id = s.brand_id AND r.subject_id = s.id AND r.id = s.draft_revision_id
            LEFT JOIN public.content_revisions AS effective
              ON effective.brand_id = s.brand_id AND effective.subject_id = s.id AND effective.id = s.effective_revision_id
            WHERE s.brand_id = %s AND s.{column} = %s
        """, (brand_id, entry_id))
        return await cursor.fetchone()


def model_defaults_view(row: dict) -> dict:
    return {
        "subject_id": row["subject_id"],
        "basic_info": basic_info_view(row["source_data"]),
        "version": row["draft_version"],
        "adopted_revision_id": row["adopted_revision_id"],
        "adopted_version": row["adopted_version"],
    }


async def save_entry_basics(
    connection, brand_id: UUID, actor_id: UUID, row: dict, values: dict[str, str], *, adopt: bool = False,
) -> bool:
    document = with_basic_info(row["source_data"], values)
    if document == row["source_data"] and (not adopt or row["adopted_revision_id"] == row["id"]):
        return False
    await append_entry_revision(
        connection, brand_id, row["subject_id"], actor_id, document, row["source_locale"],
        version=row["draft_version"] + 1, previous_id=row["id"], template_id=row["template_revision_id"],
        model_source_id=row["model_source_revision_id"], variant_source_id=row["variant_source_revision_id"],
        schema_version=row["schema_version"], logo_file_id=row["logo_file_id"], adopt=adopt,
    )
    return True


async def save_basic_info(
    connection, brand_id: UUID, batch_id: UUID, actor_id: UUID, values: dict[str, str],
) -> bool:
    row = await entry_draft(connection, brand_id, "batch", batch_id, locked=True)
    if row is None:
        raise ApiError(409, "STATE_CONFLICT", "当前批次没有可编辑的资料草稿。")
    return await save_entry_basics(connection, brand_id, actor_id, row, values)
