"""Database and storage integration discovery."""

from __future__ import annotations

import re

from intelligence.detectors.pattern_matcher import DetectionRule, evaluate_detection_rules
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from shared.schemas import TechnologyMatch

_DATABASE_RULES: tuple[DetectionRule, ...] = (
    DetectionRule(
        name="PostgreSQL",
        category="database",
        source_patterns=(
            re.compile(r"postgresql\+|psycopg|asyncpg|pg\.Pool|create_engine\("),
        ),
        dependency_names=("psycopg", "psycopg2", "psycopg2-binary", "asyncpg", "pg"),
    ),
    DetectionRule(
        name="Redis",
        category="database",
        source_patterns=(
            re.compile(r"\bimport\s+redis\b|\bfrom\s+redis\b|Redis\.from_url|createClient\("),
        ),
        dependency_names=("redis", "ioredis"),
    ),
    DetectionRule(
        name="ChromaDB",
        category="vector_database",
        source_patterns=(
            re.compile(r"\bimport\s+chromadb\b|chromadb\.PersistentClient|chromadb\.HttpClient"),
        ),
        dependency_names=("chromadb",),
    ),
    DetectionRule(
        name="pgvector",
        category="vector_database",
        source_patterns=(
            re.compile(r"\bfrom\s+pgvector\b|CREATE\s+EXTENSION.*vector"),
        ),
        dependency_names=("pgvector",),
    ),
    DetectionRule(
        name="MongoDB",
        category="database",
        source_patterns=(re.compile(r"\bMongoClient\b|\bmongoose\.connect\b"),),
        dependency_names=("pymongo", "motor", "mongoose"),
    ),
    DetectionRule(
        name="SQLite",
        category="database",
        source_patterns=(re.compile(r"sqlite:///|sqlite3\.connect\("),),
        dependency_names=("sqlite3",),
    ),
)


def detect_databases(
    files: list[ScannedFile], deps: list[DeclaredDependency]
) -> list[TechnologyMatch]:
    return evaluate_detection_rules(
        files, deps, _DATABASE_RULES, collector="database_detector"
    )
