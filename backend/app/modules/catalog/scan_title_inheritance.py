from uuid import UUID

from app.modules.catalog.entry_content import entry_draft
from app.modules.catalog.scan_layout import apply_default_sections, page_layout
from app.modules.catalog.scan_templates import active_scan_template


_LAYOUT = "scan_layout"
_BASELINE = "inherited_scan_layout"
_MAP_FIELDS = ("colors", "field_order", "hidden_fields", "required_fields", "row_order", "hidden_rows")


def model_scan_layout(document: dict) -> dict:
    layout = saved_scan_layout(document)
    return {key: layout[key] for key in ("h1", "title") if layout.get(key)}


def effective_scan_layout(inherited: dict, overrides: dict) -> dict:
    layout = {**inherited, **overrides}
    for key in _MAP_FIELDS:
        if key in inherited and key in overrides:
            layout[key] = {**inherited[key], **overrides[key]}
    return layout


def saved_scan_layout(document: dict) -> dict:
    return document.get(_LAYOUT) or {}


def inherited_batch_layout(document: dict) -> dict:
    return document.get(_BASELINE) or {}


def batch_can_adopt_layout(document: dict) -> bool:
    return _BASELINE not in document


def batch_scan_page(document: dict, overrides: dict | None = None) -> tuple[dict, dict]:
    layout = effective_scan_layout(
        inherited_batch_layout(document), saved_scan_layout(document) if overrides is None else overrides,
    )
    return apply_default_sections(document, layout), page_layout(layout)


async def current_model_defaults(connection, brand_id: UUID, model_id: UUID) -> dict:
    _, brand_layout = await active_scan_template(connection, brand_id)
    model = await entry_draft(connection, brand_id, "model_default", model_id)
    overrides = model_scan_layout(model["source_data"]) if model else {}
    return effective_scan_layout(brand_layout, overrides)


async def pin_batch_scan_layout(connection, brand_id: UUID, model_id: UUID, document: dict) -> dict:
    layout = await current_model_defaults(connection, brand_id, model_id)
    return {**document, _BASELINE: layout}


def with_scan_layout(document: dict, layout: dict | None) -> dict:
    if layout is None:
        return document
    updated = {**document}
    if layout:
        updated[_LAYOUT] = layout
    else:
        updated.pop(_LAYOUT, None)
    return updated
