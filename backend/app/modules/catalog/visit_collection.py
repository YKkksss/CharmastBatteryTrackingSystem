import csv
import gzip
import json
import re
import zlib
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from hashlib import blake2s
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from pathlib import Path
from urllib.parse import quote, urlencode
from socket import AF_INET, AF_INET6, inet_pton
from uuid import UUID

from app.config import PUBLICATION_LOCALES, VisitCollectionSettings
from app.modules.catalog.legacy_address import legacy_path_key


MINUTE = timedelta(minutes=1)
SHANGHAI = timezone(timedelta(hours=8))
SPOOL_LIFETIME = timedelta(hours=1)
BATCH_SIZE = 1000
MAX_LINE_BYTES = 8192
BITMAP_SIZE = 16384
SEGMENT_FORMAT = "%Y%m%d%H%M"
MARKER_NAME = re.compile(r"ready-([0-9]{12})")
MODEL_PATH = re.compile(r"/battery-info/utopia/m-[a-f0-9]{32}")
BATCH_PATH = re.compile(r"/battery-info/[^./][^/]*/[^./][^/]*")
STATIC_BATCH_PATH = re.compile(r"/battery-info/(?:[a-z0-9]{12}/[a-z0-9]{12}|m-[a-f0-9]{32}/b-[a-f0-9]{32})")
QR_TOKEN = re.compile(r"[a-f0-9]{32}")
HOST = re.compile(r"[a-z0-9][a-z0-9.-]{0,251}[a-z0-9]")
COUNTRY = re.compile(r"[A-Z]{2}")
HTML_LANG = re.compile(rb'<html\s+lang=["\']([a-zA-Z-]+)["\']', re.IGNORECASE)
ROBOTS = re.compile(
    r"bot|crawl|spider|slurp|monitor|uptime|preview|prefetch|headless|lighthouse|"
    r"pbdmps-|curl/|wget/|python-requests|python-urllib|go-http-client",
    re.IGNORECASE,
)
BROWSERS = (
    ("wechat", ("micromessenger",)),
    ("edge", ("edg/", "edga/", "edgios/", "edge/")),
    ("samsung", ("samsungbrowser/",)),
    ("opera", ("opr/", "opera/")),
    ("firefox", ("firefox/", "fxios/")),
    ("chrome", ("chrome/", "crios/", "chromium/")),
    ("safari", ("safari/",)),
)


@dataclass(frozen=True)
class Visit:
    time: datetime
    host: str
    path: str
    token: str
    source: str
    language: str
    agent: str
    address: IPv4Address | IPv6Address
    legacy_brand: str

    @property
    def route_key(self) -> tuple[str, str, str]:
        return self.host, self.path, self.token

    @property
    def page_url(self) -> str:
        query = {}
        if self.token:
            query["qr"] = self.token
        elif self.source == "qr":
            query["source"] = "qr"
        if self.language != "index":
            query["lang"] = self.language
        return f"https://{self.host}{quote(self.path)}" + ("?" + urlencode(query) if query else "")


class IncompleteVisitSegment(ValueError):
    pass


def local_date(value: datetime) -> date:
    return value.astimezone(SHANGHAI).date()


def parse_visit(line: bytes, minute: datetime) -> Visit | None:
    try:
        entry = json.loads(line)
        time = datetime.fromisoformat(entry["time"])
        if "msec" in entry:
            time = datetime.fromtimestamp(float(entry["msec"]), UTC)
        host, path, token = entry["host"], entry["path"].removesuffix("/"), entry["token"]
        agent = entry["agent"][:512]
        language = entry["language"]
        if not minute <= time < minute + MINUTE or not HOST.fullmatch(host) or len(path) > 2048:
            return None
        if entry["type"] == "model":
            if not MODEL_PATH.fullmatch(path) or not QR_TOKEN.fullmatch(token):
                return None
        elif entry["type"] == "batch" and not token and BATCH_PATH.fullmatch(path):
            path = legacy_path_key(path)
            if not BATCH_PATH.fullmatch(path):
                return None
        else:
            return None
        if ROBOTS.search(agent):
            return None
        if language != "index" and language not in PUBLICATION_LOCALES:
            return None
        address = ip_address(entry["ip"])
        return Visit(time, host, path, token, "qr" if token or entry["source"] == "qr" else "direct",
                     language, agent, getattr(address, "ipv4_mapped", None) or address, entry.get("legacy_brand", ""))
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        return None


