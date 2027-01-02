"""Focused regression tests for Phase A evidence hygiene and detector corrections."""

from __future__ import annotations

import json
import re
from pathlib import Path

from intelligence.detectors.pattern_matcher import DetectionRule, evaluate_detection_rules
from intelligence.discovery.languages.detector import detect_languages
from intelligence.discovery.llms.detector import detect_llms
from intelligence.discovery.rag.detector import detect_rag_components
from intelligence.evidence.collector import (
    format_evidence_source,
    make_line_evidence,
    sanitize_snippet,
)
from intelligence.reports.builder import build_intelligence_findings
from intelligence.repository.scanner import ScannedFile, scan_repository, scan_repository_files
from intelligence.scanners.manifest_parser import DeclaredDependency
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus


def _make_file(
    rel_path: str,
    content: str,
    *,
    ext: str,
    lang: str,
    category: str = "code",
    is_special_file: bool = False,
) -> ScannedFile:
    return ScannedFile(
        relative_path=rel_path,
        absolute_path=Path("/virtual") / rel_path,
        extension=ext,
        language=lang,
        line_count=content.count("\n") + (1 if content else 0),
        content=content,
        category=category,
        is_special_file=is_special_file,
    )


def test_evidence_collector_redacts_secrets_and_handles_optional_fields() -> None:
    openai_val = "sk-TESTEXAMPLEKEY1234567890ABCD"
    anthropic_val = "sk-ant-TESTEXAMPLEKEY1234567890ABCD"
    gh_val = "ghp_TESTEXAMPLETOKEN1234567890ABCD"
    aws_val = "AKIA1234567890ABCDEF"
    assignment_sentinel = "super-sensitive-value-999"

    src = _make_file("app.py", "client = OpenAI()\n", ext=".py", lang="python")
    for raw_val in (openai_val, anthropic_val, gh_val, aws_val):
        ev = make_line_evidence(
            src,
            line_number=1,
            snippet=f'client = OpenAI(key="{raw_val}")',
            collector="llm_detector",
            details={"detection_method": "unit_test"},
        )
        serialized = json.dumps(ev.model_dump(mode="json"))
        assert raw_val not in serialized
        assert "REDACTED" in (ev.snippet or "")
        assert ev.file_path == "app.py"
        assert ev.line_start == 1
        assert ev.line_end == 1
        assert ev.details == {"detection_method": "unit_test"}

    # Password assignment redaction + credential crossing the 220-char truncation boundary.
    ev_pwd = make_line_evidence(
        src, line_number=2, snippet=f'password="{assignment_sentinel}"', collector="test"
    )
    assert assignment_sentinel not in (ev_pwd.snippet or "")
    assert "REDACTED" in (ev_pwd.snippet or "")

    crossing_line = ("x" * 208) + f" {openai_val}"
    ev_long = make_line_evidence(src, line_number=3, snippet=crossing_line, collector="test")
    assert openai_val not in (ev_long.snippet or "")
    assert "sk-TEST" not in (ev_long.snippet or "")
    assert "[REDACTED" in (ev_long.snippet or "")

    # Optional snippet and missing/invalid line numbers never emit ":None".
    ev_none = make_line_evidence(src, line_number=None, snippet=None, collector="test")
    assert ev_none.snippet is None
    assert ev_none.source == "app.py"
    assert ev_none.line_start is None
    assert ev_none.line_end is None
    assert ":None" not in ev_none.source

    ev_blank = make_line_evidence(src, line_number=0, snippet="   \t ", collector="test")
    assert ev_blank.snippet is None
    assert ev_blank.source == "app.py"
    assert ev_blank.line_start is None
    assert sanitize_snippet(None) is None
    assert format_evidence_source("req.txt", -1) == "req.txt"


def test_pattern_matcher_normalizes_hyphen_underscore_and_avoids_duplicates() -> None:
    deps = [
        DeclaredDependency(
            name="langchain_openai",
            version=">=0.2.0",
            manifest_file="requirements.txt",
            line_number=None,
            ecosystem="python",
            group="production",
        ),
        DeclaredDependency(
            name="LANGCHAIN-OPENAI",
            version=">=0.2.0",
            manifest_file="requirements.txt",
            line_number=None,
            ecosystem="python",
            group="production",
        ),
        DeclaredDependency(
            name="google_genai",
            version=">=1.0.0",
            manifest_file="pyproject.toml",
            line_number=12,
            ecosystem="python",
            group="production",
        ),
    ]
    matches = {m.name: m for m in detect_llms([], deps)}

    assert "OpenAI SDK / Compatible API" in matches
    openai_match = matches["OpenAI SDK / Compatible API"]
    assert openai_match.status == EvidenceStatus.CONFIGURATION_CONFIRMED
    # Duplicate normalized declarations at the same manifest/line/group deduplicate cleanly.
    assert len(openai_match.evidence) == 1
    assert openai_match.evidence[0].source == "requirements.txt"
    assert ":None" not in openai_match.evidence[0].source
    assert openai_match.evidence[0].details["normalized_name"] == "langchain-openai"

    assert "Google Gemini SDK" in matches
    gemini_ev = matches["Google Gemini SDK"].evidence[0]
    assert gemini_ev.source == "pyproject.toml:12"
    assert gemini_ev.details["normalized_name"] == "google-genai"


