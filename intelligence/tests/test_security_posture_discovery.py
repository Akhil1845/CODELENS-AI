"""Tests for Phase D security posture discovery, Phase C auth compatibility, and E2E privacy."""

from __future__ import annotations

import json
from pathlib import Path

from intelligence.discovery.auth.detector import discover_auth_architecture
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus


def _sf(rel_path: str, content: str, *, language: str = "python") -> ScannedFile:
    fname = rel_path.rsplit("/", 1)[-1]
    ext = f".{fname.rsplit('.', 1)[-1].lower()}" if "." in fname else ""
    return ScannedFile(
        relative_path=rel_path,
        absolute_path=Path(rel_path),
        filename=fname,
        extension=ext,
        language=language,
        category="code",
        size_bytes=len(content.encode("utf-8")),
        line_count=max(1, len(content.splitlines())),
        content=content,
        is_readable=True,
        scan_status="scanned",
    )


def _dep(name: str, ecosystem: str = "python") -> DeclaredDependency:
    return DeclaredDependency(
        name=name,
        version=None,
        normalized_name=name.lower().replace("_", "-"),
        ecosystem=ecosystem,
        manifest_file="requirements.txt" if ecosystem == "python" else "package.json",
        line_number=1,
        raw_declaration=name,
    )


def test_python_security_posture_and_secret_safety() -> None:
    origin_sentinel = "https://internal-admin-7788.example.local"
    hash_sentinel = "HASH_SAMPLE_VAL_998811"
    py_file = _sf(
        "app/security.py",
        f"""
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from flask_wtf.csrf import CSRFProtect
from slowapi import Limiter
import bcrypt
from argon2 import PasswordHasher
from hashlib import scrypt, pbkdf2_hmac

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["{origin_sentinel}", "https://app.example.com"],
    allow_credentials=True,
)
csrf = CSRFProtect()
limiter = Limiter(key_func=lambda r: "x")
ph = PasswordHasher()

def make_hash(val: bytes, salt: bytes):
    h1 = bcrypt.hashpw(val, salt)
    h2 = scrypt(val, salt=salt, n=16, r=8, p=1)
    h3 = pbkdf2_hmac("sha256", val, salt, 1000)
    return h1, h2, h3, "{hash_sentinel}"

def set_session(response: Response):
    response.set_cookie("sid", "abc", secure=True, httponly=True, samesite="strict")
""",
    )
    django_settings = _sf(
        "config/settings.py",
        "SESSION_COOKIE_SECURE = True\nSESSION_COOKIE_HTTPONLY = True\n",
    )

    matches = discover_auth_architecture([py_file, django_settings], [])
    by_name = {m.name: m for m in matches}

    cors = by_name["CORS Middleware"]
    assert cors.category == "security_posture"
    assert cors.status == EvidenceStatus.SOURCE_CONFIRMED
    cors_det = cors.evidence[0].details
    assert cors_det["static_origin_count"] == 2
    assert cors_det["allow_credentials"] is True
    assert cors_det["security_verified"] is False
    assert cors_det["runtime_verified"] is False

    assert by_name["CSRF Protection"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Rate Limiting"].status == EvidenceStatus.SOURCE_CONFIRMED

    crypto = by_name["Password Hashing & Cryptography"]
    assert crypto.category == "cryptography"
    assert crypto.status == EvidenceStatus.SOURCE_CONFIRMED
    assert set(crypto.evidence[0].details["algorithms"]) == {"argon2", "bcrypt", "pbkdf2", "scrypt"}
    assert crypto.evidence[0].details["security_verified"] is False

    cookies = by_name["Cookie & Session Security Posture"]
    assert cookies.status == EvidenceStatus.SOURCE_CONFIRMED
    assert cookies.evidence[0].details["secure_configured"] is True
    assert cookies.evidence[0].details["httponly_configured"] is True
    assert cookies.evidence[0].details["samesite"] == "strict"
    assert set(cookies.evidence[0].details["settings_keys"]) == {
        "SESSION_COOKIE_HTTPONLY",
        "SESSION_COOKIE_SECURE",
    }

    serialized = json.dumps([m.model_dump(mode="json") for m in matches])
    assert origin_sentinel not in serialized
    assert hash_sentinel not in serialized
    assert all(ev.snippet is None for m in matches for ev in m.evidence)


def test_django_settings_only_and_js_cookie_flags_keep_honest_statuses() -> None:
    django_only = _sf("settings.py", "SESSION_COOKIE_SECURE = True\n")
    js_cookie = _sf(
        "src/session.ts",
        "export const cookieConfig = { httpOnly: true, secure: true, sameSite: 'lax' };\n",
        language="typescript",
    )
    dj_matches = discover_auth_architecture([django_only], [])
    assert dj_matches[0].status == EvidenceStatus.CONFIGURATION_CONFIRMED

    js_matches = discover_auth_architecture([js_cookie], [])
    assert js_matches[0].status == EvidenceStatus.INFERRED


def test_jsts_security_posture_and_false_positive_guards() -> None:
    nestjs = _sf(
        "src/main.ts",
        """
import { NestFactory } from '@nestjs/core';
import { ThrottlerGuard } from '@nestjs/throttler';
import cors from 'cors';
import rateLimit from 'express-rate-limit';
import bcrypt from 'bcryptjs';

async function bootstrap() {
  const app = await NestFactory.create({});
  app.enableCors();
  app.use(cors());
  app.use(rateLimit({ windowMs: 1000, max: 10 }));
  await bcrypt.hash('x', 10);
}
export class G extends ThrottlerGuard {}
""",
        language="typescript",
    )
    # Ordinary code without NestJS/RBAC/crypto imports must not trigger false positives.
    false_pos = _sf(
        "app/unrelated.py",
        """
import hashlib

def checksum(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()

class CustomCfg:
    permission_classes = ["none"]
""",
    )
    js_false_pos = _sf(
        "src/other.ts",
        "function Roles() { return 1; }\nconst app = { enableCors() {} };\napp.enableCors();\n",
        language="typescript",
    )
    matches = discover_auth_architecture([nestjs, false_pos, js_false_pos], [])
    by_name = {m.name: m for m in matches}
    assert by_name["CORS Middleware"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Rate Limiting"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Password Hashing & Cryptography"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert "RBAC & Permission Authorization" not in by_name

    # Isolated false-positive files must yield zero matches.
    assert discover_auth_architecture([false_pos, js_false_pos], []) == []


def test_phase_c_auth_compatibility_and_manifest_only_status() -> None:
    py_auth = _sf(
        "app/auth.py",
        """
import jwt
from fastapi.security import OAuth2PasswordBearer

oauth2 = OAuth2PasswordBearer(tokenUrl="token")

def decode_tok(tok: str):
    return jwt.decode(tok, "placeholder", algorithms=["HS256"])
""",
    )
    deps = [_dep("flask-limiter"), _dep("django-cors-headers")]
    matches = discover_auth_architecture([py_auth], deps)
    by_name = {m.name: m for m in matches}
    assert by_name["JWT Authentication"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["OAuth 2.0"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Rate Limiting"].status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert by_name["CORS Middleware"].status == EvidenceStatus.CONFIGURATION_CONFIRMED


def test_full_service_phase_d_integration_and_privacy(tmp_path: Path) -> None:
    env_sentinel = "FULL_E2E_ENV_FAKE_111"
    k8s_sentinel = "FULL_E2E_K8S_FAKE_222"
    tf_sentinel = "FULL_E2E_TF_FAKE_333"
    origin_sentinel = "https://priv-e2e.example.local"

    (tmp_path / "requirements.txt").write_text(
        "fastapi>=0.115\npytest>=8.0\npytest-cov>=5.0\n", encoding="utf-8"
    )
    (tmp_path / "Dockerfile").write_text(
        f"FROM python:3.12-slim\nENV APP_KEY={env_sentinel}\nEXPOSE 8000\n",
        encoding="utf-8",
    )
    (tmp_path / "k8s.yaml").write_text(
        f"apiVersion: v1\nkind: Secret\nmetadata:\n  name: s\ndata:\n  k: {k8s_sentinel}\n",
        encoding="utf-8",
    )
    (tmp_path / "prod.tfvars").write_text(f'k = "{tf_sentinel}"\n', encoding="utf-8")
    (tmp_path / "app.py").write_text(
        f"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["{origin_sentinel}"], allow_credentials=False)

@app.get("/health")
def health():
    return {{"ok": True}}
""",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_app.py").write_text(
        "import pytest\nfrom app import health\n\ndef test_health():\n    assert health()['ok'] is True\n",
        encoding="utf-8",
    )

    report = IntelligenceService().analyze_project("proj-phase-d", tmp_path)
    serialized = json.dumps(report.model_dump(mode="json"))

    for sentinel in (env_sentinel, k8s_sentinel, tf_sentinel, origin_sentinel):
        assert sentinel not in serialized

    assert any(m.name == "Docker Image" for m in report.infrastructure)
    assert any(m.name == "Kubernetes Manifest" for m in report.infrastructure)
    assert any(m.name == "pytest" and m.category == "testing_framework" for m in report.frameworks)
    assert any(m.category == "test_structure" for m in report.frameworks)
    assert any(m.name == "CORS Middleware" and m.category == "security_posture" for m in report.frameworks)
    assert "Testing:" in report.architecture_summary
    assert "Security posture:" in report.architecture_summary
    assert any(f.category == "container" for f in report.findings)
    assert any(f.category == "kubernetes" for f in report.findings)
    assert any(f.category == "testing_framework" for f in report.findings)
    assert any(f.category == "security_posture" for f in report.findings)
