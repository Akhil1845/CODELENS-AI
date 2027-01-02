"""Tests for .env secret encryption (Windows DPAPI and AES-256-GCM)."""

from __future__ import annotations

import sys

import pytest

from backend.app.core.config import Settings
from backend.app.core.env_crypto import (
    AES_PREFIX,
    DPAPI_PREFIX,
    decrypt_env_value,
    encrypt_env_value_aes,
    encrypt_env_value_dpapi,
)
from shared.exceptions import SecurityBoundaryError


def test_aes_env_secret_roundtrip_and_aad_binding() -> None:
    master_key = "a-very-strong-test-vault-master-key-32+"
    encrypted = encrypt_env_value_aes(
        "super-secret-smtp-pass", master_key=master_key, key_name="MAIL_PASSWORD"
    )
    assert encrypted.startswith(AES_PREFIX)
    assert "super-secret-smtp-pass" not in encrypted

    decrypted = decrypt_env_value(encrypted, master_key=master_key, key_name="MAIL_PASSWORD")
    assert decrypted == "super-secret-smtp-pass"

    with pytest.raises(SecurityBoundaryError):
        decrypt_env_value(encrypted, master_key=master_key, key_name="OPENAI_API_KEY")


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_dpapi_env_secret_roundtrip_and_settings_integration() -> None:
    expected_mail = "dpapi-mail-secret"  # noqa: S105
    expected_api = "sk-dpapi-test-key"
    encrypted_mail = encrypt_env_value_dpapi(expected_mail)
    encrypted_api = encrypt_env_value_dpapi(expected_api)
    assert encrypted_mail.startswith(DPAPI_PREFIX)
    assert expected_mail not in encrypted_mail

    settings = Settings(
        _env_file=None,
        mail_password=encrypted_mail,
        openai_api_key=encrypted_api,
    )
    assert settings.mail_password == expected_mail
    assert settings.openai_api_key == expected_api
