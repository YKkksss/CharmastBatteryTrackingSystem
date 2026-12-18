import re
from collections.abc import Mapping, Set


TITLE_FIELDS = {
    "battery_model": "model",
    "batch_code": "batch_code",
    "brand_name": "brand_name",
    "factory_model": "factory_model",
    "product_name": "product_name",
    "color": "color",
    "manufacture_month": "manufacture_month",
}
TITLE_TOKEN = re.compile(r"\{\{([^{}]*)\}\}")


def validate_scan_title(text: str) -> str:
    for token in TITLE_TOKEN.finditer(text):
        if token[1].strip() not in TITLE_FIELDS:
            raise ValueError(f"标题包含未支持的字段 {token[0]}。")
    return text


def scan_title_has_fields(text: str) -> bool:
    return any(token[1].strip() in TITLE_FIELDS for token in TITLE_TOKEN.finditer(text))


def render_scan_title(text: str, values: Mapping[str, str], hidden: Set[str]) -> str:
    def replace_token(token: re.Match[str]) -> str:
        key = TITLE_FIELDS.get(token[1].strip())
        if key is None:
            return token[0]
        if key == "factory_model" or key in hidden:
            return "—"
        return (values.get(key) or "").strip() or "—"

    return TITLE_TOKEN.sub(replace_token, text)
