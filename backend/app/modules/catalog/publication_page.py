from base64 import b64encode
from dataclasses import dataclass, replace
from hashlib import sha256
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from app.modules.catalog.entry_content import BASIC_FIELDS
from app.modules.catalog.product_content import CAPACITY, file_section, project_content


PAGE_CSS = Path(__file__).with_name("publication_page.css").read_text(encoding="utf-8")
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
const filter = document.querySelector('#language-filter');
const empty = document.querySelector('#language-empty');
filter.addEventListener('input', () => {
  const query = filter.value.trim().toLowerCase();
  choices.forEach(choice => { choice.hidden = !choice.textContent.toLowerCase().includes(query); });
  empty.hidden = choices.some(choice => !choice.hidden);
});
const fallback = new URLSearchParams(location.search).get('fallback');
const unavailable = choices.find(choice => choice.dataset.locale === fallback);
const notice = document.querySelector('#language-fallback');
if (unavailable && fallback !== document.documentElement.lang) {
  notice.querySelector('strong').textContent = unavailable.querySelector('.language-name').textContent;
  notice.hidden = false;
}"""
LANGUAGE_CSP = b64encode(sha256(LANGUAGE_SCRIPT.encode()).digest()).decode()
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
     ("product_name", "battery_category", "chemistry", "model", "factory_model", "brand_name", "color", "batch_code")),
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


@dataclass(frozen=True)
class Section:
    anchor: str
    title: str
    rows: tuple[InfoRow, ...]
    number: str = ""
    groups: tuple[dict, ...] = ()


def sections_for(approved: dict, assets: dict[str, str], labels: PageLabels) -> tuple[Section, ...]:
    if (content := approved.get("page_content")) is not None:
        draft = approved.get("draft_preview", False)
        return tuple(section for section in (
            Section(
                "documents" if item["key"] == "reports" else item["key"], item["title"],
                tuple(InfoRow(row["label"], row["value"], href=row.get("href"), key=row.get("key", ""))
                      for row in item["rows"] if not (row.get("group") and item.get("groups")))
                + tuple(attachment_row(file, assets) for file in approved["attachments"]
                        if file.get("role") not in {"logo", "favicon"}
                        and file_section(file) == item["key"] and file["slot_key"] in assets),
                item["number"], tuple(item.get("groups", ())),
            ) for item in content["sections"] if item["title"]
        ) if draft or section.rows or section.groups)
    names = FIELD_NAMES_ZH if approved["locale"] == "zh-CN" else BASIC_FIELDS
    facts = tuple(InfoRow(names[item["key"]], item["value"], key=item["key"]) for item in approved["basic_info"])
    files = tuple(
        attachment_row(item, assets) if item.get("external_url") else InfoRow(
            item["display_name"], item["description"],
            PublishedFile(
                assets[item["slot_key"]], item["display_name"], FILE_TYPES[item["media_type"]], item.get("version_label") or "",
            ),
        )
        for item in approved["attachments"] if item.get("role") not in {"logo", "favicon"}
    )
    return tuple(section for section in (
        Section("basic", labels.basic, facts, "01"), Section("documents", labels.documents, files),
    ) if section.rows)


def attachment_row(item: dict, assets: dict[str, str]) -> InfoRow:
    return InfoRow(
        item["display_name"], item["description"],
        PublishedFile(assets[item["slot_key"]], item["display_name"], FILE_TYPES.get(item.get("media_type"), ""),
                      item.get("version_label") or "", external=bool(item.get("external_url"))),
        role=item.get("role", ""),
    )


def project_for_page(document: dict, basic: list[dict], identity: dict, locale: str, *, draft_preview: bool = False) -> dict | None:
    names = FIELD_NAMES_ZH if locale == "zh-CN" else BASIC_FIELDS
    return project_content(document, basic, identity, locale, names, draft_preview=draft_preview)


def render_file(item: PublishedFile, labels: PageLabels) -> str:
    url = escape(item.url)
    meta = " · ".join(part for part in (item.kind, item.version) if part)
    if item.external:
        return f"""<div class="file-row"><span class="file-actions">
<a class="file-view" href="{url}" aria-label="{escape(f'{labels.view} {item.name}')}" target="_blank" rel="noopener noreferrer">{labels.view}</a>
</span></div>"""
    return f"""<div class="file-row"><span class="file-type">{escape(meta)}</span><span class="file-actions">
