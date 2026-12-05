from dataclasses import dataclass
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from app.modules.catalog.entry_content import BASIC_FIELDS
from app.modules.catalog.product_content import file_section, project_content


PAGE_CSS = Path(__file__).with_name("publication_page.css").read_text(encoding="utf-8")
LANGUAGE_NAMES = {
    "bg": "Български", "cs": "Čeština", "da": "Dansk", "de": "Deutsch", "el": "Ελληνικά",
    "en": "English", "es": "Español", "et": "Eesti", "fi": "Suomi", "fr": "Français", "ga": "Gaeilge",
    "hr": "Hrvatski", "hu": "Magyar", "it": "Italiano", "lt": "Lietuvių", "lv": "Latviešu", "mt": "Malti",
    "nl": "Nederlands", "pl": "Polski", "pt": "Português", "ro": "Română", "sk": "Slovenčina",
    "sl": "Slovenščina", "sv": "Svenska", "zh-CN": "简体中文",
}
FIELD_NAMES_ZH = {
    "product_name": "电池名称", "battery_category": "电池类别", "chemistry": "化学体系",
    "rated_voltage": "额定电压", "rated_capacity": "额定容量", "nominal_energy": "标称能量",
    "approximate_weight": "近似重量", "manufacture_location": "制造地点", "country_of_origin": "原产国",
}
FILE_TYPES = {"application/pdf": "PDF", "image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WebP", "image/gif": "GIF"}
IDENTITY_KEYS = ("model", "color", "batch_code", "manufacture_month")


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


COPY = {
    "en": PageLabels(
        "Battery information", "Basic information", "Documents", "View documents", "On this page", "Brand website",
        "Current language", "View", "Download", "Back to top", "Skip to content",
        ("Model", "Colour", "Batch number", "Manufactured"),
    ),
    "zh-CN": PageLabels(
        "电池资料", "基本信息", "附件", "查看附件", "本页目录", "品牌官网",
        "当前语言", "查看", "下载", "返回顶部", "跳至正文", ("型号", "颜色", "实际批号", "制造年月"),
    ),
}


@dataclass(frozen=True)
class PublishedFile:
    url: str
    name: str
    kind: str
    version: str = ""

    @property
    def download_name(self) -> str:
        suffix = self.url.rsplit(".", 1)[-1]
        basename = self.name.translate(str.maketrans({"/": "_", "\\": "_"})).strip(" .") or "document"
        return basename if basename.lower().endswith(f".{suffix}") else f"{basename}.{suffix}"


@dataclass(frozen=True)
class InfoRow:
    label: str
    value: str
    file: PublishedFile | None = None
    href: str | None = None
    image: bool = False


@dataclass(frozen=True)
class Section:
    anchor: str
    title: str
    rows: tuple[InfoRow, ...]
    number: str = ""


def sections_for(approved: dict, assets: dict[str, str], labels: PageLabels) -> tuple[Section, ...]:
    if (content := approved.get("page_content")) is not None:
        return tuple(section for section in (
            Section(
                "documents" if item["key"] == "reports" else item["key"], item["title"],
                tuple(InfoRow(row["label"], row["value"], href=row.get("href")) for row in item["rows"])
                + tuple(attachment_row(file, assets) for file in approved["attachments"]
                        if file_section(file) == item["key"] and file["slot_key"] in assets),
                item["number"],
            ) for item in content["sections"] if item["title"]
        ) if section.rows)
    names = FIELD_NAMES_ZH if approved["locale"] == "zh-CN" else BASIC_FIELDS
    facts = tuple(InfoRow(names[item["key"]], item["value"]) for item in approved["basic_info"])
    files = tuple(
        InfoRow(
            item["display_name"], item["description"],
            PublishedFile(
                assets[item["slot_key"]], item["display_name"], FILE_TYPES[item["media_type"]], item.get("version_label") or "",
            ),
        )
        for item in approved["attachments"]
    )
    return tuple(section for section in (
        Section("basic", labels.basic, facts, "01"), Section("documents", labels.documents, files),
    ) if section.rows)


def attachment_row(item: dict, assets: dict[str, str]) -> InfoRow:
    return InfoRow(
        item["display_name"], item["description"],
        PublishedFile(assets[item["slot_key"]], item["display_name"], FILE_TYPES[item["media_type"]],
                      item.get("version_label") or ""),
        image=item.get("role") in {"product_image", "symbol"},
    )


def project_for_page(document: dict, basic: list[dict], identity: dict, locale: str) -> dict | None:
    names = FIELD_NAMES_ZH if locale == "zh-CN" else BASIC_FIELDS
    return project_content(document, basic, identity, locale, names)


def render_file(item: PublishedFile, labels: PageLabels) -> str:
    url = escape(item.url)
    meta = " · ".join(part for part in (item.kind, item.version) if part)
    return f"""<div class="file-row"><span class="file-type">{escape(meta)}</span><span class="file-actions">
<a class="file-view" href="{url}" aria-label="{escape(f'{labels.view} {item.name}')}" target="_blank" rel="noopener">{labels.view}</a>
<a href="{url}" aria-label="{escape(f'{labels.download} {item.name}')}" download="{escape(item.download_name)}">{labels.download}</a>
</span></div>"""


