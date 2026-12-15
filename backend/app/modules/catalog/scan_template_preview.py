from dataclasses import dataclass
from functools import cached_property

from app.config import PUBLICATION_LOCALES
from app.modules.catalog.publication_page import localized_approved
from app.modules.catalog.scan_translation import localized_projection, source_units, system_translation_units, unit_options


@dataclass(frozen=True)
class PreviewTranslations:
    locale: str
    original: dict[str, str]
    units: dict[str, dict[str, str]]

    @cached_property
    def native_locales(self) -> dict[str, str]:
        return unit_options(self.locale, self.original).get("field_source_locales", {})

    def values(self, key: str) -> dict[str, str]:
        original = self.original[key]
        native = self.native_locales.get(key, self.locale)
        return {locale: words[key] for locale, words in self.units.items() if key in words} | {native: original}


def matches_source(source: PreviewTranslations, key: str, text: str, base_copy: dict[str, str]) -> bool:
    original = source.original.get(key)
    return original is not None and (
        original == text or (
            base_copy.get(key) == text and system_translation_units(source.locale).get(key) == original
        )
    )


def merge_sample_preview(
    page: dict, sample: PreviewTranslations, template: PreviewTranslations | None, current_template: PreviewTranslations,
    target: str | None,
) -> tuple[dict, dict]:
    projected = {**page, "page_content": page["translation_source_content"]}
    original = source_units(projected)
    base_copy = system_translation_units(sample.locale)
    outputs: dict[str, dict[str, str]] = {locale: {} for locale in PUBLICATION_LOCALES}
    for key, text in original.items():
        sources = (template, sample) if key.startswith(("layout.", "ui.")) else (sample, template)
        words = {}
        for source in reversed(sources):
            if source and matches_source(source, key, text, base_copy):
                words.update(source.values(key))
        if matches_source(current_template, key, text, base_copy):
            for locale, value in current_template.values(key).items():
                words.setdefault(locale, value)
        if base_copy.get(key) == text:
            for locale in outputs:
                if value := system_translation_units(locale).get(key):
                    words.setdefault(locale, value)
        if key not in current_template.original and key not in sample.original:
            words.setdefault(sample.locale, text)
        for locale in outputs.keys() - words.keys():
            del outputs[locale]
        for locale, values in outputs.items():
            values[key] = words[locale]
        if not outputs:
            break

    requested = target or sample.locale
    selected = next((locale for locale in dict.fromkeys((requested, "en", sample.locale)) if locale in outputs), None)
    if selected is None:
        rendered = page
        fallback = "original"
    else:
        rendered = localized_approved(
            {**projected, "translations": {selected: localized_projection(projected, outputs[selected])}}, selected,
        )
        fallback = None if selected == requested else "english" if selected == "en" else "source"
    return rendered, {
        "locales": sorted(outputs),
        "requested_locale": requested,
        "rendered_locale": rendered["locale"],
        "fallback": fallback,
    }
