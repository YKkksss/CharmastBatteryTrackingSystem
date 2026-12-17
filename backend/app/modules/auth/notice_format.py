import re
from datetime import datetime, timedelta, timezone


ZONE = timezone(timedelta(hours=8))
SENSITIVE = re.compile(
    r"https?://|www\.|@|(?:token|password|passwd|secret|access[_ -]?key(?:id|secret)?|webhook|authorization|cookie|验证码|密码|密钥)\s*[:=：]"
    r"|bearer\s+|(?:^|[^\w])[a-f0-9]{32,}(?![\w])|(?:LTAI|AKID)[A-Za-z0-9]{12,}",
    re.IGNORECASE,
)


def safe_label(value):
    if value is None or isinstance(value, (list, dict, tuple)):
        return ""
    text = " ".join(str(value).split())
    if SENSITIVE.search(text):
        return "已隐藏"
    return text[:96]


def time_text(value):
    if value is None:
        return ""
    try:
        if isinstance(value, (int, float)):
            value = datetime.fromtimestamp(value, ZONE)
        elif isinstance(value, str):
            value = datetime.fromisoformat(value)
        if not isinstance(value, datetime):
            return ""
        if value.tzinfo is None:
            value = value.replace(tzinfo=ZONE)
        return value.astimezone(ZONE).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError, OSError):
        return ""


def details(module, description, impact, advice, *fields):
    lines = [("所属模块", module), ("情况说明", description), *fields,
             ("影响范围", impact), ("处理建议", advice)]
    return "\n".join(f"{label} · {value}" for label, value in lines if value is not None and value != "")
