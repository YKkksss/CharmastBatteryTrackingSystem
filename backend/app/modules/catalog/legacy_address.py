import re
from dataclasses import dataclass
from unicodedata import category
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

from app.modules.catalog.identity import canonical_public_host


MAX_LEGACY_URL_SIZE = 2048
QUERY_KEY = re.compile(r"[A-Za-z0-9._-]{1,64}")
INVALID_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")
RESERVED_PREFIXES = {"admin", "api", "assets", "auth", "health", "manage", ".well-known"}
RESERVED_FILES = {"favicon.ico", "robots.txt", "sitemap.xml"}


@dataclass(frozen=True, slots=True)
class LegacyAddress:
    host: str
    exact_path: str
    path_key: str
    identity_keys: list[str]
    identity_query: str


def unsafe_text(value: str) -> bool:
    return any(category(character) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for character in value)


def legacy_path_key(path: str) -> str:
    if not path.startswith("/") or INVALID_ESCAPE.search(path) or "\\" in path:
        raise ValueError("历史地址路径或编码无效。")
    decoded = unquote(path, errors="strict")
    if any(character in decoded for character in "\\%?#") or unsafe_text(decoded):
        raise ValueError("历史地址路径包含不能安全匹配的字符。")
    segments = [segment for segment in decoded.split("/") if segment]
    if not segments or any(segment in {".", ".."} for segment in segments):
        raise ValueError("历史地址须指向具体页面，路径段不得跳转目录。")
    root = segments[0].lower()
    if root in RESERVED_PREFIXES or root in RESERVED_FILES:
        raise ValueError("历史地址不可占用后台、系统文件或资源入口。")
    if root == "battery-info" and len(segments) != 3:
        raise ValueError("电池资料的历史地址需包含完整的型号和批次路径。")
    return "/" + "/".join(segments)


def tracking_key(key: str) -> bool:
    normalized = key.lower()
    return normalized in {"lang", "source", "fallback"} or normalized.startswith("utm_")


def query_values(query: str) -> list[tuple[str, str]]:
    if INVALID_ESCAPE.search(query):
        raise ValueError("历史地址查询参数编码无效。")
    pairs = parse_qsl(query, keep_blank_values=True, errors="strict", max_num_fields=32)
    if any(not QUERY_KEY.fullmatch(key) or unsafe_text(value) for key, value in pairs):
        raise ValueError("历史地址查询参数含无效的名称或控制字符。")
    return pairs


def select_identity_query(pairs: list[tuple[str, str]], keys: list[str]) -> str:
    values = {key: [] for key in keys}
    for key, value in pairs:
        if key in values:
            values[key].append(value)
    if any(len(items) != 1 or not items[0].strip() for items in values.values()):
        raise ValueError("批次身份参数必须有唯一且非空的值。")
    query = urlencode([(key, values[key][0]) for key in keys])
    if len(query) > MAX_LEGACY_URL_SIZE:
        raise ValueError("历史地址的身份参数过长。")
    return query


def parse_legacy_address(url: str, keys: list[str] | None) -> LegacyAddress:
    if len(url.encode("utf-8")) > MAX_LEGACY_URL_SIZE or any(char.isspace() for char in url) or unsafe_text(url):
        raise ValueError("历史地址过长或包含空白及控制字符。")
    parts = urlsplit(url)
    if (
        parts.scheme != "https" or not parts.hostname or parts.username is not None
        or parts.port not in {None, 443} or "#" in url or "\\" in url
    ):
        raise ValueError("请填写可核对的完整 HTTPS 地址，地址不可包含用户名、非标准端口或锚点。")
    host = canonical_public_host(parts.hostname)
    path_key = legacy_path_key(parts.path)
    pairs = query_values(parts.query)
    identity_keys = sorted({key for key, _ in pairs if not tracking_key(key)} if keys is None else keys)
    if (
        len(identity_keys) > 16 or len(set(identity_keys)) != len(identity_keys)
        or any(not QUERY_KEY.fullmatch(key) or tracking_key(key) for key in identity_keys)
    ):
        raise ValueError("身份参数须唯一，语言、来源和归因参数不能用来识别批次。")
    return LegacyAddress(host, parts.path, path_key, identity_keys, select_identity_query(pairs, identity_keys))
