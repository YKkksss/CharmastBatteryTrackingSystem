import json
import os
from dataclasses import asdict, dataclass
from uuid import UUID

from alibabacloud_alimt20181012.client import Client
from alibabacloud_alimt20181012.models import GetBatchTranslateRequest, TranslateGeneralRequest
from alibabacloud_tea_openapi.models import Config
from alibabacloud_tea_util.models import RuntimeOptions

from app.config import (
    PUBLICATION_LOCALES, AliyunMTSettings, ConfigurationError, load_environment, read_aliyun_mt_settings,
)
from app.credentials import windows_credentials


MAX_SOURCE_LENGTH = 5_000
PROVIDER_FAILURES = {
    "10001": "timeout",
    "10005": "unsupported_language_pair",
    "10007": "provider_translation_failed",
    "10008": "text_limit",
    "10009": "access_denied",
    "10010": "service_not_enabled",
    "10013": "service_unavailable_or_overdue",
    "10033": "provider_language_code",
    "Forbidden": "access_denied",
    "Forbidden.RAM": "access_denied",
    "Forbidden.AccessDenied": "access_denied",
    "InvalidAccessKeyId.NotFound": "invalid_credentials",
    "InvalidAccessKeyId": "invalid_credentials",
    "SignatureDoesNotMatch": "invalid_credentials",
    "Throttling": "rate_limited",
    "Throttling.User": "rate_limited",
    "Throttling.Api": "rate_limited",
}


@dataclass(frozen=True, slots=True)
class Translation:
    text: str
    request_id: str | None


class AliyunMTError(RuntimeError):
    def __init__(self, code: str, request_id: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.request_id = request_id


def read_credentials(settings: AliyunMTSettings) -> tuple[str, str]:
    try:
        if settings.credential_file is not None:
            credentials = json.loads(settings.credential_file.read_text(encoding="utf-8"))
            identifier, secret = credentials["AccessKeyId"], credentials["AccessKeySecret"]
        elif os.name == "nt":
            identifier, secret = windows_credentials(settings.credential_target)
        else:
            raise OSError
        if not all(isinstance(value, str) and value and value.strip() == value for value in (identifier, secret)):
            raise ValueError
        return identifier, secret
    except (OSError, ValueError, KeyError, TypeError):
        raise AliyunMTError("credentials_unavailable") from None


def safe_request_id(value: object) -> str | None:
    if isinstance(value, str):
        try:
            return str(UUID(value))
        except ValueError:
            pass
    return None


def language_code(source: str) -> str:
    return {"zh-CN": "zh", "hr": "hbs"}.get(source, source)


def provider_client(settings: AliyunMTSettings) -> Client:
    identifier, secret = read_credentials(settings)
    return Client(Config(access_key_id=identifier, access_key_secret=secret, region_id=settings.region,
                         endpoint=settings.endpoint, protocol="HTTPS"))


def provider_error(error: Exception) -> AliyunMTError:
    if isinstance(error, AliyunMTError):
        return error
    code = str(getattr(error, "code", ""))
    data = getattr(error, "data", None)
    request_id = safe_request_id(data.get("RequestId")) if isinstance(data, dict) else None
    fallback = "timeout" if "timeout" in type(error).__name__.lower() else "request_failed"
    return AliyunMTError(PROVIDER_FAILURES.get(code, fallback), request_id)


def translate(text: str, source: str, target: str, settings: AliyunMTSettings) -> Translation:
    if source not in PUBLICATION_LOCALES or target not in PUBLICATION_LOCALES or source == target:
        raise AliyunMTError("invalid_language_pair")
    if not text.strip() or len(text) > MAX_SOURCE_LENGTH:
        raise AliyunMTError("invalid_text")
    request = TranslateGeneralRequest(
        source_language=language_code(source), target_language=language_code(target),
        source_text=text, format_type="text", scene="general",
    )
    runtime = RuntimeOptions(connect_timeout=5_000, read_timeout=10_000, autoretry=False)
    try:
        response = provider_client(settings).translate_general_with_options(request, runtime)
    except Exception as error:
        raise provider_error(error) from None
    body = response.body
    if body is None:
        raise AliyunMTError("invalid_response")
    request_id = safe_request_id(body.request_id)
    if str(body.code) != "200":
        raise AliyunMTError(PROVIDER_FAILURES.get(str(body.code), "service_error"), request_id)
    translated = body.data.translated if body.data else None
    if not isinstance(translated, str) or not translated.strip():
        raise AliyunMTError("invalid_response", request_id)
    return Translation(translated, request_id)


def translate_batch(texts: list[str], source: str, target: str, settings: AliyunMTSettings) -> list[str | AliyunMTError]:
    if source not in PUBLICATION_LOCALES or target not in PUBLICATION_LOCALES or source == target:
        raise AliyunMTError("invalid_language_pair")
    request = GetBatchTranslateRequest(
        source_language=language_code(source), target_language=language_code(target),
        source_text=json.dumps(dict(enumerate(texts)), ensure_ascii=False), api_type="translate_standard",
        format_type="text", scene="general",
    )
    runtime = RuntimeOptions(connect_timeout=5_000, read_timeout=10_000, autoretry=False)
    try:
        response = provider_client(settings).get_batch_translate_with_options(request, runtime)
    except Exception as error:
        raise provider_error(error) from None
    body = response.body
    if body is None or not isinstance(body.translated_list, list):
        raise AliyunMTError(PROVIDER_FAILURES.get(str(getattr(body, "code", "")), "invalid_response"))
    rows = {str(item.get("index")): item for item in body.translated_list if isinstance(item, dict)}
    result: list[str | AliyunMTError] = []
    for index in range(len(texts)):
        item = rows.get(str(index), {})
        code = str(item.get("code"))
        value = item.get("translated")
        if code == "200" and isinstance(value, str) and value.strip():
            result.append(value)
        else:
            result.append(AliyunMTError(PROVIDER_FAILURES.get(code, "invalid_response")))
    return result


def main() -> int:
    try:
        settings = read_aliyun_mt_settings(load_environment())
        result = translate("请在使用前阅读安全说明。", "zh-CN", "en", settings)
    except ConfigurationError as error:
        print(str(error))
        return 1
    except AliyunMTError as error:
        print(json.dumps({"status": "failed", "code": error.code, "request_id": error.request_id}))
        return 1
    print(json.dumps({"status": "ok", **asdict(result)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
