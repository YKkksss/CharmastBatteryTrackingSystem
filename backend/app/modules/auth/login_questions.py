from base64 import b64decode, b64encode
from secrets import choice, randbelow, token_urlsafe
from typing import Literal

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from pydantic import BaseModel, ConfigDict, Field

from app.errors import ApiError
from app.modules.auth.security import cookie_digest


class QuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purpose: Literal["password", "email", "register", "reset"]


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$", repr=False)
    answer: int = Field(strict=True, ge=0, le=999, repr=False)


def password_key_pair() -> tuple[bytes, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_numbers().private_value.to_bytes(32)
    public = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return private, b64encode(public).decode()


async def issue_question(connection, browser: str, purpose: str, source: str) -> dict:
    limit = await connection.execute("""
        INSERT INTO public.auth_login_limits (bucket, window_start, attempts)
        VALUES (%s, date_trunc('minute', now()), 1)
        ON CONFLICT (bucket, window_start) DO UPDATE SET attempts = auth_login_limits.attempts + 1
        WHERE auth_login_limits.attempts < 45 RETURNING attempts
    """, ("question:" + cookie_digest(source).hex(),))
    row = await limit.fetchone()
    if not row:
        raise ApiError(429, "RATE_LIMITED", "验证请求过于频繁，请稍后再试。")
    if row[0] == 1:
        await connection.execute("DELETE FROM public.login_questions WHERE expires_at <= now()")
        await connection.execute("DELETE FROM public.auth_login_limits WHERE bucket LIKE 'question:%' AND window_start < now() - interval '1 hour'")
    left, right = randbelow(8) + 2, randbelow(8) + 2
    op = choice(["+", "×"])
    if op == "+":
        left += 10
    token = token_urlsafe(32)
    result = {"question": token, "left": left, "right": right, "operator": op}
    private = None
    if purpose == "password":
        private, result["public_key"] = password_key_pair()
    await connection.execute("""
        INSERT INTO public.login_questions (token_digest, browser_digest, purpose, answer, private_key)
        VALUES (%s, %s, %s, %s, %s)
    """, (cookie_digest(token), cookie_digest(browser), purpose, left + right if op == "+" else left * right, private))
    return result


async def consume_question(connection, browser: str, purpose: str, body: Answer) -> bytes | None:
    result = await connection.execute("""
        DELETE FROM public.login_questions WHERE token_digest = %s AND browser_digest = %s
          AND purpose = %s AND expires_at > clock_timestamp() RETURNING answer, private_key
    """, (cookie_digest(body.question), cookie_digest(browser), purpose))
    row = await result.fetchone()
    await connection.commit()
    if not row or row[0] != body.answer:
        raise ApiError(400, "QUESTION_INVALID", "计算结果错误或题目已过期，请重新验证。")
    return row[1]


def decrypt_password(private: bytes, token: str, sealed: str) -> str:
    try:
        raw = b64decode(sealed, validate=True)
        key = ec.derive_private_key(int.from_bytes(private), ec.SECP256R1())
        peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw[:65])
        shared = key.exchange(ec.ECDH(), peer)
        secret = HKDF(hashes.SHA256(), 32, token.encode(), b"pbdmps/password").derive(shared)
        password = AESGCM(secret).decrypt(raw[65:77], raw[77:], token.encode()).decode()
        if 1 <= len(password) <= 1024:
            return password
    except (InvalidTag, ValueError):
        pass
    raise ApiError(400, "INVALID_PASSWORD_ENVELOPE", "登录信息已失效，请重新验证。")
