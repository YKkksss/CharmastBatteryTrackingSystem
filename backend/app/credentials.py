import ctypes
import os
from ctypes import wintypes


CRED_TYPE_GENERIC = 1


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
    if os.name != "nt":
        raise OSError("Windows 凭据管理器不可用。")
    api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    credential_pointer = ctypes.POINTER(WindowsCredential)
    credential = credential_pointer()
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(credential_pointer)]
    api.CredReadW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    if not api.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(credential)):
        raise OSError("无法读取 Windows 普通凭据。")
    try:
        value = credential.contents
        password = ctypes.string_at(value.blob, value.blob_size).decode("utf-16-le").rstrip("\0")
        return value.user, password
    finally:
        api.CredFree(credential)