def test_pattern_matcher_ignores_comments_and_docstrings_but_keeps_real_code() -> None:
    py_comments_only = _make_file(
        "docs_only.py",
        '"""Module docstring mentioning OpenAI() and ChatOpenAI()."""\n'
        "\n"
        "# OpenAI() client example in comment\n"
        "def helper() -> int:\n"
        '    """Multi-line docstring\n'
        "    calls OpenAI() in an example.\n"
        '    """\n'
        "    return 42  # ChatOpenAI() mentioned inline\n",
        ext=".py",
        lang="python",
    )
    js_comments_only = _make_file(
        "notes.ts",
        "// import from 'react'\n"
        "/*\n"
        " * from 'react'\n"
        " */\n"
        "export const value = 1;\n",
        ext=".ts",
        lang="typescript",
    )
    sql_comments_only = _make_file(
        "notes.sql",
        "-- CREATE EXTENSION vector\n"
        "SELECT 1;\n",
        ext=".sql",
        lang="sql",
    )

    rules = (
        DetectionRule(
            name="OpenAI",
            category="llm",
            source_patterns=(re.compile(r"\bOpenAI\(|\bChatOpenAI\("),),
            extensions=(".py",),
        ),
        DetectionRule(
            name="React",
            category="framework",
            source_patterns=(re.compile(r"from\s+['\"]react['\"]"),),
            extensions=(".ts",),
        ),
        DetectionRule(
            name="pgvector",
            category="db",
            source_patterns=(re.compile(r"CREATE\s+EXTENSION.*vector"),),
            extensions=(".sql",),
        ),
    )
    assert (
        evaluate_detection_rules(
            [py_comments_only, js_comments_only, sql_comments_only],
            [],
            rules,
            collector="test_matcher",
        )
        == []
    )

    # Executable code with a trailing comment must still match accurately.
    real_py = _make_file(
        "client.py",
        "# header note mentioning OpenAI()\n"
        "client = OpenAI()  # trailing note\n",
        ext=".py",
        lang="python",
    )
    real_matches = evaluate_detection_rules([real_py], [], rules, collector="test_matcher")
    assert len(real_matches) == 1
    assert real_matches[0].name == "OpenAI"
    assert real_matches[0].evidence[0].line_start == 2


def test_rag_detector_omits_none_line_numbers_and_matches_normalized_names() -> None:
    deps = [
        DeclaredDependency(
            name="sentence_transformers",
            version=">=3.0.0",
            manifest_file="requirements.txt",
            line_number=None,
            ecosystem="python",
            group="production",
        )
    ]
    matches = detect_rag_components([], deps)
    assert len(matches) == 1
    ev = matches[0].evidence[0]
    assert ev.source == "requirements.txt"
    assert ":None" not in ev.source
    assert ev.line_start is None
    assert ev.line_end is None
    assert ev.details["normalized_name"] == "sentence-transformers"


def test_cross_manifest_dependency_does_not_double_count_project_total_references(
    tmp_path: Path,
) -> None:
    (tmp_path / "requirements.txt").write_text("requests>=2.31.0\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.1.0"\ndependencies = ["requests>=2.31.0"]\n',
        encoding="utf-8",
    )
    (tmp_path / "client.py").write_text(
        "import requests\n"
        "requests.get('https://example.com/a')\n"
        "requests.post('https://example.com/b')\n",
        encoding="utf-8",
    )

    report = IntelligenceService().analyze_project("proj_cross_manifest", tmp_path)
    # Both manifest matches are preserved with accurate per-match summaries.
    req_matches = [m for m in report.dependencies if m.name == "requests"]
    assert len(req_matches) == 2
    manifest_files = sorted(
        next(ev.file_path for ev in m.evidence if ev.collector == "manifest_parser")
        for m in req_matches
    )
    assert manifest_files == ["pyproject.toml", "requirements.txt"]
    for match in req_matches:
        summary_ev = next(
            ev for ev in match.evidence if ev.collector == "dependency_usage_summary"
        )
        assert summary_ev.details["total_references"] == 2

    # Project-level summary must count the single source import (2 refs) ONCE, not 4!
    summary_finding = next(
        f for f in report.findings if f.id == "proj_cross_manifest:intel:dependency_usage_summary"
    )
    assert summary_finding.metadata["total_observed_references"] == 2
    assert "Total observed references: 2." in summary_finding.description

    # Standalone call without usage_report must also yield 2 (not 4).
    standalone = build_intelligence_findings(report)
    standalone_summary = next(
        f for f in standalone if f.id == "proj_cross_manifest:intel:dependency_usage_summary"
    )
    assert standalone_summary.metadata["total_observed_references"] == 2


