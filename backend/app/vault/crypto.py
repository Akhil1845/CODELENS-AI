"""Authenticated encryption (AES-256-GCM) and masking utilities for the Credential Vault."""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from shared.exceptions import SecurityBoundaryError

_ENVELOPE_VERSION = "v1"
_NONCE_BYTES = 12
_HKDF_SALT = b"codelens-vault-master-v1"
_HKDF_INFO = b"codelens-vault-aes256gcm"


def _derive_aes_key(master_key: str) -> bytes:
    if not master_key:
        raise SecurityBoundaryError("Vault master key is not configured.")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_HKDF_SALT,
        info=_HKDF_INFO,
    )
    return hkdf.derive(master_key.encode("utf-8"))


def encrypt_secret(plaintext: str, *, master_key: str, aad: str) -> str:
    """Encrypt a secret using AES-256-GCM with associated authenticated data."""
    if not plaintext:
        raise SecurityBoundaryError("Secret value cannot be empty.")
    key = _derive_aes_key(master_key)
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), aad.encode("utf-8"))
    nonce_b64 = base64.urlsafe_b64encode(nonce).decode("ascii")
    ct_b64 = base64.urlsafe_b64encode(ciphertext).decode("ascii")
    return f"{_ENVELOPE_VERSION}:{nonce_b64}:{ct_b64}"


def decrypt_secret(envelope: str, *, master_key: str, aad: str) -> str:
    """Decrypt and authenticate an AES-256-GCM encrypted secret envelope."""
    try:
        version, nonce_b64, ct_b64 = envelope.split(":", 2)
        if version != _ENVELOPE_VERSION:
            raise SecurityBoundaryError("Unsupported vault encryption envelope version.")
        nonce = base64.urlsafe_b64decode(nonce_b64.encode("ascii"))
        ciphertext = base64.urlsafe_b64decode(ct_b64.encode("ascii"))
        key = _derive_aes_key(master_key)
        plaintext_bytes = AESGCM(key).decrypt(nonce, ciphertext, aad.encode("utf-8"))
        return plaintext_bytes.decode("utf-8")
    except SecurityBoundaryError:
        raise
    except (ValueError, InvalidTag, UnicodeDecodeError) as exc:
        raise SecurityBoundaryError("Vault credential failed integrity verification.") from exc


def decrypt_with_key_ring(
    envelope: str,
    *,
    key_version: int,
    active_version: int,
    active_master_key: str,
    previous_keys: dict[int, str] | None = None,
    aad: str,
) -> str:
    """Decrypt a versioned envelope using active or retained previous master keys."""
    if key_version == active_version:
        candidate_key = active_master_key
    else:
        candidate_key = (previous_keys or {}).get(key_version) or active_master_key
    if not candidate_key:
        raise SecurityBoundaryError(
            f"No decryption key configured for vault key version {key_version}."
        )
    return decrypt_secret(envelope, master_key=candidate_key, aad=aad)


def mask_secret(plaintext: str) -> str:
    """Return a non-reversible masked representation of a secret."""
    length = len(plaintext)
    if length <= 8:
        return "*" * max(4, length)
    return f"{plaintext[:4]}{'*' * min(8, length - 8)}{plaintext[-4:]}"


def fingerprint_secret(plaintext: str) -> str:
    """Return a deterministic SHA-256 fingerprint without storing plaintext."""
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()
