import re
from base64 import b64encode
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from html import escape
from itertools import groupby
from pathlib import Path
from urllib.parse import urlsplit

from app.modules.catalog.entry_content import BASIC_FIELDS, FACTORY_LOCATION_LABELS
from app.modules.catalog.product_content import CAPACITY, LABEL_SYMBOLS, file_section, project_content
from app.modules.catalog.scan_title import render_scan_title


PAGE_CSS = Path(__file__).with_name("publication_page.css").read_text(encoding="utf-8")
LABEL_IMAGES = {
    key: "data:image/png;base64," + b64encode(
        (Path(__file__).with_name("label_symbols") / f"{name}.png").read_bytes()
    ).decode("ascii")
    for key, name in LABEL_SYMBOLS.items()
}
PAGE_LAYOUT_CSS = Path(__file__).with_name("publication_page_layout.css").read_text(encoding="utf-8")
LAYOUT_VARIANTS = ("single_column", "wide")
PAGE_COLORS = {
    "heading": (".brand-page .hero h1", "color"),
    "section_heading": (".brand-page .panel h2", "color"),
    "table_header_background": (".brand-page .table-scroll th", "background-color"),
    "table_header_text": (".brand-page .table-scroll th", "color"),
    "table_border": (".brand-page .table-scroll, .brand-page .table-scroll :is(th,td)", "border-color"),
    "table_background": (".brand-page .table-scroll table, .brand-page .table-scroll tbody td", "background-color"),
}
HEX_COLOR = re.compile(r"#[0-9A-Fa-f]{6}")
LANGUAGE_NAMES = {
    "bg": "Български", "cs": "Čeština", "da": "Dansk", "de": "Deutsch", "el": "Ελληνικά",
    "en": "English", "es": "Español", "et": "Eesti", "fi": "Suomi", "fr": "Français", "ga": "Gaeilge",
    "hr": "Hrvatski", "hu": "Magyar", "it": "Italiano", "lt": "Lietuvių", "lv": "Latviešu", "mt": "Malti",
    "nl": "Nederlands", "pl": "Polski", "pt": "Português", "ro": "Română", "sk": "Slovenčina",
    "sl": "Slovenščina", "sv": "Svenska", "zh-CN": "简体中文",
}
ENGLISH_LANGUAGE_NAMES = {
    "en": "English", "bg": "Bulgarian", "hr": "Croatian", "cs": "Czech", "da": "Danish", "nl": "Dutch",
    "et": "Estonian", "fi": "Finnish", "fr": "French", "de": "German", "el": "Greek", "hu": "Hungarian",
    "ga": "Irish", "it": "Italian", "lv": "Latvian", "lt": "Lithuanian", "mt": "Maltese", "pl": "Polish",
    "pt": "Portuguese", "ro": "Romanian", "sk": "Slovak", "sl": "Slovenian", "es": "Spanish", "sv": "Swedish",
    "zh-CN": "Simplified Chinese",
}
LANGUAGE_SCRIPT = """const choices = [...document.querySelectorAll('#languages li')];
const context = new URLSearchParams(location.search);
for (const choice of choices) {
  const link = choice.querySelector('a');
  if (!link) continue;
  const target = new URL(link.href);
  const qr = target.searchParams.get('qr');
  target.search = context.toString();
  target.searchParams.delete('fallback');
  target.searchParams.set('lang', choice.dataset.locale);
  if (qr) target.searchParams.set('qr', qr);
  link.href = target.href;
}
const filter = document.querySelector('#language-filter');
const empty = document.querySelector('#language-empty');
filter?.addEventListener('input', () => {
  const query = filter.value.trim().toLowerCase();
  choices.forEach(choice => { choice.hidden = !choice.textContent.toLowerCase().includes(query); });
  empty.hidden = choices.some(choice => !choice.hidden);
});
const fallback = context.get('fallback');
const notice = document.querySelector('#language-fallback');
if (fallback && /^(?:[a-z]{2}|zh-CN)$/.test(fallback) && fallback !== document.documentElement.lang
    && !choices.some(choice => choice.dataset.locale === fallback && choice.querySelector('a'))) {
  notice.querySelector('strong').textContent = Intl.DisplayNames
    ? new Intl.DisplayNames([document.documentElement.lang], {type: 'language'}).of(fallback) : fallback;
  notice.hidden = false;
}
const header = document.querySelector('.page-header');
const menu = header.querySelector('details');
if (menu) {
  document.addEventListener('click', event => {
    if (!menu.contains(event.target) || event.target.closest('a')) menu.open = false;
  });
  document.addEventListener('keydown', event => {
    if (menu.open && event.key === 'Escape') {
      menu.open = false;
      menu.querySelector('summary').focus();
    }
  });
  if ('ResizeObserver' in window) {
    new ResizeObserver(() => {
      document.body.style.setProperty('--header-height', header.offsetHeight + 'px');
      if (!menu.offsetWidth) menu.open = false;
    }).observe(header);
  }
}"""
LANGUAGE_CSP = b64encode(sha256(LANGUAGE_SCRIPT.encode()).digest()).decode()
AUTO_LANGUAGE_SCRIPT = """const target = new URL(location.href);
if (!target.searchParams.has('lang') && !target.searchParams.has('fallback')) {
  const languages = document.documentElement.dataset.availableLanguages.split(' ');
  const preferences = navigator.languages?.length ? navigator.languages : [navigator.language];
  const match = preferences.filter(Boolean).map(preference => {
    const tag = preference.toLowerCase();
    const base = tag.split('-')[0];
    if (base === 'zh' && /(?:^|-)(hant|hk|mo|tw)(?:-|$)/.test(tag)) return undefined;
    return languages.find(code => code.toLowerCase() === tag)
      || languages.find(code => code.toLowerCase().split('-')[0] === base);
  }).find(Boolean);
  if (match && match !== document.documentElement.lang) {
    target.searchParams.set('lang', match);
    location.replace(target.href);
  }
}"""
AUTO_LANGUAGE_CSP = b64encode(sha256(AUTO_LANGUAGE_SCRIPT.encode()).digest()).decode()
FIELD_NAMES_ZH = {
    "product_name": "电池名称", "battery_category": "电池类别", "chemistry": "化学体系",
    "rated_voltage": "额定电压", "rated_capacity": "额定容量", "nominal_energy": "标称能量",
    "approximate_weight": "近似重量", "manufacture_location": "制造地点", "country_of_origin": "原产国",
}
HERO_KPI_KEYS = ("rated_capacity", "nominal_energy", "rated_voltage", "approximate_weight")
HERO_VISUAL_BRANDS = {"charmast", "vrurc", "veger", "coowisty", "viyisi"}
FILE_TYPES = {"application/pdf": "PDF", "image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WebP", "image/gif": "GIF"}
IDENTITY_KEYS = ("model", "color", "batch_code", "manufacture_month")
BRAND_HOSTS = {
    "service.charmast.com": "charmast", "service.vrurcpower.com": "vrurc", "service.vegerpower.com": "veger",
    "service.orfeika.com": "orfeika", "service.coowisty.com": "coowisty", "service.viyisilife.com": "viyisi",
}
BASIC_GROUPS = (
    ("battery-identity", "Battery identity", "电池识别",
     ("product_name", "battery_category", "chemistry", "model", "brand_name", "color", "batch_code")),
    ("electrical", "Electrical specifications", "电气规格", CAPACITY),
    ("manufacturing", "Manufacturing details", "制造信息", ("manufacture_month", "manufacture_location", "country_of_origin")),
)


