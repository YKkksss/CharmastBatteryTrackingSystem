import asyncio
from collections import Counter
from collections.abc import Callable, Iterator
import re
from uuid import UUID

import psycopg

from app.config import AliyunMTSettings
from app.modules.translation.aliyun_mt import AliyunMTError, translate, translate_batch
from app.modules.translation.croatian import open_croatian_model, open_croatian_source_model
from app.modules.translation.engine import active_job, matching_units, pending_fields, store_units


PACK_LIMIT = 3_800
PACK_FIELDS = 30
SEGMENT_LIMIT = 3_200
FIELD_MARKER = re.compile(r"ZXQF([0-9]{4})QXZ", re.IGNORECASE)
PROTECTED_MARKER = re.compile(r"ZXQP[0-9]{4}QXZ", re.IGNORECASE)
ALL_MARKERS = re.compile(r"(ZXQ[FP][0-9]{4}QXZ)", re.IGNORECASE)
UNTYPED_VALUES = (
    r"https?://[^\s<>，。；！？]+",
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}",
    r"\{\{[^{}]+\}\}|\$\{[^{}]+\}|\{[A-Za-z_][\w.-]*\}",
    r"\b(?:IEC|EN|ISO|UL|UN|CE|RoHS|REACH|FCC|WEEE|UKCA)\b(?:[ \t]+\d[\w.:/-]*)?",
    r"(?<![A-Za-z])(?:[A-Za-z]+[.-]?)?\d[\w]*(?:[./,:+-]\d[\w]*)*"
    r"(?:[ \t]*(?:mAh|Ah|Wh|kWh|mWh|kW|mW|W|mV|V|mA|A|mm|cm|m|kg|mg|g|L|mL|Hz|kHz|MHz"
    r"|GWh|GJ|MJ|kJ|J|bar|Pa|kPa|rpm|°[CF]|℃|℉|%|Ω|°)(?![A-Za-z]))?",
    r"ZXQ[FP][0-9]{4}QXZ",
)
BRIDGE_FAILURES = {"unsupported_language_pair", "provider_translation_failed"}
FRENCH_BRIDGE_TARGETS = {"bg", "cs", "hu", "lt", "lv", "mt", "sk"}


def protected_pattern(values: list[str]) -> re.Pattern:
    known = sorted({str(value).strip() for value in values if str(value).strip()}, key=len, reverse=True)
    literals = [rf"(?<![A-Za-z0-9]){re.escape(value)}(?![A-Za-z0-9])" for value in known]
    return re.compile("|".join([*literals, *UNTYPED_VALUES]), re.IGNORECASE)


def mask(text: str, pattern: re.Pattern) -> tuple[str, dict[str, str]]:
    replacements = {}

    def replace(match):
        marker = f"ZXQP{len(replacements):04}QXZ"
        replacements[marker] = match.group()
        return marker

    return pattern.sub(replace, text), replacements


def restore(text: str, replacements: dict[str, str]) -> str:
    actual = Counter(marker.group().upper() for marker in PROTECTED_MARKER.finditer(text))
    if actual != Counter(replacements.keys()):
        raise AliyunMTError("protected_values_changed")
    return PROTECTED_MARKER.sub(lambda match: replacements[match.group().upper()], text)


def segments(text: str) -> Iterator[tuple[str, str]]:
    while len(text) > SEGMENT_LIMIT:
        boundary = max(text.rfind("\n", 0, SEGMENT_LIMIT), text.rfind(" ", 0, SEGMENT_LIMIT))
        if boundary < SEGMENT_LIMIT // 2:
            boundary = SEGMENT_LIMIT
            for marker in PROTECTED_MARKER.finditer(text, boundary - 12, boundary + 12):
                if marker.start() < boundary < marker.end():
                    boundary = marker.start()
                    break
            yield text[:boundary], ""
            text = text[boundary:]
        else:
            yield text[:boundary], text[boundary]
            text = text[boundary + 1:]
    if text:
        yield text, ""


def packs(items: list[str]) -> Iterator[list[str]]:
    batch = []
    size = 15
    for item in items:
        added = len(item) + 15
        if batch and (size + added > PACK_LIMIT or len(batch) >= PACK_FIELDS):
            yield batch
            batch, size = [], 15
        batch.append(item)
        size += added
    if batch:
        yield batch


def segmented_response(source: list[str], request: Callable[[str], str]) -> list[str]:
    if len(source) == 1:
        return [request(source[0])]
    tagged = "\n".join(part for index, value in enumerate([*source, ""])
                       for part in (f"ZXQF{index:04}QXZ", value)).rstrip()
    result = request(tagged)
    markers = list(FIELD_MARKER.finditer(result))
    if [int(item[1]) for item in markers] != list(range(len(source) + 1)):
        raise AliyunMTError("field_boundaries_changed")
    values = [result[left.end():right.start()].strip() for left, right in zip(markers, markers[1:])]
    if not all(values):
        raise AliyunMTError("field_boundaries_changed")
    return values