def test_language_detector_matches_scanner_catalog_and_excludes_non_source(
    tmp_path: Path,
) -> None:
    fixtures = {
        "main.c": "int main() { return 0; }\n",
        "engine.cpp": "int run() { return 1; }\n",
        "Program.cs": "class Program {}\n",
        "index.php": "<?php echo 'hi';\n",
        "app.rb": "puts 'hi'\n",
        "Main.kt": "fun main() {}\n",
        "App.swift": "let x = 1\n",
        "index.html": "<html></html>\n",
        "styles.css": "body { color: black; }\n",
        "App.vue": "<template><div></div></template>\n",
        "Widget.svelte": "<main>hi</main>\n",
        "main.tf": 'terraform { required_version = ">= 1.5" }\n',
        # Non-source files that must NOT appear in detected languages:
        "package.json": '{"name": "demo"}\n',
        "Gemfile": 'gem "rspec"\n',
        "build.gradle.kts": "dependencies {}\n",
        "Dockerfile": "FROM python:3.13-slim\n",
        "docker-compose.yml": "services: {}\n",
        "config.yaml": "key: value\n",
        "README.md": "# Demo\n",
        ".env": "API_KEY=should-never-be-read-123456\n",
    }
    for rel, content in fixtures.items():
        (tmp_path / rel).write_text(content, encoding="utf-8")

    scan_result = scan_repository(tmp_path)
    # Sensitive .env remains excluded by scanner.
    scanned_paths = {f.relative_path for f in scan_result.files}
    assert ".env" not in scanned_paths

    detected = {m.name for m in detect_languages(scan_result.files)}
    expected_langs = {
        "c",
        "cpp",
        "csharp",
        "php",
        "ruby",
        "kotlin",
        "swift",
        "html",
        "css",
        "vue",
        "svelte",
        "terraform",
    }
    assert expected_langs.issubset(detected)
    # Configs, manifests, docs, and container specs must not be classified as languages.
    for excluded in ("json", "yaml", "markdown", "dockerfile", "requirements", "gradle"):
        assert excluded not in detected

    # Legacy 6-arg ScannedFile construction remains compatible with detect_languages().
    legacy_py = ScannedFile(
        relative_path="legacy.py",
        absolute_path=tmp_path / "legacy.py",
        extension=".py",
        language="python",
        line_count=1,
        content="x = 1\n",
    )
    legacy_doc = ScannedFile(
        relative_path="README.md",
        absolute_path=tmp_path / "README.md",
        extension=".md",
        language="markdown",
        line_count=1,
        content="# Doc\n",
    )
    legacy_langs = {m.name for m in detect_languages([legacy_py, legacy_doc])}
    assert legacy_langs == {"python"}

    # Backward-compatible scan_repository_files() helper still feeds detect_languages().
    assert expected_langs.issubset({m.name for m in detect_languages(scan_repository_files(tmp_path))})