@dataclass(frozen=True)
class PageLabels:
    heading: str
    basic: str
    documents: str
    view_documents: str
    contents: str
    brand_website: str
    language: str
    view: str
    download: str
    top: str
    skip: str
    identity: tuple[str, str, str, str]
    choose_language: str
    close: str
    image: str
    language_search: str
    language_empty: str
    language_fallback: str


COPY = {
    "en": PageLabels(
        "Battery information", "Basic information", "Documents", "Test reports", "Contents", "Home",
        "Current language", "View", "Download", "Back to top", "Skip to content",
        ("Brand model", "Colour", "Batch number", "Manufactured"), "Choose a language", "Close", "Product image",
        "Search by name or code", "No matching languages", "is unavailable. This page is shown in",
    ),
    "zh-CN": PageLabels(
        "电池资料", "基本信息", "附件", "测试报告", "本页目录", "品牌官网",
        "当前语言", "查看", "下载", "返回顶部", "跳至正文", ("品牌型号", "颜色", "实际批号", "制造年月"),
        "选择语言", "关闭", "产品图片", "搜索语言名称或代码", "没有匹配的语言", "暂未提供。当前显示语言为",
    ),
}

FILE_ACTION_LABELS = {
    "bg": ("Преглед", "Изтегляне"),
    "cs": ("Zobrazit", "Stáhnout"),
    "da": ("Vis", "Download"),
    "de": ("Anzeigen", "Herunterladen"),
    "el": ("Προβολή", "Λήψη"),
    "es": ("Ver", "Descargar"),
    "et": ("Vaata", "Laadi alla"),
    "fi": ("Näytä", "Lataa"),
    "fr": ("Consulter", "Télécharger"),
    "ga": ("Féach", "Íoslódáil"),
    "hr": ("Prikaži", "Preuzmi"),
    "hu": ("Megtekintés", "Letöltés"),
    "it": ("Visualizza", "Scarica"),
    "lt": ("Peržiūrėti", "Atsisiųsti"),
    "lv": ("Skatīt", "Lejupielādēt"),
    "mt": ("Ara", "Niżżel"),
    "nl": ("Bekijken", "Downloaden"),
    "pl": ("Wyświetl", "Pobierz"),
    "pt": ("Ver", "Descarregar"),
    "ro": ("Vizualizează", "Descarcă"),
    "sk": ("Zobraziť", "Stiahnuť"),
    "sl": ("Prikaži", "Prenesi"),
    "sv": ("Visa", "Ladda ner"),
}


def publication_ui_labels(locale: str) -> dict:
    labels = COPY.get(locale, COPY["en"])
    if actions := FILE_ACTION_LABELS.get(locale):
        labels = replace(labels, view=actions[0], download=actions[1])
    chinese = locale == "zh-CN"
    return {
        **asdict(labels),
        "manufacturer": "制造商" if chinese else "Manufacturer",
        "other_reports": "其他报告" if chinese else "Other reports",
        "basic_groups": {key: zh if chinese else en for key, en, zh, _ in BASIC_GROUPS},
        "field_labels": FIELD_NAMES_ZH if chinese else BASIC_FIELDS,
    }


def localized_approved(approved: dict, locale: str) -> dict:
    localized = (approved.get("translations") or {}).get(locale, {})
    result = {**approved, "locale": locale}
    for key in ("page_content", "basic_info", "layout", "ui_labels"):
        if key in localized:
            result[key] = localized[key]
    if attachment_labels := localized.get("attachment_labels"):
        result["attachments"] = [
            {**item, **{key: value for key, value in attachment_labels.get(item["slot_key"], {}).items()
                        if key in {"display_name", "description", "category_name"}}}
            for item in approved["attachments"]
        ]
    return result