def read_country_prefixes(path: Path) -> dict[int, dict[int, dict[int, str]] | bytearray]:
    if path.name.lower().endswith(".csv.gz"):
        ranges = {4: bytearray(), 6: bytearray()}
        previous_end = {4: b"", 6: b""}
        try:
            with gzip.open(path, "rt", encoding="ascii", newline="") as source:
                for start, end, code in csv.reader(source):
                    version, family = (6, AF_INET6) if ":" in start else (4, AF_INET)
                    first, last = inet_pton(family, start), inet_pton(family, end)
                    if first > last or first <= previous_end[version] or not COUNTRY.fullmatch(code):
                        raise ValueError
                    ranges[version].extend(first + last + code.encode("ascii"))
                    previous_end[version] = last
            if not any(ranges.values()):
                raise ValueError
        except (ValueError, csv.Error, EOFError, zlib.error) as error:
            raise OSError("访问统计地区表无效") from error
        return ranges
    countries = {4: defaultdict(dict), 6: defaultdict(dict)}
    try:
        with path.open(encoding="utf-8-sig", newline="") as source:
            rows = csv.DictReader(source)
            if not rows.fieldnames or not {"network", "country_code"} <= set(rows.fieldnames):
                raise ValueError
            for row in rows:
                network = ip_network(row["network"])
                code = row["country_code"]
                if not COUNTRY.fullmatch(code):
                    raise ValueError
                base = int(network.network_address) >> (network.max_prefixlen - network.prefixlen)
                previous = countries[network.version][network.prefixlen].setdefault(base, code)
                if previous != code:
                    raise ValueError
    except (TypeError, ValueError, csv.Error) as error:
        raise OSError("访问统计地区表无效") from error
    return {version: dict(sorted(prefixes.items(), reverse=True)) for version, prefixes in countries.items()}


def country_for(address, countries: dict) -> str:
    if not address.is_global or address.is_multicast or address.is_reserved:
        return "unknown"
    index = countries.get(address.version, {})
    if isinstance(index, bytearray):
        packed = address.packed
        width = len(packed)
        stride = width * 2 + 2
        position = bisect_right(range(0, len(index), stride), packed, key=lambda i: index[i:i + width])
        offset = position * stride
        if not position or packed > index[offset - width - 2:offset - 2]:
            return "unknown"
        code = index[offset - 2:offset].decode("ascii")
        return code if code != "ZZ" else "unknown"
    number = int(address)
    for length, blocks in index.items():
        code = blocks.get(number >> (address.max_prefixlen - length))
        if code:
            return code if code != "ZZ" else "unknown"
    return "unknown"


def browser_and_device(agent: str) -> tuple[str, str]:
    agent = agent.lower()
    browser = next((name for name, markers in BROWSERS if any(marker in agent for marker in markers)), "other")
    if "ipad" in agent or "tablet" in agent or ("android" in agent and "mobile" not in agent):
        return browser, "tablet"
    if any(marker in agent for marker in ("mobile", "android", "iphone", "ipod")):
        return browser, "mobile"
    if any(marker in agent for marker in ("windows", "macintosh", "linux", "x11", "cros")):
        return browser, "desktop"
    return browser if agent else "unknown", "unknown"


def visitor_bit(visit: Visit, visit_date: date, brand_id: UUID, key: bytes) -> int:
    digest = blake2s(key=key, digest_size=4)
    digest.update(visit_date.isoformat().encode("ascii"))
    digest.update(brand_id.bytes)
    digest.update(bytes((visit.address.version,)))
    digest.update(visit.address.packed)
    digest.update(visit.agent.encode("utf-8", errors="replace"))
    return 1 << (int.from_bytes(digest.digest()) % BITMAP_SIZE)


