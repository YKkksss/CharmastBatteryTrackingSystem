import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from dotenv import dotenv_values
from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict

from app.modules.catalog.identity import BRAND_CODE_PATTERN


class ConfigurationError(ValueError):
    pass


DEFAULT_FILE_ROOT = Path(__file__).resolve().parents[2] / "docker/volumes/pbdmps-api-1/files"
DEFAULT_PUBLICATION_ROOT = Path(__file__).resolve().parents[2] / "docker/volumes/pbdmps-public-1/published"
DEFAULT_MAX_FILE_BYTES = 100 * 1024**2
DEFAULT_FILE_CAPACITY_BYTES = 100 * 1024**3
PUBLICATION_LOCALES = frozenset(
    ("bg", "cs", "da", "de", "el", "en", "es", "et", "fi", "fr", "ga", "hr", "hu",
     "it", "lt", "lv", "mt", "nl", "pl", "pt", "ro", "sk", "sl", "sv", "zh-CN"),
)


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    direct_url: str = field(repr=False)
    host: str
    port: int
    cors_origins: tuple[str, ...]
    auth_origins: tuple[str, ...] = ()
    allow_insecure_local_auth: bool = False
    file_root: Path = DEFAULT_FILE_ROOT
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    file_capacity_bytes: int = DEFAULT_FILE_CAPACITY_BYTES
    emergency_publication_languages: dict[str, tuple[str, ...]] = field(default_factory=dict)
    publication_root: Path = DEFAULT_PUBLICATION_ROOT
    publication_verify_port: int = 443
    publication_verify_ca_file: Path | None = None
    publication_review_required: bool = True


def database_address(value: str, key: str) -> str:
    try:
        url = urlsplit(value)
        if (
            url.scheme in {"postgres", "postgresql"}
            and url.hostname
            and len(url.path) > 1
            and "#" not in value
        ):
            parameters = []
            for item in url.query.split("&"):
                name, _, parameter = item.partition("=")
                if unquote(name) == "schema" and unquote(parameter) == "public":
                    continue
                parameters.append(item)
            address = url._replace(query="&".join(parameters)).geturl()
            conninfo_to_dict(address)
            return address
    except (ValueError, ProgrammingError):
        pass
    raise ConfigurationError(f"{key} 必须是包含主机和数据库名称的有效 PostgreSQL 连接地址。")


def read_origins(value: str, key: str = "CORS_ORIGINS") -> tuple[str, ...]:
    if not value.strip():
        return ()
    origins = []
    for entry in value.split(","):
        entry = entry.strip()
        try:
            url = urlsplit(entry)
            host = url.hostname
            if (
                url.scheme not in {"http", "https"}
                or not host
                or url.username is not None
                or url.path not in {"", "/"}
                or any(c in entry for c in "*?#\\")
                or any(c.isspace() for c in entry)
            ):
                raise ValueError
            host = f"[{host}]" if ":" in host else host.encode("idna").decode("ascii")
            port = url.port
            if port is not None and port != {"http": 80, "https": 443}[url.scheme]:
                host = f"{host}:{port}"
            origins.append(f"{url.scheme}://{host}")
        except (ValueError, UnicodeError):
            raise ConfigurationError(f"{key} 只接受逗号分隔的完整 HTTP 或 HTTPS 来源。") from None
    return tuple(dict.fromkeys(origins))


def runtime_database_url(env: Mapping[str, str]) -> str:
    value = env.get("DATABASE_URL", "")
    if not value and env.get("PBDMPS_DATABASE_PASSWORD"):
        password = quote(env["PBDMPS_DATABASE_PASSWORD"], safe="")
        value = f"postgresql://pbdmps_app:{password}@db:5432/pbdmps"
    return database_address(value, "DATABASE_URL")


def read_byte_limit(env: Mapping[str, str], key: str, default: int) -> int:
    value = env.get(key, str(default)).strip()
    if not re.fullmatch(r"[0-9]{1,16}", value) or int(value) <= 0:
        raise ConfigurationError(f"{key} 必须是正整数，单位为字节。")
    return int(value)


