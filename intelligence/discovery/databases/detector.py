"""Unified database engine, ORM/ODM, migration, and schema discovery facade."""

from __future__ import annotations

from dataclasses import dataclass, field

from intelligence.discovery.databases.catalog import discover_databases_and_orms
from intelligence.discovery.databases.schema_extractor import (
    SchemaExtractionResult,
    extract_database_schemas,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch


@dataclass(frozen=True)
class DatabaseAnalysisDiagnostics:
    """Safe, non-secret parse diagnostics for database/schema analysis."""

    python_parse_errors: int = 0
    python_parse_error_files: tuple[str, ...] = ()
    schema_parse_errors: int = 0
    schema_error_files: tuple[str, ...] = ()


@dataclass(frozen=True)
class DatabaseAnalysisResult:
    """Structured result containing database/ORM matches, schema summary, and diagnostics."""

    matches: list[TechnologyMatch] = field(default_factory=list)
    schema: SchemaExtractionResult = field(default_factory=SchemaExtractionResult)
    diagnostics: DatabaseAnalysisDiagnostics = field(default_factory=DatabaseAnalysisDiagnostics)


def analyze_databases_with_diagnostics(
    files: list[ScannedFile],
    deps: list[DeclaredDependency],
    *,
    precomputed_schema: SchemaExtractionResult | None = None,
) -> DatabaseAnalysisResult:
    """Discover databases, ORMs/ODMs, migrations, static schemas, and relationships."""
    matches, py_errs, py_err_files = discover_databases_and_orms(files, deps)
    schema = precomputed_schema if precomputed_schema is not None else extract_database_schemas(files)

    if schema.entities or schema.relationships or schema.indexes or schema.enums or schema.migrations:
        first_file = (
            schema.entities[0]["file_path"]
            if schema.entities
            else (schema.migrations[0] if schema.migrations else None)
        )
        matches.append(
            TechnologyMatch(
                name="Database Schema & Relationships",
                category="database_schema",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                evidence=[
                    EvidenceItem(
                        source=first_file or "database_schema",
                        file_path=first_file,
                        snippet=None,
                        status=EvidenceStatus.SOURCE_CONFIRMED,
                        confidence=0.92,
                        collector="schema_extractor",
                        details={
                            "entity_count": len(schema.entities),
                            "relationship_count": len(schema.relationships),
                            "index_count": len(schema.indexes),
                            "enum_count": len(schema.enums),
                            "migration_count": len(schema.migrations),
                            "entities": schema.entities,
                            "relationships": schema.relationships,
                            "indexes": schema.indexes,
                            "enums": schema.enums,
                            "migrations": schema.migrations,
                            "entities_truncated": schema.entities_truncated,
                            "relationships_truncated": schema.relationships_truncated,
                            "indexes_truncated": schema.indexes_truncated,
                            "enums_truncated": schema.enums_truncated,
                            "migrations_truncated": schema.migrations_truncated,
                            "dynamic_declarations": schema.dynamic_declarations,
                            "runtime_verified": False,
                        },
                    )
                ],
                notes=(
                    f"Extracted {len(schema.entities)} table/model(s), "
                    f"{len(schema.relationships)} relationship(s), "
                    f"{len(schema.indexes)} index(es), and {len(schema.migrations)} migration file(s). "
                    "Static evidence only; live database state is not verified."
                ),
            )
        )

    return DatabaseAnalysisResult(
        matches=matches,
        schema=schema,
        diagnostics=DatabaseAnalysisDiagnostics(
            python_parse_errors=py_errs,
            python_parse_error_files=tuple(py_err_files),
            schema_parse_errors=schema.schema_parse_errors,
            schema_error_files=tuple(schema.schema_error_files),
        ),
    )


def detect_databases(
    files: list[ScannedFile], deps: list[DeclaredDependency]
) -> list[TechnologyMatch]:
    """Backward-compatible facade returning database/ORM/schema ``TechnologyMatch`` items."""
    return analyze_databases_with_diagnostics(files, deps).matches