<a class="file-view" href="{url}" aria-label="{escape(f'{labels.view} {item.name}')}" target="_blank" rel="noopener">{labels.view}</a>
<a class="file-download" href="{url}" aria-label="{escape(f'{labels.download} {item.name}')}" download="{escape(item.download_name)}">{labels.download}</a>
</span></div>"""


def render_rows(rows: list[InfoRow], labels: PageLabels) -> str:
    return '<dl class="fields">' + "".join(render_row(row, labels) for row in rows) + "</dl>" if rows else ""


def render_row(row: InfoRow, labels: PageLabels) -> str:
    value = escape(row.value)
    if href := public_href(row.href):
        value = f'<a href="{escape(href)}" target="_blank" rel="noopener">{value or labels.view}</a>'
    return f'<div class="field-row"><dt>{escape(row.label)}</dt><dd class="field-value">{value or "—"}</dd></div>'


def render_attachments(rows: list[InfoRow], labels: PageLabels) -> str:
    cards = []
    for row in rows:
        file = row.file
        if file is None:
            continue
        image = ""
        role_attr = f' data-role="{escape(row.role)}"' if row.role else ""
        if row.role in {"product_image", "symbol"}:
            image = (f'<img class="published-image" src="{escape(file.url)}" '
                     f'alt="{escape(row.label)}" loading="lazy">')
        description = f'<p class="field-value">{escape(row.value)}</p>' if row.value else ""
        badge = f'<span class="attachment-kind">{escape(file.kind)}</span>' if file.kind and not image else ""
        cards.append(
            f'<div class="attachment"{role_attr}>{image}<div class="attachment-head">{badge}'
            f'<h3>{escape(row.label)}</h3></div>{description}{render_file(file, labels)}</div>'
        )
    return f'<div class="attachments">{"".join(cards)}</div>' if cards else ""


def render_group(group: dict, labels: PageLabels, *, show_empty_fields: bool = False) -> str:
    columns, rows = group["columns"], group["rows"]
    raw_key = group.get("key", "")
    group_class = f"field-group group-{escape(raw_key)}" if raw_key else "field-group"
    heading = f'<h3>{escape(group["title"])}</h3>'
    if not columns or (not rows and (len(columns) == 1 or raw_key == "links")):
        details = '<div class="empty-value">—</div>'
        if show_empty_fields and columns:
            details = render_rows([InfoRow(column["label"], "") for column in columns], labels)
        return f'<div class="{group_class}">{heading}{details}</div>'
    if raw_key == "links":
        cards = []
        for item in rows:
            values = item["values"]
            category = values.get("category", "").strip()
            badge = f'<span class="attachment-kind">{escape(category or "HTTPS")}</span>'
            detail = "".join(render_row(InfoRow(column["label"], values.get(column["key"], "")), labels)
                             for column in columns if column["key"] not in {"name", "url"})
            safe_href = https_website(item.get("href"))
            link = (
                f'<div class="file-row"><span class="file-type">HTTPS</span><span class="file-actions">'
                f'<a class="file-view" href="{escape(safe_href)}" target="_blank" rel="noopener">{labels.view} ↗</a>'
                f'</span></div>'
                if safe_href else render_rows(
                    [InfoRow(column["label"], "") for column in columns if column["key"] == "url"], labels,
                )
            )
            cards.append(
                f'<div class="attachment" data-role="external"><div class="attachment-head">{badge}'
                f'<h4>{escape(values.get("name") or "—")}</h4></div><dl class="fields">{detail}</dl>{link}</div>'
            )
        return f'<div class="{group_class}">{heading}<div class="attachments">{"".join(cards)}</div></div>'
    if len(columns) == 1:
        key = columns[0]["key"]
        items = "".join(f'<li>{escape(item["values"].get(key) or "—")}</li>' for item in rows)
        return f'<div class="{group_class}">{heading}<ul class="group-list">{items}</ul></div>'
    headers = "".join(f'<th scope="col">{escape(column["label"])}</th>' for column in columns)
    records = []
    for item in rows:
        cells = "".join(f'<td>{escape(item["values"].get(column["key"]) or "—")}</td>' for column in columns)
        records.append(f'<tr>{cells}</tr>')
    if not records:
        records.append(f'<tr><td colspan="{len(columns)}">—</td></tr>')
    return (f'<div class="{group_class}">{heading}<div class="table-scroll" tabindex="0" role="region" '
            f'aria-label="{escape(group["title"])}"><table><thead><tr>{headers}</tr></thead>'
            f'<tbody>{"".join(records)}</tbody></table></div></div>')


def render_section(section: Section, labels: PageLabels, locale: str, *, show_empty_fields: bool = False) -> str:
    number = f'<span class="section-number">{escape(section.number)}</span>' if section.number else ""
    rows = [row for row in section.rows if not row.file]
    attachments = [row for row in section.rows if row.file]
    fields = []
    if section.anchor == "basic":
        by_key = {row.key: row for row in rows if row.key}
        for group_key, english, chinese, keys in BASIC_GROUPS:
            group = render_rows([by_key[key] for key in keys if key in by_key], labels)
            if group:
                title = chinese if locale == "zh-CN" else english
                fields.append(f'<div class="field-group {group_key}"><h3>{title}</h3>{group}</div>')
            rows = [row for row in rows if row.key not in keys]
    if section.anchor == "specifications":
        metrics = [row for row in rows if row.key in CAPACITY]
        data = "".join(render_row(row, labels) for row in metrics)
        pictures = [row for row in attachments if row.role == "product_image"]
        if data or pictures:
            facts = f'<dl class="metrics">{data}</dl>' if data else ""
            fields.append(f'<div class="specifications">{facts}{render_attachments(pictures, labels)}</div>')
        rows = [row for row in rows if row.key not in CAPACITY]
        attachments = [row for row in attachments if row.role != "product_image"]
    fields.append(render_rows(rows, labels))
    fields.extend(render_group(group, labels, show_empty_fields=show_empty_fields) for group in section.groups)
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


def language_control(locale: str, labels: PageLabels, draft: bool, qr_token: str = "") -> str:
    current = escape(LANGUAGE_NAMES.get(locale, locale))
    if draft:
        return f'<span class="language"><span class="sr-only">{labels.language} </span>{current}</span>'
    options = []
    for code, english in ENGLISH_LANGUAGE_NAMES.items():
        name = LANGUAGE_NAMES[code]
        label = name if name == english else f"{name} · {english}"
        marker = ' aria-current="true"' if code == locale else ""
        query = f"?qr={qr_token}&lang={code}" if qr_token else f"?lang={code}"
        options.append(f'<li data-locale="{code}"><a href="{escape(query)}"{marker}>'
                       f'<span class="language-code">{code}</span><span class="language-name" lang="{code}">{escape(label)}</span></a></li>')
    return f"""<button type="button" class="language" popovertarget="languages" aria-label="{labels.language} {current}">{current}</button>
