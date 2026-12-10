import ctypes
import json
import logging
from contextlib import contextmanager
from ctypes import wintypes
from functools import lru_cache

from qcloud_cos import CosClientError, CosConfig, CosS3Client, CosServiceError
from requests.exceptions import RequestException
from urllib3.exceptions import HTTPError

from app.config import CosSettings


class WindowsCredential(ctypes.Structure):
    _fields_ = [
        ("flags", wintypes.DWORD),
        ("kind", wintypes.DWORD),
        ("target", wintypes.LPWSTR),
        ("description", wintypes.LPWSTR),
        ("last_written", wintypes.FILETIME),
        ("blob_size", wintypes.DWORD),
        ("blob", ctypes.c_void_p),
        ("persist", wintypes.DWORD),
        ("attribute_count", wintypes.DWORD),
        ("attributes", ctypes.c_void_p),
        ("target_alias", wintypes.LPWSTR),
        ("user", wintypes.LPWSTR),
    ]


def windows_credentials(target: str) -> tuple[str | None, str]:
    api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    credential = ctypes.POINTER(WindowsCredential)()
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(type(credential))]
    api.CredReadW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    if not api.CredReadW(target, 1, 0, ctypes.byref(credential)):
        raise OSError("无法读取 Windows COS 凭据。")
    try:
        value = credential.contents
        password = ctypes.string_at(value.blob, value.blob_size).decode("utf-16-le").rstrip("\0")
        return value.user, password
    finally:
        api.CredFree(credential)


def read_credentials(settings: CosSettings) -> tuple[str, str]:
    try:
        if settings.credential_file:
            credentials = json.loads(settings.credential_file.read_text(encoding="utf-8"))
            identifier, key = credentials["SecretId"], credentials["SecretKey"]
        else:
            identifier, key = windows_credentials(settings.credential_target)
        if not all(isinstance(value, str) and value.strip() and value == value.strip() for value in (identifier, key)):
            raise ValueError
        return identifier, key
    except (UnicodeError, OSError, KeyError, TypeError, ValueError):
        raise OSError("COS 凭据不可用。") from None


@lru_cache(maxsize=2)
def cos_client(settings: CosSettings) -> CosS3Client:
    secret_id, secret_key = read_credentials(settings)
    logging.getLogger("qcloud_cos").setLevel(logging.WARNING)
    logging.getLogger("qcloud_cos.cos_auth").disabled = True
    with cos_errors():
        return CosS3Client(CosConfig(
            Region=settings.region, Domain=settings.endpoint, Scheme="https", SecretId=secret_id,
            SecretKey=secret_key, Timeout=20, AllowRedirects=False, VerifySSL=True,
        ), retry=1)


@contextmanager
def cos_errors():
    try:
        yield
    except (CosClientError, CosServiceError, RequestException, HTTPError):
        raise OSError("COS 文件操作失败。") from None