@dataclass(frozen=True)
class PublishedFile:
    url: str
    name: str
    kind: str
    version: str = ""
    external: bool = False

    @property
    def download_name(self) -> str:
        suffix = self.kind.lower() if self.url.endswith("/content") else self.url.rsplit(".", 1)[-1]
        basename = self.name.translate(str.maketrans({"/": "_", "\\": "_"})).strip(" .") or "document"
        return basename if basename.lower().endswith(f".{suffix}") else f"{basename}.{suffix}"


@dataclass(frozen=True)
class InfoRow:
    label: str
    value: str
    file: PublishedFile | None = None
    href: str | None = None
    key: str = ""
    role: str = ""
    kind: str = "text"
    structured: dict | None = None
    image_url: str | None = None
    category_id: str = ""
    category_name: str = ""


@dataclass(frozen=True)
class Section:
    anchor: str
    title: str
    rows: tuple[InfoRow, ...]
    number: str = ""
    groups: tuple[dict, ...] = ()


def field_row(row: dict, assets: dict[str, str]) -> InfoRow:
    structured = row.get("structured") or {}
    return InfoRow(
        row["label"], row["value"], href=row.get("href"), key=row.get("key", ""), kind=row.get("kind", "text"),
        structured=structured,
        image_url=assets.get(structured.get("slot_key", "")) if row.get("kind") == "image" else None,
    )


def combine_documents(sections: tuple[Section, ...], locale: str) -> tuple[Section, ...]:
    parts = {section.anchor: section for section in sections if section.anchor in {"declaration", "documents"}}
    if not parts:
        return sections
    defaults = {"符合性声明", "声明与文件", "相关测试报告", "Declaration of conformity",
                "Declarations and documents", "Related test reports"}
    ordered = [parts[key] for key in ("declaration", "documents") if key in parts]
    title = next((part.title for part in ordered if part.title not in defaults),
                 "相关合规文件" if locale == "zh-CN" else "Related compliance documents")
    combined = Section("documents", title, tuple(row for part in ordered for row in part.rows),
                       groups=tuple(group for part in ordered for group in part.groups))
    result = []
    for section in sections:
        if section.anchor in parts:
            if not combined:
                continue
            section, combined = combined, None
        result.append(replace(section, number=f"{len(result) + 1:02d}"))
    return tuple(result)


def sections_for(approved: dict, assets: dict[str, str], labels: PageLabels) -> tuple[Section, ...]:
    location = FACTORY_LOCATION_LABELS.get(approved["locale"], FACTORY_LOCATION_LABELS["en"])
    if (content := approved.get("page_content")) is not None:
        draft = approved.get("draft_preview", False)
        sections = tuple(section for section in (
            Section(
                "documents" if item["key"] == "reports" else item["key"], item["title"],
                tuple(field_row({**row, "label": location} if row.get("key") == "manufacture_location" else row, assets)
                      for row in item["rows"] if row.get("key") != "factory_model"
                      and not (row.get("group") and item.get("groups")))
                + tuple(attachment_row(file, assets) for file in approved["attachments"]
                        if file.get("role") not in {"logo", "favicon"}
                        and not file.get("content_inline")
                        and file_section(file) == item["key"] and file["slot_key"] in assets),
                item["number"], tuple(item.get("groups", ())),
            ) for item in content["sections"] if item["title"]
        ) if draft or section.rows or section.groups)
        combined = combine_documents(sections, approved["locale"])
        return tuple(section for section in combined
                     if section.anchor != "documents" or section_has_content(section, assets))
    names = (approved.get("ui_labels") or {}).get("field_labels") or (
        FIELD_NAMES_ZH if approved["locale"] == "zh-CN" else BASIC_FIELDS
    )
    names = {**names, "manufacture_location": location}
    facts = tuple(InfoRow(names.get(item["key"]) or BASIC_FIELDS.get(item["key"], item["key"]),
                          item["value"], key=item["key"]) for item in approved["basic_info"] if item["key"] != "factory_model")
    files = tuple(
        attachment_row(item, assets) for item in approved["attachments"]
        if item.get("role") not in {"logo", "favicon"} and item["slot_key"] in assets
    )
    return tuple(section for section in (
        Section("basic", labels.basic, facts, "01"), Section("documents", labels.documents, files),
    ) if section.rows)


def section_has_content(section: Section, assets: dict[str, str]) -> bool:
    if any(row.file or row.image_url or row.value.strip() or row.href for row in section.rows):
        return True
    return any(
        any(str(value).strip() for value in (row.get("values") or {}).values())
        or row.get("href")
        or row.get("image_slot_key") in assets
        for group in section.groups
        for row in group.get("rows", ())
    )


def attachment_row(item: dict, assets: dict[str, str]) -> InfoRow:
    return InfoRow(
        item["display_name"], item["description"],
        PublishedFile(assets[item["slot_key"]], item["display_name"], FILE_TYPES.get(item.get("media_type"), ""),
                      item.get("version_label") or "", external=bool(item.get("external_url"))),
        role=item.get("role", ""), category_id=str(item.get("category_id") or ""),
        category_name=item.get("category_name") or "",
    )


def project_for_page(document: dict, basic: list[dict], identity: dict, locale: str, *, draft_preview: bool = False,
                     layout: dict | None = None) -> dict | None:
    names = FIELD_NAMES_ZH if locale == "zh-CN" else BASIC_FIELDS
    return project_content(document, basic, identity, locale, names, draft_preview=draft_preview, layout=layout)


