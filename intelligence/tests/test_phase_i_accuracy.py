"""Phase I regression tests for detection accuracy, extensions, filtering, and evidence quality."""

from __future__ import annotations

import json
from pathlib import Path

from intelligence.detectors.pattern_matcher import (
    JS_TS_EXTENSIONS,
    _filter_non_python_lines,
    _matchable_lines,
    filter_env_template_lines,
)
from intelligence.discovery.databases.detector import analyze_databases_with_diagnostics
from intelligence.discovery.databases.schema_extractor import extract_database_schemas
from intelligence.discovery.frameworks.detector import detect_frameworks
from intelligence.discovery.llms.detector import detect_llms
from intelligence.discovery.rag.detector import detect_rag_components
from intelligence.evidence.collector import pick_manifest_version, sanitize_version
from intelligence.repository.scanner import ScannedFile, scan_repository
from intelligence.scanners.manifest_parser import parse_manifests
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus


def _make_file(rel: str, content: str, *, language: str = "unknown", category: str = "code") -> ScannedFile:
    ext = Path(rel).suffix.lower()
    return ScannedFile(
        relative_path=rel,
        absolute_path=Path(f"/virtual/{rel}"),
        extension=ext,
        language=language,
        line_count=content.count("\n") + (1 if content else 0),
        content=content,
        filename=Path(rel).name,
        size_bytes=len(content.encode("utf-8")),
        category=category,
    )