def read_publication_languages(value: str) -> dict[str, tuple[str, ...]]:
    def unique_brands(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError
        return result

    try:
        values = json.loads(value or "{}", object_pairs_hook=unique_brands)
        if not isinstance(values, dict):
            raise ValueError
        for brand, languages in values.items():
            if (
                len(brand) > 64
                or not BRAND_CODE_PATTERN.fullmatch(brand)
                or not isinstance(languages, list)
                or not languages
                or any(not isinstance(locale, str) or locale not in PUBLICATION_LOCALES for locale in languages)
                or len(set(languages)) != len(languages)
            ):
                raise ValueError
        return {brand: tuple(languages) for brand, languages in values.items()}
    except ValueError:
        raise ConfigurationError(
            "PBDMPS_EMERGENCY_PUBLICATION_LANGUAGES 应为品牌代码到已确认语言列表的 JSON 对象。",
        ) from None


def read_settings(env: Mapping[str, str]) -> Settings:
    port_text = env.get("PORT", "3000")
    if not re.fullmatch(r"[0-9]{1,5}", port_text) or not 1 <= int(port_text) <= 65535:
        raise ConfigurationError("PORT 必须是 1 至 65535 的整数。")
    verify_port = env.get("PBDMPS_PUBLICATION_VERIFY_HTTPS_PORT", "443")
    if not re.fullmatch(r"[0-9]{1,5}", verify_port) or not 1 <= int(verify_port) <= 65535:
        raise ConfigurationError("PBDMPS_PUBLICATION_VERIFY_HTTPS_PORT 必须是 1 至 65535 的整数。")
    verify_ca = env.get("PBDMPS_PUBLICATION_VERIFY_CA_FILE")
    host = env.get("HOST", "127.0.0.1").strip()
    if not host or re.search(r"[\s/]", host):
        raise ConfigurationError("HOST 必须是有效的监听地址。")
    database_url = runtime_database_url(env)
    direct_url = env.get("DIRECT_URL")
    local_auth = env.get("PBDMPS_ALLOW_INSECURE_LOCAL_AUTH", "0").strip().lower()
    if local_auth not in {"0", "1", "false", "true"}:
        raise ConfigurationError("PBDMPS_ALLOW_INSECURE_LOCAL_AUTH 只接受 0、1、false 或 true。")
    review_required = env.get("PBDMPS_PUBLICATION_REVIEW_REQUIRED", "1").strip().lower()
    if review_required not in {"0", "1", "false", "true"}:
        raise ConfigurationError("PBDMPS_PUBLICATION_REVIEW_REQUIRED 只接受 0、1、false 或 true。")
    max_file_bytes = read_byte_limit(env, "PBDMPS_MAX_FILE_BYTES", DEFAULT_MAX_FILE_BYTES)
    file_capacity_bytes = read_byte_limit(env, "PBDMPS_FILE_CAPACITY_BYTES", DEFAULT_FILE_CAPACITY_BYTES)
    if max_file_bytes > file_capacity_bytes:
        raise ConfigurationError("单文件额度不能超过文件库总额度。")
    return Settings(
        database_url=database_url,
        direct_url=database_address(direct_url, "DIRECT_URL") if direct_url else database_url,
        host=host,
        port=int(port_text),
        cors_origins=read_origins(env.get("CORS_ORIGINS", "")),
        auth_origins=read_origins(env.get("PBDMPS_AUTH_ORIGINS", ""), "PBDMPS_AUTH_ORIGINS"),
        allow_insecure_local_auth=local_auth in {"1", "true"},
        file_root=Path(env["PBDMPS_FILE_ROOT"]).resolve() if env.get("PBDMPS_FILE_ROOT") else DEFAULT_FILE_ROOT,
        max_file_bytes=max_file_bytes,
        file_capacity_bytes=file_capacity_bytes,
        emergency_publication_languages=read_publication_languages(
            env.get("PBDMPS_EMERGENCY_PUBLICATION_LANGUAGES", ""),
        ),
        publication_root=Path(env["PBDMPS_PUBLICATION_ROOT"]).resolve()
        if env.get("PBDMPS_PUBLICATION_ROOT") else DEFAULT_PUBLICATION_ROOT,
        publication_verify_port=int(verify_port),
        publication_verify_ca_file=Path(verify_ca).resolve() if verify_ca else None,
        publication_review_required=review_required in {"1", "true"},
    )


def load_environment() -> dict[str, str]:
    path = Path(__file__).resolve().parents[1] / ".env"
    values = dotenv_values(path, encoding="utf-8-sig", interpolate=False)
    env = {key: value for key, value in values.items() if value is not None}
    if "PBDMPS_DATABASE_PASSWORD" in os.environ and "DATABASE_URL" not in os.environ:
        env.pop("DATABASE_URL", None)
    return {**env, **os.environ}


def get_settings() -> Settings:
    return read_settings(load_environment())


def get_migration_url() -> str:
    env = load_environment()
    direct_url = env.get("DIRECT_URL")
    return database_address(direct_url, "DIRECT_URL") if direct_url else runtime_database_url(env)