def render_file(item: PublishedFile, labels: PageLabels) -> str:
    url = escape(item.url)
    meta = escape(" · ".join(part for part in (item.kind or ("HTTPS" if item.external else ""), item.version) if part))
    if item.external:
        return f"""<div class="file-row"><span class="file-type">{meta}</span><span class="file-actions">
<a class="file-view" href="{url}" aria-label="{escape(f'{labels.view} {item.name}')}" target="_blank" rel="noopener noreferrer">{escape(labels.view)}</a>
</span></div>"""
    return f"""<div class="file-row"><span class="file-type">{meta}</span><span class="file-actions">
<a class="file-view" href="{url}" aria-label="{escape(f'{labels.view} {item.name}')}" target="_blank" rel="noopener">{escape(labels.view)}</a>
<a class="file-download" href="{url}" aria-label="{escape(f'{labels.download} {item.name}')}" download="{escape(item.download_name)}">{escape(labels.download)}</a>
</span></div>"""


def render_rows(rows: list[InfoRow], labels: PageLabels) -> str:
    return '<dl class="fields">' + "".join(render_row(row, labels) for row in rows) + "</dl>" if rows else ""


def render_row(row: InfoRow, labels: PageLabels) -> str:
    value = escape(row.value)
    if row.key in LABEL_IMAGES and row.kind in {"text", "textarea"}:
        return (f'<div class="field-row label-symbol"><dt><img src="{LABEL_IMAGES[row.key]}" alt="" '
                f'width="48" height="42">{escape(row.label)}</dt><dd class="field-value">{value or "—"}</dd></div>')
    if row.image_url:
        value = published_image(row.image_url, row.label, "inline-field-image")
    elif row.kind == "list" and (items := (row.structured or {}).get("items")):
        values = "".join(f'<li>{escape(item["value"] or "—")}</li>' for item in items)
        value = f'<ul class="group-list">{values}</ul>'
    elif row.kind == "table" and (columns := (row.structured or {}).get("columns")):
        rows = row.structured.get("rows", [])
        value = render_table(row.label, columns, rows, column_key="id")
    elif href := public_href(row.href):
        value = f'<a href="{escape(href)}" target="_blank" rel="noopener">{value or escape(labels.view)}</a>'
    if row.kind in {"list", "table", "image"}:
        return (f'<div class="field-row structured-field"><dt>{escape(row.label)}</dt>'
                f'<dd class="field-value">{value or "—"}</dd></div>')
    return f'<div class="field-row"><dt>{escape(row.label)}</dt><dd class="field-value">{value or "—"}</dd></div>'


def published_image(url: str, description: str, css_class: str = "published-image") -> str:
    return f'<img class="{css_class}" src="{escape(url)}" alt="{escape(description)}" loading="lazy">'


def render_attachments(rows: list[InfoRow], labels: PageLabels) -> str:
    cards = "".join(render_attachment(row, labels) for row in rows)
    return f'<div class="attachments">{cards}</div>' if cards else ""


def render_attachment(row: InfoRow, labels: PageLabels) -> str:
    file = row.file
    if file is None:
        return ""
    role_attr = f' data-role="{escape(row.role)}"' if row.role else ""
    image = published_image(file.url, row.label) if row.role in {"product_image", "symbol"} else ""
    description = f'<p class="field-value">{escape(row.value)}</p>' if row.value else ""
    badge = f'<span class="attachment-kind">{escape(file.kind)}</span>' if file.kind and not image else ""
    return (f'<div class="attachment"{role_attr}>{image}<div class="attachment-head">{badge}'
            f'<h3>{escape(row.label)}</h3></div>{description}{render_file(file, labels)}</div>')


def render_table(title: str, columns: list[dict], rows: list[dict], *, column_key: str = "key",
                 symbol_assets: dict[str, str] | None = None) -> str:
    headers = "".join(f'<th scope="col">{escape(column["label"])}</th>' for column in columns)
    records = []
    for item in rows:
        values = item["values"]
        image = (symbol_assets or {}).get(item.get("image_slot_key", ""))
        cells = []
        for column in columns:
            key = column[column_key]
            value = values.get(key) or "—"
            body = (published_image(image, values.get("name") or values.get("symbol") or column["label"], "symbol-image")
                    if image and key == "symbol" else escape(value))
            cells.append(f'<td>{body}</td>')
        records.append(f'<tr>{"".join(cells)}</tr>')
    if not records:
        records.append(f'<tr><td colspan="{len(columns)}">—</td></tr>')
    return (f'<div class="table-scroll" tabindex="0" role="region" aria-label="{escape(title)}">'
            f'<table><thead><tr>{headers}</tr></thead><tbody>{"".join(records)}</tbody></table></div>')


def render_group(group: dict, labels: PageLabels, *, show_empty_fields: bool = False,
                 assets: dict[str, str]) -> str:
    columns, rows = group["columns"], group["rows"]
    raw_key = group.get("key", "")
    group_class = f"field-group group-{escape(raw_key)}" if raw_key else "field-group"
    heading = f'<h3>{escape(group["title"])}</h3>'
    if not columns or (not rows and len(columns) == 1):
        details = '<div class="empty-value">—</div>'
        if show_empty_fields and columns:
            details = render_rows([InfoRow(column["label"], "") for column in columns], labels)
        return f'<div class="{group_class}">{heading}{details}</div>'
    if len(columns) == 1:
        key = columns[0]["key"]
        items = "".join(f'<li>{escape(item["values"].get(key) or "—")}</li>' for item in rows)
        return f'<div class="{group_class}">{heading}<ul class="group-list">{items}</ul></div>'
    table = render_table(group["title"], columns, rows, symbol_assets=assets if raw_key == "symbols" else None)
    return f'<div class="{group_class}">{heading}{table}</div>'