def find_routes(connection, visits: list[Visit]) -> dict:
    keys = list({visit.route_key for visit in visits})
    if not keys:
        return {}
    hosts, paths, tokens = map(list, zip(*keys))
    rows = connection.execute("""
        WITH lookup AS (
            SELECT * FROM unnest(%s::text[], %s::text[], %s::text[]) AS input(host, path, token)
        )
        SELECT l.host, l.path, l.token, q.brand_id, q.model_id, NULL::uuid AS batch_id,
               q.id AS model_qr_id, w.code
        FROM lookup l
        JOIN public.model_qr_codes q ON q.token = l.token AND q.host = l.host AND q.path = l.path
        JOIN public.brand_workspaces w ON w.id = q.brand_id
        UNION ALL
        SELECT l.host, l.path, l.token, r.brand_id, v.model_id, r.batch_id, NULL::uuid, w.code
        FROM lookup l
        JOIN public.brand_domains d ON d.host = l.host
        JOIN public.batch_routes r ON r.domain_id = d.id AND r.brand_id = d.brand_id AND r.host = l.host
            AND r.exact_path IN (l.path, l.path || '/')
        JOIN public.production_batches b ON b.brand_id = r.brand_id AND b.id = r.batch_id
        JOIN public.model_variants v ON v.brand_id = b.brand_id AND v.id = b.variant_id
        JOIN public.brand_workspaces w ON w.id = r.brand_id
        WHERE l.token = ''
        UNION ALL
        SELECT l.host, l.path, l.token, legacy.brand_id, v.model_id, legacy.batch_id, NULL::uuid, w.code
        FROM lookup l
        JOIN public.brand_domains d ON d.host = l.host
        JOIN public.legacy_qr_routes legacy ON legacy.domain_id = d.id AND legacy.brand_id = d.brand_id
            AND legacy.host = l.host AND legacy.path_key = l.path AND cardinality(legacy.identity_keys) = 0
        JOIN public.production_batches b ON b.brand_id = legacy.brand_id AND b.id = legacy.batch_id
        JOIN public.model_variants v ON v.brand_id = b.brand_id AND v.id = b.variant_id
        JOIN public.brand_workspaces w ON w.id = legacy.brand_id
        WHERE l.token = ''
    """, (hosts, paths, tokens)).fetchall()
    routes = {}
    for host, path, token, *identity in rows:
        key = host, path, token
        if key not in routes:
            routes[key] = tuple(identity)
        elif routes[key] != tuple(identity):
            routes[key] = None
    return routes


def default_language(visit: Visit, root: Path | None, brand_code: str) -> str:
    if root is None:
        return "unknown"
    if visit.token:
        index = root / "hosts" / visit.host / "model-qr" / visit.path.rsplit("/", 1)[-1] / visit.token / "index.html"
    elif STATIC_BATCH_PATH.fullmatch(visit.path):
        index = root / "hosts" / visit.host / visit.path.removeprefix("/") / "index.html"
    else:
        index = root / brand_code / visit.path.removeprefix("/") / "index.html"
    try:
        resolved = index.resolve(strict=True)
        if not resolved.is_relative_to(root.resolve()) or resolved.stat().st_mtime >= visit.time.timestamp() + 1:
            return "unknown"
        with resolved.open("rb") as page:
            match = HTML_LANG.search(page.read(1024))
            if match:
                language = match[1].decode("ascii")
                if language in PUBLICATION_LOCALES:
                    return language
    except (OSError, RuntimeError):
        pass
    return "unknown"


