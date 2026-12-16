import pytest

from app.config import AliyunMTSettings
from app.modules.translation import translate_worker
from app.modules.translation.aliyun_mt import Translation
from app.modules.translation.battery_terms import normalize_terms


@pytest.mark.parametrize("locale,wrong,expected", [
    ("de", "Nenn kapazität", "Nennkapazität"),
    ("et", "nimivõimsus", "nimimahtuvus"),
    ("hr", "Ocijenjeni kapacitet", "Nazivni kapacitet"),
    ("lv", "nominālā jauda", "nominālā ietilpība"),
])
def test_rated_capacity_preserves_identity_and_units(monkeypatch, locale, wrong, expected):
    def provider(text, *args):
        return Translation(text.replace("Rated capacity", wrong), None)

    monkeypatch.setattr(translate_worker, "translate", provider)
    request = translate_worker.TranslationRequests(AliyunMTSettings(), "en", locale)
    actual = translate_worker.translate_items({"x": "AB-3 Rated capacity: 5000 mAh"}, ["AB-3"], request)
    assert actual == {"x": f"AB-3 {expected}: 5000 mAh"}


def test_limit_corrections_to_unambiguous_sources():
    assert normalize_terms("et", "en", "Aku nimimahtuvus", "Battery rating") == "Battery rated capacity"
    assert normalize_terms("et", "en", "Aku nimivõimsus", "Battery rating") == "Battery rating"
    assert normalize_terms("et", "en", "Nimimahtuvus ja pinge", "Battery rating") == "Battery rating"
    assert normalize_terms("en", "et", "Rated power", "nimivõimsus") == "nimivõimsus"
    assert normalize_terms("zh-CN", "et", "额定功率与额定容量", "nimivõimsus") == "nimivõimsus"
    assert normalize_terms("en", "da", "Battery safety", "Batterisikkerhed:") == "Batterisikkerhed"
    assert normalize_terms("zh-CN", "de", "电池安全", "Batteries icherheit") == "Batteriesicherheit"
    assert normalize_terms("en", "de", "Battery safety guide", "Leitfaden") == "Leitfaden"
    assert normalize_terms("en", "et", "Rated capacity", "nimivõimsus / nimivõimsus") == "nimivõimsus / nimivõimsus"