def render_reports(attachments: list[InfoRow], links: list[dict], labels: PageLabels, other: str,
                   *, show_empty_fields: bool) -> str:
    categories: dict[tuple[str, str], tuple[str, list[str]]] = {}
    category_ids = {row.category_name.casefold(): row.category_id for row in attachments
                    if row.category_name and row.category_id}

    def add(category: str, category_id: str, card: str) -> None:
        name = category.strip().casefold()
        identifier = category_id or category_ids.get(name)
        key = ("id", identifier) if identifier else ("name", name)
        categories.setdefault(key, (category or other, []))[1].append(card)

    for row in attachments:
        add(row.category_name, row.category_id, render_attachment(row, labels))
    for group in links:
        for item in group["rows"]:
            values = item["values"]
            title = values.get("name") or "—"
            description = values.get("description", "")
            detail = f'<p class="field-value">{escape(description)}</p>' if description else ""
            if href := https_website(item.get("href")):
                file = PublishedFile(href, title, "HTTPS", values.get("version", ""), external=True)
                actions = render_file(file, labels)
            else:
                actions = render_rows([
                    InfoRow(column["label"], values.get("version", "") if column["key"] == "version" else "")
                    for column in group["columns"]
                    if column["key"] in {"url", "version"}
                ], labels)
            card = (f'<div class="attachment" data-role="external"><div class="attachment-head">'
                    f'<h3>{escape(title)}</h3></div>{detail}{actions}</div>')
            add(values.get("category", ""), "", card)
    grouped = ('<div class="report-groups">' + "".join(
        f'<details class="report-group"><summary>{escape(name)}</summary>'
        f'<div class="attachments">{"".join(cards)}</div></details>'
        for name, cards in categories.values()
    ) + '</div>') if categories else ""
    return grouped


def render_section(section: Section, labels: PageLabels, ui_labels: dict, *, show_empty_fields: bool = False,
                   field_order: list[str] | None = None, assets: dict[str, str]) -> str:
    number = f'<span class="section-number">{escape(section.number)}</span>' if section.number else ""
    rows = [row for row in section.rows if not row.file]
    attachments = [row for row in section.rows if row.file]
    fields = []
    if field_order:
        present = {row.key for row in rows}
        field_order = [key for key in field_order if key in present]
        ranks = {key: index for index, key in enumerate(field_order)}
        rows.sort(key=lambda row: ranks.get(row.key, len(ranks)))
    if section.anchor == "basic" and not field_order:
        by_key = {row.key: row for row in rows if row.key}
        for group_key, english, _, keys in BASIC_GROUPS:
            group = render_rows([by_key[key] for key in keys if key in by_key], labels)
            if group:
                title = escape(ui_labels["basic_groups"].get(group_key, english))
                fields.append(f'<div class="field-group {group_key}"><h3>{title}</h3>{group}</div>')
            rows = [row for row in rows if row.key not in keys]
    if section.anchor == "specifications":
        pictures = [row for row in attachments if row.role == "product_image"]
        specification_rows = rows if field_order else [row for row in rows if row.key in CAPACITY]
        facts = []
        for numeric, entries in groupby(specification_rows, lambda row: row.key in CAPACITY):
            if numeric:
                data = "".join(render_row(row, labels) for row in entries)
                facts.append(f'<dl class="metrics">{data}</dl>')
            else:
                facts.append(render_rows(list(entries), labels))
        if facts or pictures:
            details = f'<div class="specification-fields">{"".join(facts)}</div>' if facts else ""
            fields.append(f'<div class="specifications">{details}{render_attachments(pictures, labels)}</div>')
        rows = [] if field_order else [row for row in rows if row.key not in CAPACITY]
        attachments = [row for row in attachments if row.role != "product_image"]
    fields.append(render_rows(rows, labels))
    if section.anchor == "documents":
        fields.append(render_attachments([row for row in attachments if row.role == "declaration"], labels))
        attachments = [row for row in attachments if row.role != "declaration"]
        links = [group for group in section.groups if group.get("key") == "links"]
        fields.append(render_reports(attachments, links, labels, ui_labels["other_reports"],
                                     show_empty_fields=show_empty_fields))
    else:
        fields.extend(render_group(group, labels, show_empty_fields=show_empty_fields, assets=assets)
                      for group in section.groups if section.anchor != "safety" or group["rows"] or not rows)
        fields.append(render_attachments(attachments, labels))
    content = "".join(fields) or '<div class="empty-value">—</div>'
    return (f'<section class="panel" id="{escape(section.anchor)}"><h2>{number}<span>{escape(section.title)}</span></h2>'
            f'<div class="panel-body">{content}</div></section>')


def https_website(value: str | None) -> str | None:
    if not value:
        return None
    try:
        url = urlsplit(value)
    except ValueError:
        return None
    return value if url.scheme == "https" and url.hostname and not url.username and not url.password else None


def public_href(value: str | None) -> str | None:
    if not value:
        return None
    scheme, _, data = value.partition(":")
    if scheme == "mailto" and "@" in data and all(char.isalnum() or char in "@._+-" for char in data):
        return value
    if scheme == "tel" and any(char.isdecimal() for char in data) and all(char.isdecimal() or char in "+-()" for char in data):
        return value
    return https_website(value)


def display_month(value: str, locale: str) -> str:
    year, _, month = value.partition("-")
    if locale == "zh-CN" and len(year) == 4 and month.isdecimal():
        return f"{year}年{int(month)}月"
    return value