def render_section(section: Section, labels: PageLabels) -> str:
    number = f'<span class="section-number">{section.number}</span>' if section.number else ""
    rows = []
    for row in section.rows:
        value = f'<div class="field-value">{escape(row.value)}</div>' if row.value else ""
        if row.href:
            value += f'<a class="file-view" href="{escape(row.href)}" target="_blank" rel="noopener">{labels.view}</a>'
        file = render_file(row.file, labels) if row.file else ""
        if row.file and row.image:
            file = (f'<img class="published-image" src="{escape(row.file.url)}" '
                    f'alt="{escape(row.label)}" loading="lazy">{file}')
        rows.append(f'<div class="field-row"><dt>{escape(row.label)}</dt><dd>{value}{file}</dd></div>')
    return f'<section class="panel" id="{section.anchor}"><h2>{number}{escape(section.title)}</h2><dl>{"".join(rows)}</dl></section>'


def https_website(value: str | None) -> str | None:
    if not value:
        return None
    try:
        url = urlsplit(value)
    except ValueError:
        return None
    return value if url.scheme == "https" and url.hostname and not url.username and not url.password else None


def display_month(value: str, locale: str) -> str:
    if locale == "zh-CN" and "-" in value:
        year, month = value.split("-")
        return f"{year}年{int(month)}月"
    return value


def brand_colour(value: str | None) -> str:
    if value and len(value) == 7 and value.startswith("#") and all(ch in "0123456789abcdefABCDEF" for ch in value[1:]):
        return value
    return "#2563EB"


def render_page(approved: dict, assets: dict[str, str]) -> bytes:
    identity = approved["identity"]
    theme = approved["brand_theme"]
    locale = approved["locale"]
    labels = COPY.get(locale, COPY["en"])
    sections = sections_for(approved, assets, labels)
    brand = escape(identity["brand_name"])
    product = next((item["value"] for item in approved["basic_info"] if item["key"] == "product_name"), "")
    page_content = approved.get("page_content") or {}
    summary_fields = page_content.get("summary", {})
    if not page_content.get("summary_visible", True) or "product_name" in page_content.get("basic_hidden", []):
        product = ""
    title = escape(summary_fields.get("heading") or product or labels.heading)
    browser_title = escape(summary_fields["page_title"]) if summary_fields.get("page_title") else title
    mark = f'<img src="{escape(assets["logo"])}" alt="{brand}" width="120" height="36">' if "logo" in assets else brand
    website = https_website(theme.get("official_website_url"))
    website_link = ""
    if website:
        destination = escape(website)
        mark = f'<a href="{destination}">{mark}</a>'
        website_link = f'<a class="website" href="{destination}">{labels.brand_website} <span aria-hidden="true">↗</span></a>'
    summary_values = {**identity, "manufacture_month": display_month(identity["manufacture_month"], locale)}
    summary = "".join(
        f'<div><dt>{label}</dt><dd>{escape(summary_values[key])}</dd></div>'
        for label, key in zip(labels.identity, IDENTITY_KEYS, strict=True)
    )
    documents_button = (
        f'<a class="primary" href="#documents">{labels.view_documents} <span aria-hidden="true">↓</span></a>'
        if any(section.anchor == "documents" for section in sections) else ""
    )
    nav = "".join(
        f'<li><a href="#{section.anchor}">{escape(section.title)}</a></li>' for section in sections
    )
    content = "".join(render_section(section, labels) for section in sections)
    language = escape(LANGUAGE_NAMES.get(locale, locale))
    regulation = summary_fields.get("regulation") or (labels.heading if product else "")
    kicker = f'<p class="category">{escape(regulation)}</p>' if regulation else ""
    subtitle = f'<p class="hero-description">{escape(summary_fields["subtitle"])}</p>' if summary_fields.get("subtitle") else ""
    return f"""<!doctype html>
<html lang="{escape(locale)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{browser_title} · {brand}</title>
<style>:root{{--brand-accent:{brand_colour(theme.get("primary_color"))}}}{PAGE_CSS}</style>
</head>
<body id="top">
<a class="skip" href="#content">{labels.skip}</a>
<header class="page-header"><div class="wrap header-content"><div class="brand">{mark}</div>
<div class="header-tools">{website_link}<span class="language"><span class="sr-only">{labels.language} </span>{language}</span></div>
</div></header>
<main class="wrap" id="content">
<div class="hero"><div>{kicker}<h1>{title}</h1>{subtitle}{documents_button}</div><dl class="identity">{summary}</dl></div>
<div class="reading-layout">
<nav class="contents" aria-label="{labels.contents}"><p>{labels.contents}</p><ul>{nav}</ul></nav>
<div class="sections">{content}</div>
</div></main>
<footer class="wrap page-footer"><a href="#top">{labels.top} <span aria-hidden="true">↑</span></a></footer>
</body></html>
""".encode()
