import json
from types import SimpleNamespace

import pytest

from app.config import AliyunMTSettings, ConfigurationError, read_aliyun_mt_settings
from app.modules.translation import aliyun_mt


def test_translate_uses_official_https_endpoint_and_chinese_language_mapping(monkeypatch):
    def client(config):
        assert config.endpoint == "mt.cn-hangzhou.aliyuncs.com"
        assert config.protocol == "HTTPS"

        def translate(request, runtime):
            assert request.source_language == "zh"
            assert request.target_language == "en"
            assert request.source_text == "示例"
            assert (request.format_type, request.scene) == ("text", "general")
            assert (runtime.connect_timeout, runtime.read_timeout, runtime.autoretry) == (5_000, 10_000, False)
            return SimpleNamespace(body=SimpleNamespace(
                code=200, request_id="64D65A7C-5526-40D1-9E0E-425D4AB10FA6", data=SimpleNamespace(translated="Example"),
            ))

        return SimpleNamespace(translate_general_with_options=translate)

    monkeypatch.setattr(aliyun_mt, "read_credentials", lambda settings: ("fake-id", "fake-secret"))
    monkeypatch.setattr(aliyun_mt, "Client", client)
    result = aliyun_mt.translate("示例", "zh-CN", "en", AliyunMTSettings())
    assert result == aliyun_mt.Translation("Example", "64d65a7c-5526-40d1-9e0e-425d4ab10fa6")


@pytest.mark.parametrize(("text", "source", "target", "code"), [
    ("示例", "zh", "en", "invalid_language_pair"),
    ("示例", "zh-CN", "zh-CN", "invalid_language_pair"),
    ("   ", "en", "zh-CN", "invalid_text"),
    ("x" * 5_001, "en", "de", "invalid_text"),
])
def test_rejects_invalid_input_before_reading_credentials(monkeypatch, text, source, target, code):
    monkeypatch.setattr(aliyun_mt, "read_credentials", lambda settings: pytest.fail("校验输入前读取了凭据"))
    with pytest.raises(aliyun_mt.AliyunMTError, match=code):
        aliyun_mt.translate(text, source, target, AliyunMTSettings())


def test_file_credentials_and_region_configuration(tmp_path):
    file = tmp_path / "credentials.json"
    file.write_text(json.dumps({"AccessKeyId": "dummy-id", "AccessKeySecret": "dummy-secret"}), encoding="utf-8")
    settings = read_aliyun_mt_settings({
        "PBDMPS_ALIYUN_MT_CREDENTIAL_FILE": str(file), "PBDMPS_ALIYUN_MT_REGION": "ap-southeast-1",
    })
    assert settings.endpoint == "mt.ap-southeast-1.aliyuncs.com"
    assert aliyun_mt.read_credentials(settings) == ("dummy-id", "dummy-secret")
    file.write_text(json.dumps({"AccessKeyId": "dummy-id"}), encoding="utf-8")
    with pytest.raises(aliyun_mt.AliyunMTError, match="credentials_unavailable"):
        aliyun_mt.read_credentials(settings)
    with pytest.raises(ConfigurationError):
        read_aliyun_mt_settings({"PBDMPS_ALIYUN_MT_REGION": "invalid"})


def test_maps_service_failures_without_returning_provider_messages(monkeypatch):
    monkeypatch.setattr(aliyun_mt, "read_credentials", lambda settings: ("dummy-id", "dummy-secret"))
    client = SimpleNamespace(translate_general_with_options=lambda request, runtime: SimpleNamespace(
        body=SimpleNamespace(code=10005, request_id="dummy-secret", message="dummy-secret", data=None),
    ))
    monkeypatch.setattr(aliyun_mt, "Client", lambda config: client)
    with pytest.raises(aliyun_mt.AliyunMTError, match="unsupported_language_pair") as captured:
        aliyun_mt.translate("Example", "en", "ga", AliyunMTSettings())
    assert captured.value.request_id is None

    class ServiceError(RuntimeError):
        code = "Forbidden.RAM"
        data = {"RequestId": "dummy-secret"}

    def fail(config):
        raise ServiceError("dummy-secret")

    monkeypatch.setattr(aliyun_mt, "Client", fail)
    with pytest.raises(aliyun_mt.AliyunMTError, match="access_denied") as captured:
        aliyun_mt.translate("Example", "en", "ga", AliyunMTSettings())
    assert captured.value.__suppress_context__
    assert captured.value.request_id is None
