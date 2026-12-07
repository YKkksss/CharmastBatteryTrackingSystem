import hashlib
import hmac
import re
import secrets


COOKIE_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
USERNAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9._-]{2,63}", re.ASCII | re.IGNORECASE)
PASSWORD_HASH = re.compile(r"scrypt-v1\$([0-9a-f]{32})\$([0-9a-f]{64})")
NEW_PASSWORD_MIN_LENGTH = 12
NEW_PASSWORD_MAX_LENGTH = 30


def normalize_username(value: str) -> str:
    username = value.strip()
    if not USERNAME_PATTERN.fullmatch(username):
        raise ValueError("用户名须为 3 至 64 位，以英文字母或数字开头，可包含点、下划线和连字符。")
    return username.lower()


def password_digest(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=3, dklen=32, maxmem=64 * 1024 * 1024)


def hash_password(password: str) -> str:
    if not NEW_PASSWORD_MIN_LENGTH <= len(password) <= NEW_PASSWORD_MAX_LENGTH or not password.strip():
        raise ValueError(f"密码须包含 {NEW_PASSWORD_MIN_LENGTH} 至 {NEW_PASSWORD_MAX_LENGTH} 个字符。")
    salt = secrets.token_bytes(16)
    return f"scrypt-v1${salt.hex()}${password_digest(password, salt).hex()}"


def verify_password(password: str, saved: str | None) -> bool:
    match = PASSWORD_HASH.fullmatch(saved or "")
    if match:
        salt = bytes.fromhex(match.group(1))
        expected = bytes.fromhex(match.group(2))
    else:
        salt = bytes(16)
        expected = bytes(32)
    matches = hmac.compare_digest(password_digest(password, salt), expected)
    return match is not None and matches


def cookie_digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("ascii")).digest()


def csrf_token(cookie: str, purpose: str, origin: str, expires_at: int) -> str:
    message = f"pbdmps:csrf:{purpose}:{origin}:{expires_at}".encode("ascii")
    signature = hmac.digest(cookie.encode("ascii"), message, "sha256").hex()
    return f"{expires_at}.{signature}"


def verify_csrf(token: str, cookie: str, purpose: str, origin: str, now: int, lifetime: int) -> bool:
    timestamp, separator, signature = token.partition(".")
    if not separator or not timestamp.isascii() or not timestamp.isdecimal() or len(timestamp) > 12:
        return False
    expires_at = int(timestamp)
    if not now < expires_at <= now + lifetime or not re.fullmatch(r"[0-9a-f]{64}", signature):
        return False
    return hmac.compare_digest(token, csrf_token(cookie, purpose, origin, expires_at))