def language_control(locale: str, labels: PageLabels, draft: bool, qr_token: str, languages: set[str]) -> str:
    current = escape(LANGUAGE_NAMES.get(locale, locale))
    label_html = f'<span>{current}</span><span class="language-chevron" aria-hidden="true"></span>'
    if draft:
        return f'<span class="language"><span class="sr-only">{escape(labels.language)} </span>{label_html}</span>'
    options = []
    for code, english in ENGLISH_LANGUAGE_NAMES.items():
        name = LANGUAGE_NAMES[code]
        label = name if name == english else f"{name} · {english}"
        if code in languages:
            marker = ' aria-current="true"' if code == locale else ""
            query = f"?qr={qr_token}&lang={code}" if qr_token else f"?lang={code}"
            options.append(f'<li data-locale="{code}"><a href="{escape(query)}"{marker}>'
                           f'<span class="language-code">{code}</span><span class="language-name" lang="{code}">{escape(label)}</span></a></li>')
        else:
            options.append(f'<li data-locale="{code}" class="is-disabled" aria-disabled="true">'
                           f'<span class="language-code">{code}</span><span class="language-name" lang="{code}">{escape(label)}</span></li>')
    return f"""<button type="button" class="language" popovertarget="languages" aria-haspopup="dialog" aria-label="{escape(labels.language)} {current}">{label_html}</button>
<aside class="language-drawer" popover id="languages" aria-labelledby="language-heading">
<header><h2 id="language-heading">{escape(labels.choose_language)}</h2><button type="button" popovertarget="languages"
 popovertargetaction="hide" aria-label="{escape(labels.close)}">×</button></header>
<input id="language-filter" type="search" placeholder="{escape(labels.language_search)}" aria-label="{escape(labels.language_search)}">
<ul>{"".join(options)}</ul><p id="language-empty" hidden>{escape(labels.language_empty)}</p></aside>"""


def toc_links(sections: tuple[Section, ...], fragment_base: str = "") -> str:
    links = []
    for section in sections:
        number = f'<span class="toc-number" aria-hidden="true">{escape(section.number)}</span>' if section.number else ""
        links.append(f'<li>{number}<a href="{fragment_base}#{escape(section.anchor)}">{escape(section.title)}</a></li>')
    return "".join(links)


def ordered_markup(parts: dict[str, str], order: list[str]) -> str:
    positions = {key: index for index, key in enumerate(order)}
    return "".join(parts[key] for key in sorted(parts, key=lambda key: positions.get(key, len(positions))))


def render_summary_intro(title: str, regulation: str, battery_category: str, chemistry: str, product: str,
                         description: str, manufacturer: str, maker_label: str, order: list[str]) -> str:
    parts = {
        "regulation": f'<p class="category">{escape(regulation)}</p>' if regulation else "",
        "battery_category": f'<span class="category-chip">{escape(battery_category)}</span>' if battery_category else "",
        "chemistry": f'<span class="category-chip">{escape(chemistry)}</span>' if chemistry else "",
        "heading": f"<h1>{title}</h1>",
        "product_name": f'<p class="product-name">{escape(product)}</p>' if product else "",
        "subtitle": f'<p class="hero-description">{escape(description)}</p>' if description else "",
        "manufacturer_name": f'<p class="hero-manufacturer">{escape(maker_label)} · {escape(manufacturer)}</p>' if manufacturer else "",
    }
    if any(key in parts for key in order):
        return '<div class="hero-intro hero-intro-ordered">' + ordered_markup(parts, order) + "</div>"
    chips = " · ".join(part for part in (battery_category, chemistry) if part)
    chip = f'<span class="category-chip">{escape(chips)}</span>' if chips else ""
    badges = parts.pop("regulation") + chip
    del parts["battery_category"], parts["chemistry"]
    badges = f'<div class="hero-badges">{badges}</div>' if badges else ""
    return f'<div class="hero-intro">{badges}{"".join(parts.values())}</div>'


def render_hero_kpis(approved: dict, names: dict, basic_hidden: set[str]) -> str:
    page_content = approved.get("page_content")
    if not page_content or not page_content.get("summary_visible", True):
        return ""
    values = {item["key"]: item["value"].strip() for item in approved["basic_info"]}
    items = [
        f'<div class="hero-kpi" data-kpi="{key}"><dt>{escape(names.get(key) or BASIC_FIELDS[key])}</dt><dd>{escape(values.get(key) or "—")}</dd></div>'
        for key in HERO_KPI_KEYS
        if key not in basic_hidden
    ]
    return f'<dl class="hero-kpis">{"".join(items)}</dl>' if items else ""


def layout_colors(colors: dict) -> str:
    variables = []
    rules = []
    for key, (selector, prop) in PAGE_COLORS.items():
        color = colors.get(key)
        if not isinstance(color, str) or HEX_COLOR.fullmatch(color) is None:
            continue
        variable = "--page-" + key.replace("_", "-")
        variables.append(f"{variable}:{color};")
        rules.append(f"{selector}{{{prop}:var({variable})}}")
    return f'.brand-page{{{"".join(variables)}}}{"".join(rules)}' if variables else ""


def scan_layout_title_values(approved: dict, *, dynamic_titles: bool = True) -> dict[str, str]:
    layout = approved.get("layout") or {}
    titles = {key: layout[key] for key in ("h1", "title") if layout.get(key)}
    if not dynamic_titles or not titles:
        return titles
    identity = approved["identity"]
    page_content = approved.get("page_content") or {}
    hidden = set(page_content.get("basic_hidden", [])) | set((layout.get("hidden_fields") or {}).get("summary", []))
    product = next((item["value"] for item in approved["basic_info"] if item.get("key") == "product_name"), "")
    values = {
        **identity, "product_name": product,
        "manufacture_month": display_month(identity.get("manufacture_month") or "", approved["locale"]),
    }
    return {key: render_scan_title(value, values, hidden) for key, value in titles.items()}


