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
DEFAULT_MAX_ATTACHMENT_BYTES = 1024**3
MAX_COS_UPLOAD_BYTES = 5 * 1024**3
PUBLICATION_LOCALES = frozenset(
    ("bg", "cs", "da", "de", "el", "en", "es", "et", "fi", "fr", "ga", "hr", "hu",
     "it", "lt", "lv", "mt", "nl", "pl", "pt", "ro", "sk", "sl", "sv", "zh-CN"),
)
ALIYUN_MT_ENDPOINTS = {
    "cn-hangzhou": "mt.cn-hangzhou.aliyuncs.com",
    "ap-southeast-1": "mt.ap-southeast-1.aliyuncs.com",
}


@dataclass(frozen=True)
class AliyunMTSettings:
    region: str = "cn-hangzhou"
    credential_file: Path | None = None
    credential_target: str = "PBDMPS/AliyunMT/dev"
    croatian_model_dir: Path | None = None
    croatian_source_model_dir: Path | None = None

    @property
    def endpoint(self) -> str:
        return ALIYUN_MT_ENDPOINTS[self.region]


@dataclass(frozen=True)
class CosSettings:
    bucket: str
    region: str
    endpoint: str
    prefix: str
    credential_file: Path | None
    credential_target: str = "PBDMPS/COS/dev"


@dataclass(frozen=True)
class FileMonitorSettings:
    interval_seconds: int = 0
    capacity_percent: int = 85
    webhook: str | None = field(default=None, repr=False)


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
    max_attachment_bytes: int = DEFAULT_MAX_ATTACHMENT_BYTES
    file_trash_retention_days: int = 30
    file_monitor: FileMonitorSettings = field(default_factory=FileMonitorSettings)
    cos: CosSettings | None = None
    aliyun_mt: AliyunMTSettings = field(default_factory=AliyunMTSettings)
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


def read_cos_settings(env: Mapping[str, str]) -> CosSettings | None:
    bucket = env.get("PBDMPS_COS_BUCKET", "").strip()
    region = env.get("PBDMPS_COS_REGION", "").strip()
    endpoint = env.get("PBDMPS_COS_ENDPOINT", "").strip()
    credential_path = env.get("PBDMPS_COS_CREDENTIAL_FILE", "").strip()
    if not any((bucket, region, endpoint, credential_path)):
        return None
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,50}-[0-9]{5,20}", bucket):
        raise ConfigurationError("PBDMPS_COS_BUCKET 需要包含 APPID 的完整 COS 桶名。")
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,31}", region):
        raise ConfigurationError("PBDMPS_COS_REGION 需要有效的 COS 地域代码。")
    endpoint = endpoint or f"https://{bucket}.cos.{region}.myqcloud.com"
    try:
        url = urlsplit(endpoint)
        if (url.scheme != "https" or not url.hostname or url.username is not None or url.port not in (None, 443)
                or url.path not in {"", "/"} or url.query or url.fragment
                or not re.fullmatch(r"[a-z0-9.-]+", url.hostname)):
            raise ValueError
    except ValueError:
        raise ConfigurationError("PBDMPS_COS_ENDPOINT 需要 HTTPS 对象存储域名。") from None
    default_prefix = "pbdmps/prod" if credential_path else "pbdmps/test"
    prefix = (env.get("PBDMPS_COS_PREFIX", "").strip() or default_prefix).strip("/")
    if not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", prefix) or len(prefix) > 120:
        raise ConfigurationError("PBDMPS_COS_PREFIX 需要有效的项目目录前缀。")
    if not credential_path and os.name != "nt":
        raise ConfigurationError("PBDMPS_COS_CREDENTIAL_FILE 需要指向服务器提供的只读凭据文件。")
    return CosSettings(bucket, region, url.hostname, prefix, Path(credential_path) if credential_path else None)


def read_file_monitor_settings(env: Mapping[str, str]) -> FileMonitorSettings:
    interval = env.get("PBDMPS_FILE_MONITOR_INTERVAL_SECONDS", "0").strip()
    percent = env.get("PBDMPS_FILE_MONITOR_CAPACITY_PERCENT", "85").strip()
    webhook = env.get("PBDMPS_FILE_MONITOR_WEBHOOK", "").strip()
    if not re.fullmatch(r"[0-9]{1,5}", interval) or (int(interval) and not 60 <= int(interval) <= 86400):
        raise ConfigurationError("PBDMPS_FILE_MONITOR_INTERVAL_SECONDS 需要 0 或 60 至 86400 秒。")
    if not re.fullmatch(r"[0-9]{1,3}", percent) or not 1 <= int(percent) <= 100:
        raise ConfigurationError("PBDMPS_FILE_MONITOR_CAPACITY_PERCENT 需要 1 至 100。")
    if webhook:
        try:
            endpoint = urlsplit(webhook)
            if (endpoint.scheme != "https" or not endpoint.hostname or endpoint.port == 0 or endpoint.username is not None
                    or endpoint.fragment or any(char.isspace() for char in webhook)):
                raise ValueError
        except ValueError:
            raise ConfigurationError("PBDMPS_FILE_MONITOR_WEBHOOK 需要有效的 HTTPS 通知地址。") from None
    return FileMonitorSettings(int(interval), int(percent), webhook or None)


def read_aliyun_mt_settings(env: Mapping[str, str]) -> AliyunMTSettings:
    region = env.get("PBDMPS_ALIYUN_MT_REGION", "").strip() or "cn-hangzhou"
    if region not in ALIYUN_MT_ENDPOINTS:
        raise ConfigurationError("PBDMPS_ALIYUN_MT_REGION 需为 cn-hangzhou 或 ap-southeast-1。")
    credential_file = env.get("PBDMPS_ALIYUN_MT_CREDENTIAL_FILE", "").strip()
    croatian_model = env.get("PBDMPS_TRANSLATION_CROATIAN_MODEL_DIR", "").strip()
    croatian_source_model = env.get("PBDMPS_TRANSLATION_CROATIAN_SOURCE_MODEL_DIR", "").strip()
    return AliyunMTSettings(region, Path(credential_file) if credential_file else None,
                            croatian_model_dir=Path(croatian_model) if croatian_model else None,
                            croatian_source_model_dir=Path(croatian_source_model) if croatian_source_model else None)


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
    cos = read_cos_settings(env)
    if cos and max_file_bytes > MAX_COS_UPLOAD_BYTES:
        raise ConfigurationError("COS 单次上传的单文件额度最多为 5 GiB。")
    retention_days = env.get("PBDMPS_FILE_TRASH_RETENTION_DAYS", "30").strip()
    if not re.fullmatch(r"[0-9]{1,4}", retention_days):
        raise ConfigurationError("PBDMPS_FILE_TRASH_RETENTION_DAYS 需要 0 至 9999 天。")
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
        max_attachment_bytes=read_byte_limit(env, "PBDMPS_MAX_ATTACHMENT_BYTES", DEFAULT_MAX_ATTACHMENT_BYTES),
        file_trash_retention_days=int(retention_days),
        file_monitor=read_file_monitor_settings(env),
        cos=cos,
        aliyun_mt=read_aliyun_mt_settings(env),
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