def translate_segments(source: list[str], request: Callable[[str], str]) -> list[str]:
    try:
        if isinstance(request, TranslationRequests) and request.native_preferred:
            results = request.native_batch(source)
        else:
            results = segmented_response(source, request)
        for original, result in zip(source, results):
            if not same_markers(original, result):
                raise AliyunMTError("protected_values_changed")
        return results
    except AliyunMTError as error:
        if error.code not in {
            "field_boundaries_changed", "protected_values_changed", "invalid_text", "provider_translation_failed",
        }:
            raise
        if isinstance(request, TranslationRequests) and request.can_use_native_batch() and not request.native_preferred:
            request.native_preferred = True
            try:
                return request.native_batch(source)
            except AliyunMTError as failure:
                if failure.code in {"access_denied", "service_not_enabled", "service_unavailable_or_overdue"}:
                    request.native_preferred = False
                elif failure.code not in BRIDGE_FAILURES:
                    raise
        if len(source) < 2:
            raise
        middle = len(source) // 2
        return [*translate_segments(source[:middle], request), *translate_segments(source[middle:], request)]


def same_markers(first: str, second: str) -> bool:
    return Counter(marker.upper() for marker in ALL_MARKERS.findall(first)) == Counter(
        marker.upper() for marker in ALL_MARKERS.findall(second)
    )


def local_technical_translation(text: str, model) -> str:
    values = ALL_MARKERS.split(text)
    for index in range(0, len(values), 2):
        part = values[index]
        if not translatable(part):
            continue
        left, right = len(part) - len(part.lstrip()), len(part.rstrip())
        try:
            value = model.translate(part[left:right])
        except Exception:
            raise AliyunMTError("croatian_model_failed") from None
        if not value:
            raise AliyunMTError("croatian_model_failed")
        values[index] = part[:left] + value + part[right:]
    return "".join(values)


class TranslationRequests:
    def __init__(self, settings: AliyunMTSettings, source: str, target: str) -> None:
        self.settings = settings
        self.source = source
        self.target = target
        self.bridge = None
        self.croatian_fallback = source == "hr" and settings.croatian_source_model_dir is not None
        self.native_preferred = self.croatian_fallback
        self.native_cache = {}

    def can_use_native_batch(self) -> bool:
        return not self.croatian_fallback or self.source == "hr"

    def __call__(self, text: str) -> str:
        if not self.croatian_fallback:
            try:
                return self.cloud_translation(text)
            except AliyunMTError as error:
                fallback_available = (
                    self.target == "hr" and self.settings.croatian_model_dir is not None
                ) or (self.source == "hr" and self.settings.croatian_source_model_dir is not None)
                if not fallback_available or error.code not in BRIDGE_FAILURES | {"provider_language_code"}:
                    raise
                self.croatian_fallback = True
        if self.source == "hr":
            english = self.from_croatian(text)
            return english if self.target == "en" else TranslationRequests(self.settings, "en", self.target)(english)
        return self.local_croatian_translation(text)

    def cloud_translation(self, text: str) -> str:
        bridges = ("fr", "en") if self.target in FRENCH_BRIDGE_TARGETS else ("en", "fr")
        bridges = [locale for locale in bridges if locale not in {self.source, self.target}]
        routes = [self.bridge] if self.bridge else [None, *bridges]
        for index, bridge in enumerate(routes):
            try:
                if bridge:
                    intermediate = translate(text, self.source, bridge, self.settings)
                    translated = translate(intermediate.text, bridge, self.target, self.settings)
                else:
                    translated = translate(text, self.source, self.target, self.settings)
                self.bridge = bridge
                return translated.text
            except AliyunMTError as error:
                if index == len(routes) - 1 or error.code not in BRIDGE_FAILURES:
                    raise
        raise AliyunMTError("provider_translation_failed")

    def local_croatian_translation(self, text: str) -> str:
        source = text if self.source == "en" else TranslationRequests(self.settings, self.source, "en")(text)
        return local_technical_translation(source, open_croatian_model(self.settings.croatian_model_dir))

    def from_croatian(self, text: str) -> str:
        return local_technical_translation(text, open_croatian_source_model(self.settings.croatian_source_model_dir))

    def native_batch(self, source: list[str]) -> list[str]:
        missing = list(dict.fromkeys(value for value in source if value not in self.native_cache))
        if missing:
            self.native_cache.update(self.native_round(missing))
        missing = [value for value in missing if value not in self.native_cache]
        pieces = {value: ALL_MARKERS.split(value) for value in missing}
        fragments = list(dict.fromkeys(part.strip() for parts in pieces.values() for part in parts[::2]
                                       if translatable(part)))
        mapped = self.native_round(fragments)
        for value, parts in pieces.items():
            if not all(not translatable(part) or part.strip() in mapped for part in parts[::2]):
                continue
            for index in range(0, len(parts), 2):
                part = parts[index]
                if translatable(part):
                    left, right = len(part) - len(part.lstrip()), len(part.rstrip())
                    parts[index] = part[:left] + mapped[part.strip()] + part[right:]
            self.native_cache[value] = "".join(parts)
        if any(value not in self.native_cache for value in source):
            raise AliyunMTError("provider_translation_failed")
        return [self.native_cache[value] for value in source]

    def native_round(self, values: list[str]) -> dict[str, str]:
        if values and self.source == "hr" and self.croatian_fallback:
            english = [self.from_croatian(text) for text in values]
            results = english if self.target == "en" else (
                TranslationRequests(self.settings, "en", self.target).native_batch(english)
            )
            return dict(zip(values, results))
        via = ("fr", "en") if self.target in FRENCH_BRIDGE_TARGETS else ("en", "fr")
        candidates = list(dict.fromkeys([self.bridge, None, *(route for route in via
                                                              if route not in {self.source, self.target})]))
        result = {}
        for route in candidates:
            missing = [value for value in values if value not in result]
            if not missing:
                break
            for packet in packs(missing):
                result.update(self.native_route(packet, route))
        return result

    def native_route(self, packet: list[str], route: str | None) -> dict[str, str]:
        intermediate = packet
        if route:
            translated = translate_batch(packet, self.source, route, self.settings)
            pairs = [(original, value) for original, value in zip(packet, translated)
                     if isinstance(value, str) and same_markers(original, value)]
            if not pairs:
                return {}
            packet, intermediate = map(list, zip(*pairs))
        final = translate_batch(intermediate, route or self.source, self.target, self.settings)
        return {original: value for original, value in zip(packet, final)
                if isinstance(value, str) and same_markers(original, value)}