def write_visits(connection, visits, config, publication_root, countries) -> None:
    routes = find_routes(connection, visits)
    totals = {}
    details = []
    languages = {}
    for visit in visits:
        route = routes.get(visit.route_key)
        if route is None:
            continue
        brand_id, model_id, batch_id, qr_id, brand_code = route
        if not qr_id and not STATIC_BATCH_PATH.fullmatch(visit.path) and visit.legacy_brand != brand_code:
            continue
        visit_date = local_date(visit.time)
        browser, device = browser_and_device(visit.agent)
        language = visit.language
        if language == "index":
            if visit.route_key not in languages:
                languages[visit.route_key] = default_language(visit, publication_root, brand_code)
            language = languages[visit.route_key]
        dimensions = (
            visit_date, brand_id, model_id, batch_id, qr_id, visit.source,
            country_for(visit.address, countries), language, browser, device,
        )
        details.append((visit.time, visit.address, visit.page_url, *dimensions))
        pv, bitmap = totals.get(dimensions, (0, 0))
        totals[dimensions] = pv + 1, bitmap | visitor_bit(visit, visit_date, brand_id, config.hash_key)
    if totals:
        with connection.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO public.public_visit_details
                    (visited_at, ip, url, visit_date, brand_id, model_id, batch_id, model_qr_id, source, region,
                     language, browser, device)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, details)
            cursor.executemany("""
                INSERT INTO public.public_visit_daily AS previous
                    (visit_date, brand_id, model_id, batch_id, model_qr_id, source, region, language, browser,
                     device, pv, visitor_bitmap)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::bit(16384))
                ON CONFLICT (visit_date, brand_id, model_id, batch_id, model_qr_id, source, region, language, browser, device)
                DO UPDATE SET pv = previous.pv + EXCLUDED.pv, visitor_bitmap = previous.visitor_bitmap | EXCLUDED.visitor_bitmap
            """, [(*dimensions, pv, format(bitmap, f"0{BITMAP_SIZE}b")) for dimensions, (pv, bitmap) in totals.items()])


def spool_markers(spool: Path) -> dict[datetime, Path]:
    markers = {}
    for path in spool.glob("ready-*"):
        match = MARKER_NAME.fullmatch(path.name)
        if match:
            try:
                markers[datetime.strptime(match[1], SEGMENT_FORMAT).replace(tzinfo=UTC)] = path
            except ValueError:
                continue
    return markers


def mark_partial(connection, first: datetime, end: datetime) -> None:
    connection.execute("""
        INSERT INTO public.visit_statistics_partial_days (visit_date)
        SELECT day::date FROM public.visit_statistics_settings AS settings
        CROSS JOIN LATERAL generate_series(greatest(%s::date, settings.coverage_start), %s::date,
                                           '1 day'::interval) AS day
        ON CONFLICT DO NOTHING
    """, (local_date(first), local_date(end - timedelta(microseconds=1))))


def read_segment(stream, minute, offset) -> tuple[int, list[Visit], bool]:
    stream.seek(offset)
    visits = []
    for _ in range(BATCH_SIZE):
        line = stream.readline(MAX_LINE_BYTES)
        if not line:
            return stream.tell(), visits, True
        if not line.endswith(b"\n"):
            raise IncompleteVisitSegment("访问队列记录不完整")
        visit = parse_visit(line, minute)
        if visit is not None:
            visits.append(visit)
    return stream.tell(), visits, False