<aside class="language-drawer" popover id="languages" aria-labelledby="language-heading">
<header><h2 id="language-heading">{labels.choose_language}</h2><button type="button" popovertarget="languages"
 popovertargetaction="hide" aria-label="{labels.close}">×</button></header>
<input id="language-filter" type="search" placeholder="{labels.language_search}" aria-label="{labels.language_search}">
<ul>{"".join(options)}</ul><p id="language-empty" hidden>{labels.language_empty}</p></aside>"""


def toc_links(sections: tuple[Section, ...], fragment_base: str = "") -> str:
    links = []
    for section in sections:
        number = f'<span class="toc-number" aria-hidden="true">{escape(section.number)}</span>' if section.number else ""
        links.append(f'<li>{number}<a href="{fragment_base}#{escape(section.anchor)}">{escape(section.title)}</a></li>')
    return "".join(links)


def render_hero_kpis(approved: dict, locale: str, basic_hidden: set[str]) -> str:
    page_content = approved.get("page_content")
    if not page_content or not page_content.get("summary_visible", True):
        return ""
    names = FIELD_NAMES_ZH if locale == "zh-CN" else BASIC_FIELDS
    values = {item["key"]: item["value"].strip() for item in approved["basic_info"]}
    items = [
        f'<div class="hero-kpi" data-kpi="{key}"><dt>{escape(names[key])}</dt><dd>{escape(values.get(key) or "—")}</dd></div>'
        for key in HERO_KPI_KEYS
        if key not in basic_hidden
    ]
    return f'<dl class="hero-kpis">{"".join(items)}</dl>' if items else ""


def render_page(approved: dict, assets: dict[str, str], *, host: str | None = None, model_preview: bool = False) -> bytes:
    identity = approved["identity"]
    theme = approved["brand_theme"]
    locale = approved["locale"]
    labels = COPY.get(locale, COPY["en"])
    if actions := FILE_ACTION_LABELS.get(locale):
        labels = replace(labels, view=actions[0], download=actions[1])
    draft = approved.get("draft_preview", False)
    sections = sections_for(approved, assets, labels)
    brand = escape(identity["brand_name"])
    brand_code = approved.get("brand_code") or BRAND_HOSTS.get(host) or identity["brand_name"].lower()
    brand_code = brand_code if brand_code in BRAND_HOSTS.values() else "default"
    basic_map = {item["key"]: item["value"] for item in approved["basic_info"] if item.get("value")}
    product = basic_map.get("product_name", "")
    page_content = approved.get("page_content") or {}
    summary_fields = page_content.get("summary", {})
    basic_hidden = set(page_content.get("basic_hidden", []))
    summary_visible = page_content.get("summary_visible", True)
    if not summary_visible or "product_name" in basic_hidden:
        product = ""
    title = escape(summary_fields.get("heading", (product if not page_content else "") or labels.heading) or "—")
    browser_title = escape(summary_fields.get("page_title") or "—") if "page_title" in summary_fields else title
    icon = f'<link rel="icon" href="{escape(assets["favicon"])}">\n' if "favicon" in assets else ""
    if "logo" in assets:
        if width := theme.get("logo_width"):
            logo_width = max(40, min(240, int(width)))
            dimensions = f'width="{logo_width}" height="36" style="width:{logo_width}px"'
        else:
            dimensions = 'width="120" height="36"'
        mark = f'<img src="{escape(assets["logo"])}" alt="{brand}" {dimensions}>'
    else:
        mark = f'<span class="brand-emblem" aria-hidden="true"></span><span class="brand-wordmark">{brand}</span>'
    website = https_website(theme.get("official_website_url"))
    website_link = ""
    if website:
        destination = escape(website)
        link_target = ' target="_blank" rel="noopener"' if model_preview else ""
        website_link = f'<a class="website" href="{destination}"{link_target}>{labels.brand_website} <span aria-hidden="true">↗</span></a>'
    if logo_destination := https_website(theme.get("logo_href")) or website:
        link_target = ' target="_blank" rel="noopener"' if model_preview else ""
        mark = f'<a href="{escape(logo_destination)}"{link_target}>{mark}</a>'
    summary_values = {**identity, "manufacture_month": display_month(identity.get("manufacture_month") or "", locale)}
    identity_rows = "".join(
        f'<div><dt>{label}</dt><dd>{escape(summary_values.get(key) or "—")}</dd></div>'
        for label, key in zip(labels.identity, IDENTITY_KEYS, strict=True)
        if key not in basic_hidden
    )
    summary = f'<dl class="identity">{identity_rows}</dl>' if identity_rows else ""
    fragment_base = "about:srcdoc" if model_preview else ""
    documents = (
        f'<a class="document-jump" href="{fragment_base}#documents">{labels.view_documents}<span aria-hidden="true">↓</span></a>'
        if any(section.anchor == "documents" for section in sections) else ""
    )
    nav = toc_links(sections, fragment_base)
    contents = ""
    if nav:
        rail_shortcut = f'<div class="contents-shortcut">{documents}</div>' if documents else ""
        contents = f"""<nav class="contents" aria-label="{labels.contents}"><p>{labels.contents}</p><ul>{nav}</ul>{rail_shortcut}</nav>