def _build_polyglot_phase_i_repo(root: Path) -> None:
    (root / "backend").mkdir(parents=True, exist_ok=True)
    (root / "web").mkdir(parents=True, exist_ok=True)
    (root / "prisma").mkdir(parents=True, exist_ok=True)

    # Manifests with explicit versions (plus one manifest-only provider & DB)
    (root / "requirements.txt").write_text(
        "fastapi==0.115.6\n"
        "openai==1.58.1\n"
        "anthropic==0.40.0\n"
        "google-genai==0.3.0\n"
        "psycopg[binary]==3.2.3\n"
        "sqlalchemy==2.0.36\n"
        "redis==5.2.1\n"
        "qdrant-client==1.12.1\n",
        encoding="utf-8",
    )
    (root / "package.json").write_text(
        json.dumps(
            {
                "name": "phase-i-demo",
                "dependencies": {
                    "express": "^4.21.0",
                    "vite": "^6.0.1",
                    "groq-sdk": "^0.9.0",
                    "pg": "^8.13.1",
                    "@prisma/client": "^5.22.0",
                    "mongoose": "^8.8.0",
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # Safe env template: commented-out MySQL/Ollama lines must NOT trigger false positives
    (root / ".env.example").write_text(
        "# Optional legacy database (do not detect):\n"
        "# MYSQL_URL=mysql://user:pass@localhost:3306/legacy\n"
        "# OLLAMA_HOST=http://localhost:11434\n"
        "OPENAI_API_KEY=\n"
        "DATABASE_URL=postgresql://placeholder:placeholder@localhost:5432/app\n",
        encoding="utf-8",
    )

    # Prisma schema with datasource provider AND comment + string containing //
    (root / "prisma" / "schema.prisma").write_text(
        "// Prisma schema for Phase I\n"
        "datasource db {\n"
        '  provider = "postgresql"\n'
        '  url      = env("DATABASE_URL")\n'
        "}\n"
        "model Account {\n"
        "  id Int @id\n"
        '  docsUrl String @default("https://example.com/docs") // trailing comment\n'
        "}\n",
        encoding="utf-8",
    )

    # Python LLM + misleading comments/docstrings
    (root / "backend" / "llm_clients.py").write_text(
        '"""We considered ollama, groq, and huggingface transformers here, never wired."""\n'
        "# import ollama\n"
        "# from groq import Groq\n"
        "# client = Groq()\n"
        "from openai import OpenAI\n"
        "from anthropic import Anthropic\n"
        "\n"
        "def run_llms(dynamic_model: str):\n"
        "    # Fake secret-like model literal must never leak\n"
        "    oai = OpenAI()\n"
        '    oai.audio.transcriptions.create(model="whisper-1", file="a.wav")\n'
        '    oai.responses.create(model="gpt-4o-mini", input="hi")\n'
        "    ant = Anthropic()\n"
        '    ant.messages.count_tokens(model="claude-3-5-sonnet-20241022", messages=[])\n'
        "    ant.beta.messages.create(model=dynamic_model, messages=[])\n"
        '    unused_note = "mongodb://not-a-comment-wait-sqlite"\n'
        "    return unused_note\n",
        encoding="utf-8",
    )

    # Python DB using `with psycopg.connect(...) as conn:` and AnnAssign SQLAlchemy AsyncSession
    (root / "backend" / "db.py").write_text(
        '"""Discusses cockroachdb:// and oracle:// only in documentation."""\n'
        "# cassandra-driver and elasticsearch are not used here\n"
        "import psycopg\n"
        "from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine\n"
        "\n"
        "async def fetch_rows(dsn: str):\n"
        "    with psycopg.connect(dsn) as conn:\n"
        '        conn.execute("SELECT 1")\n'
        "    engine = create_async_engine(dsn)\n"
        "    session: AsyncSession = AsyncSession(engine)\n"
        '    await session.execute("SELECT 1")\n',
        encoding="utf-8",
    )

    # Modern JS/TS module extensions: .mjs, .cjs, .mts, .cts
    (root / "web" / "groq_worker.mjs").write_text(
        "// import OpenAI from 'openai' (commented out)\n"
        "/* new Anthropic() */\n"
        "import Groq from 'groq-sdk';\n"
        "const client = new Groq({ apiKey: process.env.GROQ_API_KEY });\n"
        "const out = await client.chat.completions.create({\n"
        '  model: "llama-3.3-70b-versatile",\n'
        "  messages: [],\n"
        "});\n"
        "// SentenceTransformer( should be stripped in .mjs\n"
        "export default out;\n",
        encoding="utf-8",
    )
    (root / "web" / "type_only.mts").write_text(
        "import type { GoogleGenAI } from '@google/genai';\n"
        "import { defineConfig } from 'vite';\n"
        "export type ClientRef = GoogleGenAI | null;\n"
        "export default defineConfig({});\n",
        encoding="utf-8",
    )
    (root / "web" / "server.cjs").write_text(
        "const express = require('express');\n"
        "const app = express();\n"
        "module.exports = app;\n",
        encoding="utf-8",
    )
    (root / "web" / "db_client.mts").write_text(
        "import { Pool as PgPool } from 'pg';\n"
        "import { PrismaClient as AppDb } from '@prisma/client';\n"
        "/* const fake = 'mysql://ignored:ignored@host/db'; */\n"
        "const pool = new PgPool({});\n"
        "const res = await pool.query('SELECT 1');\n"
        "const db = new AppDb();\n"
        "export { res, db };\n",
        encoding="utf-8",
    )


def test_polyglot_phase_i_service_accuracy_versions_and_evidence(tmp_path: Path) -> None:
    repo = tmp_path / "polyglot"
    _build_polyglot_phase_i_repo(repo)
    report = IntelligenceService(cache_dir=tmp_path / "cache", enable_cache=True).analyze_project(
        "proj_phase_i", repo
    )

    llms_by_name = {m.name: m for m in report.llms}
    # OpenAI: active Python + explicit models + version preserved
    openai = llms_by_name["OpenAI SDK / Compatible API"]
    assert openai.status == EvidenceStatus.SOURCE_CONFIRMED
    assert openai.version == "==1.58.1"
    assert "gpt-4o-mini" in openai.evidence[0].details["explicit_models"]
    assert "whisper-1" in openai.evidence[0].details["explicit_models"]

    # Anthropic: active Python (count_tokens + beta.messages.create) + dynamic model ref + version
    anthropic = llms_by_name["Anthropic SDK"]
    assert anthropic.status == EvidenceStatus.SOURCE_CONFIRMED
    assert anthropic.version == "==0.40.0"
    assert "claude-3-5-sonnet-20241022" in anthropic.evidence[0].details["explicit_models"]
    assert anthropic.evidence[0].details["dynamic_model_refs"] == 1

    # Groq: active in .mjs + explicit JS/TS model extracted + version preserved
    groq = llms_by_name["Groq"]
    assert groq.status == EvidenceStatus.SOURCE_CONFIRMED
    assert groq.version == "^0.9.0"
    assert "llama-3.3-70b-versatile" in groq.evidence[0].details["explicit_models"]
    assert any(ev.file_path == "web/groq_worker.mjs" for ev in groq.evidence)

    # Gemini: declared in requirements.txt ONLY (`import type` in .mts must NOT promote it)
    gemini = llms_by_name["Google Gemini SDK"]
    assert gemini.status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert gemini.version == "==0.3.0"
    assert not any(ev.file_path == "web/type_only.mts" for ev in gemini.evidence)

    # Negative LLM cases: commented/docstring-only Ollama & Hugging Face must NOT appear
    assert "Ollama" not in llms_by_name
    assert "Hugging Face" not in llms_by_name

    # Databases
    dbs_by_name = {m.name: m for m in report.databases}
    pg = dbs_by_name["PostgreSQL"]
    assert pg.status == EvidenceStatus.SOURCE_CONFIRMED
    assert pg.evidence[0].details["init_count"] >= 2  # Python with + JS PgPool
    assert pg.evidence[0].details["query_count"] >= 2  # Python conn.execute + JS pool.query
    # Conflicting Python (==3.2.3) vs npm (^8.13.1) versions must NOT guess a single version
    assert pg.version is None
    assert any(
        ev.file_path == "prisma/schema.prisma" and ev.details.get("detection_method") == "prisma_datasource"
        for ev in pg.evidence
    )

    sa = dbs_by_name["SQLAlchemy"]
    assert sa.status == EvidenceStatus.SOURCE_CONFIRMED
    assert sa.version == "==2.0.36"
    assert sa.evidence[0].details["init_count"] == 2  # create_async_engine + AsyncSession
    assert sa.evidence[0].details["query_count"] == 1  # session.execute

    prisma = dbs_by_name["Prisma ORM"]
    assert prisma.status == EvidenceStatus.SOURCE_CONFIRMED
    assert prisma.version == "^5.22.0"
    assert any(ev.file_path == "web/db_client.mts" for ev in prisma.evidence)

    # Manifest-only DBs remain CONFIGURATION_CONFIRMED with exact version
    assert dbs_by_name["Redis"].status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert dbs_by_name["Redis"].version == "==5.2.1"
    assert dbs_by_name["Qdrant"].status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert dbs_by_name["Qdrant"].version == "==1.12.1"
    assert dbs_by_name["Mongoose ODM"].status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert dbs_by_name["Mongoose ODM"].version == "^8.8.0"

    # Negative DB cases: commented .env.example MySQL + docstrings Oracle/CockroachDB + comments Cassandra/ES
    for absent_db in (
        "MySQL / MariaDB",
        "Oracle Database",
        "CockroachDB",
        "Apache Cassandra",
        "Elasticsearch",
    ):
        assert absent_db not in dbs_by_name

    # Modern JS/TS framework extensions: Vite (.mts) & Express (.cjs)
    fws_by_name = {m.name: m for m in report.frameworks}
    assert fws_by_name["Vite"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert fws_by_name["Vite"].version == "^6.0.1"
    assert any(ev.file_path == "web/type_only.mts" for ev in fws_by_name["Vite"].evidence)
    assert fws_by_name["Express"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert fws_by_name["Express"].version == "^4.21.0"
    assert any(ev.file_path == "web/server.cjs" for ev in fws_by_name["Express"].evidence)

    # No duplicate TechnologyMatch entries per (name, category) and no ':None' in evidence sources
    seen_pairs: set[tuple[str, str]] = set()
    for bucket in (report.llms, report.databases, report.frameworks):
        for match in bucket:
            key = (match.name, match.category)
            assert key not in seen_pairs
            seen_pairs.add(key)
            for ev in match.evidence:
                assert ":None" not in ev.source
                assert 0.0 <= ev.confidence <= 1.0
                if match.status == EvidenceStatus.SOURCE_CONFIRMED:
                    assert ev.confidence >= 0.7

    # RAG detector ignores commented SentenceTransformer( in .mjs
    assert report.rag_components == []


def test_comment_and_string_filtering_consistency_across_extensions() -> None:
    assert {".mjs", ".cjs", ".mts", ".cts"}.issubset(JS_TS_EXTENSIONS)

    for ext in (".mjs", ".cjs", ".mts", ".cts", ".prisma"):
        lines = [
            f'// comment in {ext}: OpenAI() mysql://user:pass@host/db',
            "/* block start",
            "   Anthropic() postgres://hidden */ const ok = true;",
            'const url = "https://example.com/api"; // trailing comment',
        ]
        filtered = _filter_non_python_lines(ext, lines)
        assert filtered[0].strip() == ""
        assert "Anthropic()" not in filtered[2]
        assert "const ok = true;" in filtered[2]
        assert "https://example.com/api" in filtered[3]
        assert "trailing comment" not in filtered[3]

    # Template literals preserve URLs inside backticks for .mts/.mjs
    ts_lines = ["const u = `https://example.com/v1`; // comment"]
    assert "https://example.com/v1" in _filter_non_python_lines(".mts", ts_lines)[0]
    assert "comment" not in _filter_non_python_lines(".mts", ts_lines)[0]

    # Env template filtering drops full-line and inline # comments
    env_filtered = filter_env_template_lines(
        [
            "# DATABASE_URL=mysql://ignored@localhost/db",
            "REAL_KEY=value # postgresql://comment_only",
        ]
    )
    assert env_filtered[0].strip() == ""
    assert "REAL_KEY=value" in env_filtered[1]
    assert "postgresql://" not in env_filtered[1]

    # Prisma schema extractor keeps string literals containing '//'
    prisma_file = _make_file(
        "schema.prisma",
        'model Doc {\n  id Int @id\n  url String @default("https://example.com/a") // note\n}\n',
        language="prisma",
        category="schema",
    )
    schema = extract_database_schemas([prisma_file])
    assert len(schema.entities) == 1
    assert schema.entities[0]["name"] == "Doc"

    # Matchable lines on .mjs prevents false RAG primitive detection
    mjs_file = _make_file(
        "worker.mjs",
        "// SentenceTransformer()\n/* chromadb.HttpClient() */\nexport const x = 1;\n",
        language="javascript",
    )
    assert detect_rag_components([mjs_file], []) == []


def test_jsts_llm_model_extraction_secret_rejection_and_single_line_isolation() -> None:
    test_sentinel = "sk-proj-FAKEPHASEISECRETVALUE123456789"
    ts_file = _make_file(
        "src/ai.mts",
        "import OpenAI from 'openai';\n"
        "import Groq from 'groq-sdk';\n"
        "const oai = new OpenAI({ apiKey: process.env.OPENAI_API_KEY });\n"
        "const groq = new Groq({ apiKey: process.env.GROQ_API_KEY });\n"
        f'await oai.chat.completions.create({{ model: "{test_sentinel}" }});\n'
        "await groq.chat.completions.create({\n"
        '  model: "llama-3.1-8b-instant",\n'
        "});\n"
        "const dyn = 'ignored';\n"
        "await oai.responses.create({ model: dyn });\n",
        language="typescript",
    )
    matches = {m.name: m for m in detect_llms([ts_file], [])}
    oai = matches["OpenAI SDK / Compatible API"]
    groq = matches["Groq"]
    assert oai.status == EvidenceStatus.SOURCE_CONFIRMED
    assert "explicit_models" not in oai.evidence[0].details
    assert oai.evidence[0].details["dynamic_model_refs"] == 1
    assert test_sentinel not in oai.model_dump_json()

    assert groq.status == EvidenceStatus.SOURCE_CONFIRMED
    assert groq.evidence[0].details["explicit_models"] == ["llama-3.1-8b-instant"]
    # OpenAI single-line init must NOT bleed into Groq's model
    assert "llama-3.1-8b-instant" not in (oai.notes or "")


def test_database_python_and_jsts_aliases_reassignment_and_version_safety() -> None:
    assert sanitize_version("postgresql://user:pass@host/db") is None
    assert sanitize_version("sk-proj-1234567890abcdef") is None
    assert sanitize_version("==2.0.36") == "==2.0.36"
    assert pick_manifest_version(["==1.0.0", "==1.0.0"]) == "==1.0.0"
    assert pick_manifest_version(["==1.0.0", "^2.0.0"]) is None

    py_file = _make_file(
        "app/repo.py",
        "import psycopg\n"
        "def q(dsn):\n"
        "    with psycopg.connect(dsn) as conn:\n"
        '        conn.execute("SELECT 1")\n'
        "    conn = object()\n"
        "    conn.execute('unrelated')\n",
        language="python",
    )
    res = analyze_databases_with_diagnostics([py_file], [])
    pg = next(m for m in res.matches if m.name == "PostgreSQL")
    assert pg.status == EvidenceStatus.SOURCE_CONFIRMED
    assert pg.evidence[0].details["init_count"] == 1
    assert pg.evidence[0].details["query_count"] == 1

    # Case-insensitive rule extension matching in evaluate_detection_rules / detect_frameworks
    upper_mjs = _make_file(
        "WEB/INDEX.MJS",
        "import express from 'express';\nconst app = express();\n",
        language="javascript",
    )
    fws = detect_frameworks([upper_mjs], [])
    assert any(m.name == "Express" and m.status == EvidenceStatus.SOURCE_CONFIRMED for m in fws)

    # Full repo scan + manifest parse ensures no secret URL leaks in database evidence
    tmp_env = _make_file(
        ".env.example",
        "DATABASE_URL=postgresql://admin:SUPERSECRET_PASS@db.internal:5432/prod\n",
        language="text",
        category="config",
    )
    db_res = analyze_databases_with_diagnostics([tmp_env], [])
    pg_cfg = next(m for m in db_res.matches if m.name == "PostgreSQL")
    assert pg_cfg.status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert "SUPERSECRET_PASS" not in pg_cfg.model_dump_json()

    # Check _matchable_lines preserves 1-indexed line alignment on .py files
    py_doc = _make_file(
        "sample.py",
        '"""openai\npsycopg\n"""\n# anthropic\nfrom fastapi import FastAPI\n',
        language="python",
    )
    raw, matchable = _matchable_lines(py_doc)
    assert len(raw) == len(matchable)
    assert matchable[:4] == ["", "", "", ""]
    assert "FastAPI" in matchable[4]


def test_representative_fixture_scan_and_manifest_pipeline(tmp_path: Path) -> None:
    repo = tmp_path / "fixture"
    _build_polyglot_phase_i_repo(repo)
    scan = scan_repository(repo)
    manifests = parse_manifests(scan.files)
    assert len(manifests.dependencies) >= 13
    assert any(f.extension == ".mjs" for f in scan.files)
    assert any(f.extension == ".mts" for f in scan.files)
    assert any(f.extension == ".cjs" for f in scan.files)
    assert any(f.extension == ".prisma" for f in scan.files)
