"""Encrypt sensitive .env values in place using Windows DPAPI or AES-256-GCM.

Usage:
  # Interactive prompt for a single key (never echoes secret or saves to shell history):
  python scripts/encrypt_env_secret.py --key MAIL_PASSWORD

  # Encrypt any existing plaintext secrets in .env (MAIL_PASSWORD, API keys, GITHUB_TOKEN):
  python scripts/encrypt_env_secret.py --encrypt-existing-env

  # Use cross-platform AES-256-GCM (enc:v1:...) instead of Windows DPAPI:
  python scripts/encrypt_env_secret.py --key OPENAI_API_KEY --aes
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.core.env_crypto import (  # noqa: E402
    AES_PREFIX,
    DPAPI_PREFIX,
    encrypt_env_value_aes,
    encrypt_env_value_dpapi,
)

DEFAULT_SECRET_KEYS = (
    "MAIL_PASSWORD",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GITHUB_TOKEN",
)


def _encrypt_value(plaintext: str, *, key_name: str, use_aes: bool, master_key: str) -> str:
    if use_aes or sys.platform != "win32":
        if len(master_key) < 32:
            raise SystemExit(
                "VAULT_MASTER_KEY (>=32 chars) must be set in environment or .env for --aes mode."
            )
        return encrypt_env_value_aes(plaintext, master_key=master_key, key_name=key_name)
    return encrypt_env_value_dpapi(plaintext)


def _update_env_file(env_path: Path, updates: dict[str, str]) -> None:
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    remaining = dict(updates)
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        k, _ = line.split("=", 1)
        k_clean = k.strip()
        if k_clean in remaining:
            new_lines.append(f"{k_clean}={remaining.pop(k_clean)}")
        else:
            new_lines.append(line)
    for k_clean, val in remaining.items():
        new_lines.append(f"{k_clean}={val}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Encrypt sensitive .env secrets safely.")
    parser.add_argument("--env-file", default=".env", help="Path to .env file (default: .env)")
    parser.add_argument("--key", help="Single env key name to prompt for and encrypt")
    parser.add_argument(
        "--encrypt-existing-env",
        action="store_true",
        help="Encrypt existing plaintext MAIL_PASSWORD and API keys in .env",
    )
    parser.add_argument(
        "--aes",
        action="store_true",
        help="Use AES-256-GCM (enc:v1:...) instead of Windows DPAPI",
    )
    args = parser.parse_args()

    env_path = Path(args.env_file)
    master_key = os.environ.get("VAULT_MASTER_KEY", "")
    if not master_key and env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("VAULT_MASTER_KEY="):
                master_key = line.split("=", 1)[1].strip()
                break

    if args.key:
        secret_val = getpass.getpass(f"Enter plaintext value for {args.key} (input hidden): ")
        if not secret_val:
            raise SystemExit("Aborted: empty value.")
        encrypted = _encrypt_value(
            secret_val, key_name=args.key, use_aes=args.aes, master_key=master_key
        )
        _update_env_file(env_path, {args.key: encrypted})
        mode = "AES-256-GCM" if (args.aes or sys.platform != "win32") else "Windows DPAPI"
        print(f"Encrypted {args.key} in {env_path} using {mode}.")
        return 0

    if args.encrypt_existing_env:
        if not env_path.exists():
            raise SystemExit(f"{env_path} not found.")
        updates: dict[str, str] = {}
        for line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k_clean = k.strip()
            v_clean = v.strip()
            if (
                k_clean in DEFAULT_SECRET_KEYS
                and v_clean
                and not v_clean.startswith((DPAPI_PREFIX, AES_PREFIX))
            ):
                updates[k_clean] = _encrypt_value(
                    v_clean, key_name=k_clean, use_aes=args.aes, master_key=master_key
                )
        if not updates:
            print("No plaintext target secrets found in .env (already encrypted or empty).")
            return 0
        _update_env_file(env_path, updates)
        mode = "AES-256-GCM" if (args.aes or sys.platform != "win32") else "Windows DPAPI"
        print(f"Encrypted {len(updates)} key(s) in {env_path} using {mode}: {', '.join(updates)}")
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