<div class="mobile-nav"><details><summary>{labels.contents}<span aria-hidden="true">⌄</span></summary>
<nav aria-label="{labels.contents}"><ul>{nav}</ul></nav></details>{documents}</div>"""
    content = "".join(render_section(section, labels, locale, show_empty_fields=model_preview) for section in sections)
    regulation = (summary_fields["regulation"] or "—") if "regulation" in summary_fields else (
        labels.heading if product and not page_content else ""
    )
    description = (summary_fields["subtitle"] or "—") if "subtitle" in summary_fields else ""
    battery_category = (
        basic_map.get("battery_category", "").strip()
        if summary_visible and "battery_category" not in basic_hidden else ""
    )
    chemistry = (
        basic_map.get("chemistry", "").strip()
        if summary_visible and "chemistry" not in basic_hidden else ""
    )
    chip_parts = [part for part in (battery_category, chemistry) if part]
    category_chip = f'<span class="category-chip">{escape(" · ".join(chip_parts))}</span>' if chip_parts and page_content else ""
    kicker = f'<p class="category">{escape(regulation)}</p>' if regulation else ""
    badges = f'<div class="hero-badges">{kicker}{category_chip}</div>' if (kicker or category_chip) else ""
    product_name = f'<p class="product-name">{escape(product)}</p>' if product and page_content else ""
    subtitle = f'<p class="hero-description">{escape(description)}</p>' if description else ""
    manufacturer = next((row.value for section in sections if section.anchor == "manufacturer"
                         for row in section.rows if row.key == "name" and row.value), "")
    maker_label = "制造商" if locale == "zh-CN" else "Manufacturer"
    maker = f'<p class="hero-manufacturer">{maker_label} · {escape(manufacturer)}</p>' if manufacturer else ""
    hero_image = ""
    if brand_code in HERO_VISUAL_BRANDS:
        image = next((row for section in sections for row in section.rows if row.role == "product_image" and row.file), None)
        if image:
            hero_image = (f'<div class="hero-media"><img class="hero-image" src="{escape(image.file.url)}" '
                          f'alt="{escape(image.label)}" fetchpriority="high"></div>')
        elif draft and not model_preview:
            hero_image = f'<div class="hero-media"><div class="hero-image hero-image-empty">{labels.image}</div></div>'
    hero_kpis = render_hero_kpis(approved, locale, basic_hidden) if brand_code in HERO_VISUAL_BRANDS else ""
    hero_aside = f'<div class="hero-aside">{hero_image}{hero_kpis}</div>' if (hero_image or hero_kpis) else ""
    accent = theme.get("primary_color")
    accent_style = ""
    if accent and len(accent) == 7 and accent.startswith("#") and all(ch in "0123456789abcdefABCDEF" for ch in accent[1:]):
        accent_style = f'.brand-page{{--brand-accent:{accent}}}'
    static_language = draft or model_preview
    control_policy = "" if static_language else f'<meta http-equiv="Content-Security-Policy" content="script-src \'sha256-{LANGUAGE_CSP}\'; object-src \'none\'">'
    language_script = "" if static_language else f"<script>{LANGUAGE_SCRIPT}</script>"
    language_notice = "" if static_language else (
        f'<p class="wrap language-fallback" id="language-fallback" role="status" hidden>'
        f'<strong></strong> {labels.language_fallback} {escape(LANGUAGE_NAMES.get(locale, locale))}.</p>'
    )
    return f"""<!doctype html>
<html lang="{escape(locale)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
{control_policy}
{icon}<title>{browser_title} · {brand}</title>
<style>{PAGE_CSS}{accent_style}</style>
</head>
<body id="top" class="brand-page" data-brand="{brand_code}">
<a class="skip" href="{fragment_base}#content">{labels.skip}</a>
<header class="page-header"><div class="wrap header-content"><div class="brand">{mark}</div>
<div class="header-tools">{website_link}{language_control(locale, labels, static_language, approved.get("qr_token") or "")}</div>
</div></header>
{language_notice}
<main id="content">
<div class="hero-shell"><div class="wrap hero"><div class="hero-main"><div class="hero-intro">{badges}<h1>{title}</h1>{product_name}{subtitle}{maker}</div>{summary}</div>{hero_aside}</div></div>
<div class="wrap reading-layout">
{contents}
<div class="sections">{content}</div>
</div></main>
<footer class="page-footer"><div class="wrap footer-inner"><span>{brand}</span><div>{website_link}<a href="{fragment_base}#top">{labels.top} <span aria-hidden="true">↑</span></a></div></div></footer>
{language_script}
</body></html>
""".encode()