def collect_visits(connection, config, publication_root, countries, *, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    markers = spool_markers(config.spool)
    if not markers:
        return
    newest = max(markers)
    oldest_available = now.replace(second=0, microsecond=0) - SPOOL_LIFETIME
    safe_through = min(now.replace(second=0, microsecond=0) - MINUTE, newest + MINUTE)
    processed_segment = None
    with connection.transaction():
        enabled_at, processed_through, coverage_start, enabled, detail_started = connection.execute("""
            SELECT enabled_at, processed_through_at, coverage_start, enabled, detail_started_at
            FROM public.visit_statistics_settings WHERE singleton FOR UPDATE
        """).fetchone()
        pause = config.spool / "paused"
        if enabled:
            pause.unlink(missing_ok=True)
        elif not pause.exists():
            pause.touch()
        if now - newest < MINUTE * 2:
            connection.execute("""
                UPDATE public.visit_statistics_settings SET collector_at=now(), collecting=enabled, geo_ready=%s
                WHERE singleton AND (collector_at IS NULL OR collector_at < now()-interval '15 seconds'
                  OR collecting<>enabled OR geo_ready<>%s)
            """, (bool(countries), bool(countries)))
        if enabled_at is None:
            first = min(markers)
            activation = config.spool / "activated-at"
            if activation.is_file():
                enabled_at = min(datetime.fromtimestamp(activation.stat().st_mtime, UTC), now)
                first = min(first, enabled_at.replace(second=0, microsecond=0))
            else:
                enabled_at = min(max(first, datetime.fromtimestamp(markers[first].stat().st_mtime, UTC)), now)
            enabled_at = enabled_at.replace(microsecond=enabled_at.microsecond // 1000 * 1000)
            coverage_start = local_date(enabled_at)
            processed_through = first
            connection.execute("""
                UPDATE public.visit_statistics_settings
                SET enabled_at = %s, coverage_start = %s, processed_through_at = %s WHERE singleton
            """, (enabled_at, coverage_start, processed_through))
        minute = max(processed_through, oldest_available)
        if detail_started is None and enabled:
            connection.execute("""
                UPDATE public.visit_statistics_settings SET detail_started_at=%s WHERE singleton
            """, (max(minute, enabled_at),))
        if minute >= safe_through:
            return
        if minute > processed_through:
            mark_partial(connection, processed_through, minute)
            connection.execute("""
                UPDATE public.visit_statistics_settings SET processed_through_at = %s WHERE singleton
            """, (minute,))
        pauses = connection.execute("""
            SELECT paused_at, resumed_at FROM public.visit_statistics_pauses
            WHERE paused_at < %s AND (resumed_at IS NULL OR resumed_at > %s)
        """, (safe_through, minute)).fetchall()
        for start, end in pauses:
            mark_partial(connection, max(start, minute), min(end or safe_through, safe_through))
        while minute < safe_through:
            segment = f"{minute:{SEGMENT_FORMAT}}"
            path = config.spool / f"visits-{segment}.jsonl"
            if minute not in markers or (config.spool / f"loss-{segment}").is_file():
                mark_partial(connection, minute, minute + MINUTE)
            if path.is_file():
                position = connection.execute("""
                    SELECT byte_offset FROM public.visit_statistics_spool_offsets WHERE minute = %s
                """, (minute,)).fetchone()
                offset = position[0] if position else 0
                try:
                    with path.open("rb") as stream:
                        offset, visits, complete = read_segment(stream, minute, offset)
                except (FileNotFoundError, IncompleteVisitSegment):
                    mark_partial(connection, minute, minute + MINUTE)
                    complete = True
                else:
                    write_visits(connection, [visit for visit in visits
                                              if visit.time >= enabled_at and local_date(visit.time) >= coverage_start
                                              and not any(start <= visit.time and (end is None or visit.time < end)
                                                          for start, end in pauses)],
                                 config, publication_root, countries)
                    if not complete:
                        connection.execute("""
                            INSERT INTO public.visit_statistics_spool_offsets (minute, byte_offset) VALUES (%s, %s)
                            ON CONFLICT (minute) DO UPDATE SET byte_offset = EXCLUDED.byte_offset
                        """, (minute, offset))
                        return
                processed_segment = path
            minute += MINUTE
            if processed_segment is not None:
                break
        connection.execute("DELETE FROM public.visit_statistics_spool_offsets WHERE minute < %s", (minute,))
        connection.execute("""
            UPDATE public.visit_statistics_settings SET processed_through_at = %s WHERE singleton
        """, (minute,))
    if processed_segment is not None:
        processed_segment.unlink(missing_ok=True)


def expire_visit_statistics(connection) -> None:
    with connection.transaction():
        coverage_start = connection.execute("""
            SELECT greatest(coverage_start, (now() AT TIME ZONE 'Asia/Shanghai')::date - retention_days + 1)
            FROM public.visit_statistics_settings WHERE singleton AND enabled_at IS NOT NULL FOR UPDATE
        """).fetchone()
        if coverage_start:
            connection.execute("DELETE FROM public.visit_statistics_pauses WHERE resumed_at < %s", coverage_start)
            connection.execute("DELETE FROM public.public_visit_daily WHERE visit_date < %s", coverage_start)
            connection.execute("DELETE FROM public.visit_statistics_partial_days WHERE visit_date < %s", coverage_start)
            connection.execute("""
                UPDATE public.visit_statistics_settings SET coverage_start = %s WHERE singleton AND coverage_start < %s
            """, coverage_start * 2)