def test_evidence_collector_redacts_url_userinfo_and_incomplete_private_keys() -> None:
    pg_u = "pg_admin_user"
    pg_p = "pg_super_val_99"
    https_u = "git_user_01"
    https_p = "git_val_88"
    https_tok = "CUSTOM_GIT_VAL_77"
    redis_p = "redis_val_66"
    mongo_u = "mongo_user_01"
    mongo_p = "mongo_val_55"
    pk_body = "MIIEowIBAAKCAQEA_FAKE_KEY_BODY_DATA_12345"
    after_limit = "sk-AFTERBOUNDARYKEY1234567890ABCD"

    src = _make_file("config.py", "DSN = ''\n", ext=".py", lang="python")

    cases = [
        (
            f'DSN = "postgresql+psycopg://{pg_u}:{pg_p}@db.internal:5432/codelens"',
            (pg_u, pg_p),
            ("postgresql+psycopg://", "@db.internal:5432/codelens"),
        ),
        (
            'DSN = "postgresql://u:p@ss@db.local:5432/app"',
            ("p@ss", "u:p"),
            ("postgresql://", "@db.local:5432/app"),
        ),
        (
            f'REPO = "https://{https_u}:{https_p}@github.com/org/repo.git"',
            (https_u, https_p),
            ("https://", "@github.com/org/repo.git"),
        ),
        (
            f'REPO = "https://{https_tok}@github.com/org/repo.git"',
            (https_tok,),
            ("https://", "@github.com/org/repo.git"),
        ),
        (
            f'CACHE = "redis://:{redis_p}@cache.local:6379/0"',
            (redis_p,),
            ("redis://", "@cache.local:6379/0"),
        ),
        (
            f'MONGO = "mongodb+srv://{mongo_u}:{mongo_p}@cluster0.example.net/app?retryWrites=true"',
            (mongo_u, mongo_p),
            ("mongodb+srv://", "@cluster0.example.net/app?retryWrites=true"),
        ),
    ]
    for raw_line, forbidden, preserved in cases:
        ev = make_line_evidence(src, line_number=1, snippet=raw_line, collector="db_detector")
        serialized = json.dumps(ev.model_dump(mode="json"))
        for sentinel in forbidden:
            assert sentinel not in serialized
        for keep in preserved:
            assert keep in (ev.snippet or "")
        assert "[REDACTED]" in (ev.snippet or "")

    # Non-credential URLs and emails must be preserved intact.
    clean_url = 'URL = "https://example.com/api/v1?contact=dev@example.com"'
    ev_clean = make_line_evidence(src, line_number=1, snippet=clean_url, collector="api_detector")
    assert ev_clean.snippet == clean_url

    # Single-line and incomplete private-key headers must be masked conservatively.
    for pk_line in (
        f'KEY = "-----BEGIN RSA PRIVATE KEY----- {pk_body}"',
        "-----BEGIN OPENSSH PRIVATE KEY-----",
        f'KEY = "-----BEGIN ENCRYPTED PRIVATE KEY-----\\n{pk_body}',
    ):
        ev_pk = make_line_evidence(src, line_number=1, snippet=pk_line, collector="test")
        serialized_pk = json.dumps(ev_pk.model_dump(mode="json"))
        assert "BEGIN" not in serialized_pk
        assert pk_body not in serialized_pk
        assert "[REDACTED_PRIVATE_KEY]" in (ev_pk.snippet or "")

    # Credential strictly past the 220-char truncation boundary never appears either.
    far_line = ("a" * 240) + f" {after_limit}"
    ev_far = make_line_evidence(src, line_number=1, snippet=far_line, collector="test")
    assert after_limit not in json.dumps(ev_far.model_dump(mode="json"))
    assert len(ev_far.snippet or "") == 220

    # None and empty snippets remain None.
    assert sanitize_snippet(None) is None
    assert sanitize_snippet("") is None
    assert sanitize_snippet("   \n\t ") is None


def test_non_python_inline_comments_stripped_without_breaking_strings_or_urls() -> None:
    ts_inline = _make_file(
        "inline.ts",
        'const api = "https://example.com/v1"; // from \'react\'\n'
        'const block = "/* safe */"; /* from \'react\' */\n'
        'export const re = /https?:\\/\\//;\n',
        ext=".ts",
        lang="typescript",
    )
    sql_inline = _make_file(
        "inline.sql",
        "SELECT '-- not a comment' AS note; -- CREATE EXTENSION vector\n",
        ext=".sql",
        lang="sql",
    )
    ts_real = _make_file(
        "real.ts",
        'import React from "react"; // trailing comment\n'
        'const endpoint = "https://example.com/api";\n',
        ext=".ts",
        lang="typescript",
    )
    rules = (
        DetectionRule(
            name="React",
            category="framework",
            source_patterns=(re.compile(r"from\s+['\"]react['\"]"),),
            extensions=(".ts",),
        ),
        DetectionRule(
            name="pgvector",
            category="db",
            source_patterns=(re.compile(r"CREATE\s+EXTENSION.*vector"),),
            extensions=(".sql",),
        ),
        DetectionRule(
            name="HttpsEndpoint",
            category="url",
            source_patterns=(re.compile(r"https://example\.com/api"),),
            extensions=(".ts",),
        ),
    )

    # Inline comments do not trigger React/pgvector; string URL is preserved in real.ts.
    false_pos = evaluate_detection_rules(
        [ts_inline, sql_inline], [], rules[:2], collector="test_matcher"
    )
    assert false_pos == []

    real_matches = {
        m.name: m for m in evaluate_detection_rules([ts_real], [], rules, collector="test_matcher")
    }
    assert set(real_matches.keys()) == {"React", "HttpsEndpoint"}
    assert real_matches["React"].evidence[0].line_start == 1
    assert real_matches["HttpsEndpoint"].evidence[0].line_start == 2