def render_page(approved: dict, assets: dict[str, str], *, host: str | None = None, model_preview: bool = False,
                dynamic_titles: bool = True, automatic_languages: tuple[str, ...] = (),
                legacy_browser_title: bool = False) -> bytes:
    identity = approved["identity"]
    theme = approved["brand_theme"]
    locale = approved["locale"]
    ui_labels = publication_ui_labels(locale) | (approved.get("ui_labels") or {})
    labels = PageLabels(**{key: ui_labels[key] for key in PageLabels.__dataclass_fields__})
    draft = approved.get("draft_preview", False)
    sections = sections_for(approved, assets, labels)
    if approved.get("page_content"):
        documents_title = next((s.title for s in sections if s.anchor == "documents"), None)
        if documents_title:
            labels = replace(labels, view_documents=documents_title)
    brand = escape(identity["brand_name"])
    brand_code = approved.get("brand_code") or BRAND_HOSTS.get(host) or identity["brand_name"].lower()
    brand_code = brand_code if brand_code in BRAND_HOSTS.values() else "default"
    layout = approved.get("layout") or {}
    variant = layout.get("variant")
    layout_attr = f' data-page-layout="{variant}"' if variant in LAYOUT_VARIANTS else ""
    layout_style = (PAGE_LAYOUT_CSS if layout_attr else "") + layout_colors(layout.get("colors") or {})
    basic_map = {item["key"]: item["value"] for item in approved["basic_info"] if item.get("value")}
    product = basic_map.get("product_name", "")
    page_content = approved.get("page_content") or {}
    summary_fields = page_content.get("summary", {})
    basic_hidden = set(page_content.get("basic_hidden", []))
    summary_hidden = set((layout.get("hidden_fields") or {}).get("summary", []))
    summary_visible = page_content.get("summary_visible", True)
    summary_order = (layout.get("field_order") or {}).get("summary", [])
    if not summary_visible or "product_name" in basic_hidden | summary_hidden:
        product = ""
    elif "product_name" in summary_order and not product:
        product = "—"
    heading = summary_fields.get("heading", (product if not page_content else "") or labels.heading) or "—"
    summary_values = {**identity, "manufacture_month": display_month(identity.get("manufacture_month") or "", locale)}
    titles = scan_layout_title_values(approved, dynamic_titles=dynamic_titles)
    title = escape((titles.get("h1") or heading) if summary_visible and "heading" not in summary_hidden else labels.heading)
    if legacy_browser_title:
        old_title = ((titles.get("title") or summary_fields.get("page_title", heading) or "—")
                     if "page_title" not in summary_hidden else labels.heading)
        browser_title = f"{escape(old_title)} · {brand}"
    else:
        model = (identity.get("model") or "").strip()
        browser_title = "Battery Information"
        if model and model != "—" and "model" not in basic_hidden | summary_hidden:
            browser_title += f" · {escape(model)}"
    favicon = assets.get("logo") or assets.get("favicon")
    icon = f'<link rel="icon" href="{escape(favicon)}">\n' if favicon else ""
    if "logo" in assets:
        if width := theme.get("logo_width"):
            logo_width = max(40, min(240, int(width)))
            dimensions = f'width="{logo_width}" height="36" style="width:{logo_width}px"'
        else:
            dimensions = 'width="120" height="36"'
        mark = (
            f'<img src="{escape(assets["logo"])}" alt="{brand}" {dimensions}>'
            f'<span class="brand-wordmark">{brand}</span>'
        )
    else:
        mark = f'<span class="brand-emblem" aria-hidden="true"></span><span class="brand-wordmark">{brand}</span>'
    website = https_website(theme.get("official_website_url"))
    home = https_website(layout.get("home_url")) or website
    website_link = ""
    if home and layout.get("home_visible") is not False:
        destination = escape(home)
        link_target = ' target="_blank" rel="noopener"' if model_preview else ""
        website_link = f'<a class="website" href="{destination}"{link_target}>{escape(labels.brand_website)} <span aria-hidden="true">↗</span></a>'
    if logo_destination := https_website(theme.get("logo_href")) or website:
        link_target = ' target="_blank" rel="noopener"' if model_preview else ""
        mark = f'<a href="{escape(logo_destination)}"{link_target}>{mark}</a>'
    identity_rows = {
        key: f'<div><dt>{escape(label)}</dt><dd>{escape(summary_values.get(key) or "—")}</dd></div>'
        for label, key in zip(labels.identity, IDENTITY_KEYS, strict=True)
        if summary_visible and key not in basic_hidden | summary_hidden
    }
    field_order = layout.get("field_order") or {}
    summary = f'<dl class="identity">{ordered_markup(identity_rows, summary_order)}</dl>' if identity_rows else ""
    fragment_base = "about:srcdoc" if model_preview else ""
    documents = (
        f'<a class="document-jump" href="{fragment_base}#documents">{escape(labels.view_documents)}<span aria-hidden="true">↓</span></a>'
        if any(section.anchor == "documents" for section in sections) else ""
    )
    nav = toc_links(sections, fragment_base)
    contents = ""
    mobile_nav = ""
    if nav:
        rail_shortcut = f'<div class="contents-shortcut">{documents}</div>' if documents else ""
        contents_label = escape(labels.contents)
        contents = f'<nav class="contents" aria-label="{contents_label}"><p>{contents_label}</p><ul>{nav}</ul>{rail_shortcut}</nav>'
        menu = f'<nav aria-label="{contents_label}"><ul>{nav}</ul></nav>'
        toggle = f'{contents_label}<span aria-hidden="true">⌄</span>'
        if draft or model_preview:
            controls = f"""<div class="preview-menu">
<span id="preview-menu"></span><span id="menu-bar"></span>
<a class="menu-open" href="{fragment_base}#preview-menu">{toggle}</a>
<a class="menu-close" href="{fragment_base}#menu-bar">{escape(labels.close)}<span aria-hidden="true">×</span></a>
{menu}</div>"""
        else:
            controls = f'<details><summary>{toggle}</summary>{menu}</details>'
        mobile_nav = f'<div class="wrap mobile-nav">{controls}{documents}</div>'
    content = "".join(render_section(
        section, labels, ui_labels, show_empty_fields=model_preview, assets=assets,
        field_order=None if section.anchor == "documents" else field_order.get(section.anchor),
    ) for section in sections)
    regulation = (summary_fields["regulation"] or "—") if summary_visible and "regulation" in summary_fields else (
        labels.heading if product and not page_content else ""
    )
    description = (summary_fields["subtitle"] or "—") if summary_visible and "subtitle" in summary_fields else ""
    battery_category = (
        basic_map.get("battery_category", "").strip() or ("—" if "battery_category" in summary_order else "")
        if page_content and summary_visible and "battery_category" not in basic_hidden | summary_hidden else ""
    )
    chemistry = (
        basic_map.get("chemistry", "").strip() or ("—" if "chemistry" in summary_order else "")
        if page_content and summary_visible and "chemistry" not in basic_hidden | summary_hidden else ""
    )
    manufacturer = ""
    if summary_visible and "manufacturer_name" not in summary_hidden:
        manufacturer = next((row.value or ("—" if "manufacturer_name" in summary_order else "")
                             for section in sections if section.anchor == "manufacturer"
                             for row in section.rows if row.key == "name"), "")
    introduction = render_summary_intro(
        title, regulation, battery_category, chemistry, product if page_content else "",
        description, manufacturer, ui_labels["manufacturer"], summary_order,
    )
    hero_image = ""
    if summary_visible and brand_code in HERO_VISUAL_BRANDS:
        image = next((row for section in sections for row in section.rows if row.role == "product_image" and row.file), None)
        if image:
            hero_image = (f'<div class="hero-media"><img class="hero-image" src="{escape(image.file.url)}" '
                          f'alt="{escape(image.label)}" fetchpriority="high"></div>')
        elif draft and not model_preview:
            hero_image = f'<div class="hero-media"><div class="hero-image hero-image-empty">{escape(labels.image)}</div></div>'
    hero_kpis = render_hero_kpis(approved, ui_labels["field_labels"], basic_hidden) if brand_code in HERO_VISUAL_BRANDS else ""
    hero_aside = f'<div class="hero-aside">{hero_image}{hero_kpis}</div>' if (hero_image or hero_kpis) else ""
    accent = theme.get("primary_color")
    accent_style = ""
    if accent and len(accent) == 7 and accent.startswith("#") and all(ch in "0123456789abcdefABCDEF" for ch in accent[1:]):
        accent_style = f'.brand-page{{--brand-accent:{accent}}}'
    static_language = draft or model_preview
    languages = {locale, *(approved.get("required_languages") or ())}
    control = language_control(locale, labels, static_language, approved.get("qr_token") or "", languages)
    automatic_languages = automatic_languages if not static_language and len(languages) > 1 else ()
    automatic_csp = f" 'sha256-{AUTO_LANGUAGE_CSP}'" if automatic_languages else ""
    language_data = f' data-available-languages="{escape(" ".join(automatic_languages))}"' if automatic_languages else ""
    control_policy = "" if static_language else f'<meta http-equiv="Content-Security-Policy" content="script-src \'sha256-{LANGUAGE_CSP}\'{automatic_csp}; object-src \'none\'">'
    language_script = "" if static_language else f"<script>{LANGUAGE_SCRIPT}</script>"
    if automatic_languages:
        language_script += f"<script>{AUTO_LANGUAGE_SCRIPT}</script>"
    language_notice = "" if static_language else (
        f'<p class="wrap language-fallback" id="language-fallback" role="status" hidden>'
        f'<strong></strong> {escape(labels.language_fallback)} {escape(LANGUAGE_NAMES.get(locale, locale))}.</p>'
    )
    return f"""<!doctype html>
<html lang="{escape(locale)}"{language_data}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
{control_policy}
{icon}<title>{browser_title}</title>
<style>{PAGE_CSS}{accent_style}{layout_style}</style>
</head>
<body id="top" class="brand-page" data-brand="{brand_code}"{layout_attr}>
<a class="skip" href="{fragment_base}#content">{escape(labels.skip)}</a>
<header class="page-header"><div class="wrap header-content"><div class="brand">{mark}</div>
<div class="header-tools">{website_link}{control}</div>
</div>{mobile_nav}</header>
{language_notice}
<main id="content">
<div class="hero-shell"><div class="wrap hero"><div class="hero-main">{introduction}{summary}</div>{hero_aside}</div></div>
<div class="wrap reading-layout">
{contents}
<div class="sections">{content}</div>
</div></main>
<footer class="page-footer"><div class="wrap footer-inner"><div>{website_link}<a href="{fragment_base}#top">{escape(labels.top)} <span aria-hidden="true">↑</span></a></div></div></footer>
{language_script}
</body></html>
""".encode()