def translatable(value: str) -> bool:
    return any(character.isalpha() for character in PROTECTED_MARKER.sub("", value))


def translate_items(source_units: dict[str, str], protected: list[str],
                    request: Callable[[str], str]) -> dict[str, str]:
    pattern = protected_pattern(protected)
    masked = {value: mask(value, pattern) for value in dict.fromkeys(source_units.values())}
    parts = {item: list(segments(item)) if translatable(item) else [(item, "")]
             for item, _ in masked.values()}
    fragments = dict.fromkeys(part for group in parts.values() for part, _ in group if translatable(part))
    for packet in packs(list(fragments)):
        fragments.update(zip(packet, translate_segments(packet, request)))
    translated = {}
    for original, (item, replacements) in masked.items():
        result = "".join((fragments.get(part) or part) + separator for part, separator in parts[item])
        translated[original] = restore(result, replacements)
    return {key: translated[original] for key, original in source_units.items()}


async def execute_translation(dsn: str, job_id: UUID, payload: dict, settings: AliyunMTSettings) -> dict:
    scope, subject_id = payload["scope"], UUID(payload["subject_id"])
    source_locale, locale, digest = payload["source_locale"], payload["locale"], payload["digest"]
    source_units = payload["source_units"]
    field_sources = payload.get("field_source_locales", {})
    if not source_units:
        return {"translated": 0}
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as connection:
        identifiers = (scope, subject_id, locale, digest, job_id)
        if not await active_job(connection, *identifiers):
            return {"obsolete": True}
        current, _, stale = await matching_units(connection, scope, subject_id, source_locale, source_units, locale,
                                                 field_source_locales=field_sources)
        missing = pending_fields(source_units, current.get(locale, {}), stale.get(locale, {}))
        by_source = {}
        for key, text in missing.items():
            by_source.setdefault(field_sources.get(key, source_locale), []).append((key, text))
        translated = 0
        incomplete_error = None
        for actual_source, items in by_source.items():
            request = TranslationRequests(settings, actual_source, locale)
            for index in range(0, len(items), PACK_FIELDS):
                if not await active_job(connection, *identifiers):
                    return {"obsolete": True}
                units = dict(items[index:index + PACK_FIELDS])
                try:
                    values = translate_items(units, payload["protected_values"], request)
                except AliyunMTError as error:
                    if error.code != "provider_translation_failed":
                        raise
                    values = {}
                    for key, original in units.items():
                        try:
                            values.update(translate_items({key: original}, payload["protected_values"], request))
                        except AliyunMTError as field_error:
                            incomplete_error = field_error
                async with connection.transaction():
                    if not await active_job(connection, *identifiers, lock=True):
                        return {"obsolete": True}
                    await store_units(connection, scope, subject_id, source_locale, units, locale, values, "automatic",
                                      field_source_locales=field_sources)
                translated += len(values)
        if incomplete_error:
            raise incomplete_error
    return {"locale": locale, "translated": translated}


def run_translation(_connection, job_id: UUID, payload: dict, *, dsn: str, settings: AliyunMTSettings) -> dict:
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(execute_translation(dsn, job_id, payload, settings))
