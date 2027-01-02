"""Transparent encryption/decryption for sensitive .env configuration values.

Supports two prefixes:
- ``dpapi:<base64>``: Windows DPAPI (CryptProtectData / CryptUnprotectData), bound to
  the current Windows user account with no master key stored in ``.env``.
- ``enc:v1:<nonce>:<ciphertext>``: Cross-platform AES-256-GCM envelope using
  ``VAULT_MASTER_KEY`` (ideal when ``VAULT_MASTER_KEY`` is injected outside ``.env``).
"""

from __future__ import annotations

import base64
import ctypes
import sys
from ctypes import wintypes

DPAPI_PREFIX = "dpapi:"
AES_PREFIX = "enc:"


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _dpapi_protect(plaintext: str) -> str:
    if sys.platform != "win32":
        raise RuntimeError("DPAPI encryption is only supported on Windows.")
    raw = plaintext.encode("utf-8")
    buf = (ctypes.c_ubyte * len(raw))(*raw)
    in_blob = _DataBlob(len(raw), buf)
    out_blob = _DataBlob()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "CodeLensEnvSecret",
        None,
        None,
        None,
        0x1,  # CRYPTPROTECT_UI_FORBIDDEN
        ctypes.byref(out_blob),
    ):
        raise OSError("Windows DPAPI CryptProtectData failed.")
    try:
        encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return DPAPI_PREFIX + base64.b64encode(encrypted).decode("ascii")
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(token: str) -> str:
    if sys.platform != "win32":
        raise ValueError("Cannot decrypt dpapi: secret on non-Windows host; use enc:v1: instead.")
    raw = base64.b64decode(token[len(DPAPI_PREFIX) :].encode("ascii"))
    buf = (ctypes.c_ubyte * len(raw))(*raw)
    in_blob = _DataBlob(len(raw), buf)
    out_blob = _DataBlob()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0x1,  # CRYPTPROTECT_UI_FORBIDDEN
        ctypes.byref(out_blob),
    ):
        raise ValueError("Windows DPAPI CryptUnprotectData failed for encrypted .env secret.")
    try:
        decrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return decrypted.decode("utf-8")
    finally:
        kernel32.LocalFree(out_blob.pbData)


def encrypt_env_value_dpapi(plaintext: str) -> str:
    """Encrypt a plaintext secret using Windows DPAPI (no master key in .env)."""
    if not plaintext:
        raise ValueError("Secret value cannot be empty.")
    return _dpapi_protect(plaintext)


def encrypt_env_value_aes(plaintext: str, *, master_key: str, key_name: str) -> str:
    """Encrypt a plaintext secret using AES-256-GCM bound to key_name."""
    from backend.app.vault.crypto import encrypt_secret

    return AES_PREFIX + encrypt_secret(plaintext, master_key=master_key, aad=f"env:{key_name}")


def decrypt_env_value(value: str, *, master_key: str, key_name: str) -> str:
    """Decrypt dpapi: or enc:v1: configuration values, or return plaintext unchanged."""
    if not value:
        return value
    if value.startswith(DPAPI_PREFIX):
        return _dpapi_unprotect(value)
    if value.startswith(AES_PREFIX):
        from backend.app.vault.crypto import decrypt_secret

        return decrypt_secret(value[len(AES_PREFIX) :], master_key=master_key, aad=f"env:{key_name}")
    return value
