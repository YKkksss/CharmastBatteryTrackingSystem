from base64 import b64decode, b64encode
from secrets import token_bytes

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


async def solve_question(client, purpose, headers=None, base=""):
    response = await client.post(base + "/api/v1/auth/question", headers=headers, json={"purpose": purpose})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    left, right = data["left"], data["right"]
    return {"question": data["question"], "answer": left + right if data["operator"] == "+" else left * right}, data.get("public_key")


async def encrypted_credentials(client, credentials, headers=None, base=""):
    answer, public = await solve_question(client, "password", headers, base)
    sealed = seal_password(credentials["password"], answer["question"], public)
    return {**answer, "username":credentials["username"], "encrypted_password": sealed}


def seal_password(password, challenge, public):
    token = challenge.encode()
    key = ec.generate_private_key(ec.SECP256R1())
    peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64decode(public))
    secret = HKDF(hashes.SHA256(), 32, token, b"pbdmps/password").derive(key.exchange(ec.ECDH(), peer))
    iv = token_bytes(12)
    encrypted = AESGCM(secret).encrypt(iv, password.encode(), token)
    raw = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint) + iv + encrypted
    return b64encode(raw).decode()


async def password_login(client, *, json, headers=None, base=""):
    body = await encrypted_credentials(client, json, headers, base)
    return await client.post(base + "/api/v1/auth/login", headers=headers, json=body)
